import logging
import re
import uuid
from collections import OrderedDict
from datetime import timedelta

from odoo import api, fields, models

from .beatplan_client import BeatplanClient, BeatplanError

_logger = logging.getLogger(__name__)

PARAM = "beatplan_connector."


def norm_name(value):
    """Same rule Beatplan uses for eld_dealers.name_normalized."""
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def norm_area(value):
    """Same rule Beatplan uses to match area names (case and spaces ignored)."""
    return (value or "").strip().replace(" ", "").lower()


class BeatplanSync(models.AbstractModel):
    _name = "beatplan.sync"
    _description = "Beatplan synchronisation"

    # ------------------------------------------------------------------ config
    def _param(self, key, default=None):
        return self.env["ir.config_parameter"].sudo().get_param(PARAM + key, default)

    def _flag(self, key, default=True):
        value = self._param(key)
        if value is None:
            return default
        return value not in ("False", "false", "0", "")

    @api.model
    def _client(self):
        return BeatplanClient(self._param("url"), self._param("service_key"))

    def _since(self):
        days = int(self._param("lookback_days") or 60)
        return (fields.Datetime.now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")

    def _log(self, step, name, created=0, updated=0, skipped=0, notes=None, error=None):
        state = "error" if error else ("warning" if notes else "ok")
        message = "\n".join(([error] if error else []) + (notes or []))
        return self.env["beatplan.sync.log"].sudo().create({
            "name": name, "step": step, "state": state, "created_count": created,
            "updated_count": updated, "skipped_count": skipped, "message": message or False,
        })

    # ------------------------------------------------------------------ entry points
    @api.model
    def run_all(self, client=None):
        try:
            client = client or self._client()
        except BeatplanError as exc:
            self._log("test", "Beatplan not configured", error=str(exc))
            return False
        steps = [
            ("push_customers", self.push_customers),
            ("push_products", self.push_products),
            ("pull_orders", self.pull_orders),
            ("pull_payments", self.pull_payments),
            ("push_invoices", self.push_invoice_numbers),
        ]
        for flag, method in steps:
            if not self._flag(flag):
                continue
            try:
                with self.env.cr.savepoint():
                    method(client)
            except BeatplanError as exc:
                # The savepoint undid this step only; earlier steps stay.
                step = {"push_customers": "customers", "push_products": "products", "pull_orders": "orders",
                        "pull_payments": "payments", "push_invoices": "invoices"}[flag]
                self._log(step, "Stopped: Beatplan error", error=str(exc))
        return True

    @api.model
    def _cron_run(self):
        self.run_all()

    # ------------------------------------------------------------------ customers -> eld_dealers
    @api.model
    def push_customers(self, client):
        partners = self.env["res.partner"].with_context(active_test=False).search([("beatplan_sync", "=", True)])
        if not partners:
            return self._log("customers", "No customers marked as Beatplan dealers")
        areas = self._area_ids(client)
        default_area = self._param("default_area") or ""
        existing = client.select("eld_dealers", {"select": "id,name_normalized,area_id"})
        by_key = {(row["name_normalized"], row["area_id"]): row["id"] for row in existing if row.get("name_normalized")}
        by_name = {}
        for row in existing:
            by_name.setdefault(row.get("name_normalized"), row["id"])
        known_ids = {row["id"] for row in existing}

        rows, created, updated, notes = [], 0, 0, []
        for partner in partners:
            area_name = partner.beatplan_area or default_area
            area_id = areas.get(norm_area(area_name))
            if area_name and area_id is None:
                notes.append("Area '%s' not found in Beatplan for %s; sent without area." % (area_name, partner.name))
            key = norm_name(partner.name)
            if not partner.beatplan_id:
                # Link to a dealer the reps already created, before making a new one.
                match = by_key.get((key, area_id)) or by_name.get(key)
                partner.beatplan_id = match or str(uuid.uuid4())
            if partner.beatplan_id in known_ids:
                updated += 1
            else:
                created += 1
            rows.append({
                "id": partner.beatplan_id,
                "name": " ".join((partner.name or "").split()),
                "name_normalized": key,
                "phone": partner.phone or partner.mobile or None,
                "area_id": area_id,
                "status": "active" if partner.active else "inactive",
                "updated_at": fields.Datetime.now().isoformat(),
            })
        for start in range(0, len(rows), 500):
            client.upsert("eld_dealers", rows[start:start + 500], on_conflict="id")
        return self._log("customers", "Customers sent to Beatplan", created=created, updated=updated, notes=notes)

    def _area_ids(self, client):
        return {norm_area(r["area_name"]): r["id"] for r in client.select("areas", {"select": "id,area_name"})}

    # ------------------------------------------------------------------ products -> products
    @api.model
    def push_products(self, client):
        products = self.env["product.product"].with_context(active_test=False).search(
            [("product_tmpl_id.beatplan_sync", "=", True)])
        if not products:
            return self._log("products", "No products marked 'Sell in Beatplan'")
        rows, sent, notes, skipped = [], self.env["product.product"], [], 0
        for product in products:
            if not product.default_code:
                skipped += 1
                notes.append("%s has no Internal Reference (SKU); not sent." % product.display_name)
                continue
            rows.append({
                "sku": product.default_code,
                "pack": product._beatplan_pack(),
                "display_name": product._beatplan_name(),
                "is_active": bool(product.active and product.sale_ok),
                "updated_at": fields.Datetime.now().isoformat(),
            })
            sent |= product
        result = client.upsert("products", rows, on_conflict="sku,pack")
        ids = {(r["sku"], r["pack"]): r["id"] for r in result}
        created = 0
        new_ids = []
        for product in sent:
            bp_id = ids.get((product.default_code, product._beatplan_pack()))
            if bp_id and product.beatplan_id != bp_id:
                if not product.beatplan_id:
                    created += 1
                    new_ids.append(bp_id)
                product.beatplan_id = bp_id
        if new_ids and self._flag("products_all_areas"):
            areas = client.select("areas", {"select": "area_name", "active": "is.true"})
            visibility = [{"area_name": a["area_name"], "product_id": pid, "is_active": True}
                          for pid in new_ids for a in areas]
            for start in range(0, len(visibility), 500):
                client.upsert("product_area_visibility", visibility[start:start + 500], on_conflict="area_name,product_id")
        return self._log("products", "Products sent to Beatplan", created=created,
                         updated=len(sent) - created, skipped=skipped, notes=notes)

    # ------------------------------------------------------------------ orders -> sale.order
    @api.model
    def pull_orders(self, client):
        statuses = [s.strip() for s in (self._param("order_statuses") or "PENDING,DISPATCHED,RECEIVED,PAID").split(",")
                    if s.strip() and s.strip() != "UNDER_REVIEW"]
        rows = client.select("sales_orders", {
            "select": "id,order_ref,dealer_name,customer_name,product_name,quantity,unit_price,total_amount,"
                      "discount_policy,notes,area,created_at,status",
            "status": "in.(%s)" % ",".join(statuses),
            "created_at": "gte.%s" % self._since(),
            "order": "created_at.asc",
        })
        orders = OrderedDict()
        for row in rows:
            orders.setdefault(row.get("order_ref") or row["id"], []).append(row)
        already = set(self.env["sale.order"].with_context(active_test=False).search(
            [("beatplan_order_ref", "in", list(orders))]).mapped("beatplan_order_ref"))
        labels = self.env["product.product"]._beatplan_label_map()
        created, skipped, notes = 0, 0, []
        for ref, lines in orders.items():
            if ref in already:
                continue
            first = lines[0]
            missing = [l["product_name"] for l in lines if (l.get("product_name") or "").lower() not in labels]
            if missing:
                skipped += 1
                notes.append("Order %s skipped: product(s) not linked in Odoo: %s" % (ref, ", ".join(sorted(set(missing)))))
                continue
            partner = self._partner_for_name(first.get("dealer_name"))
            if not partner:
                skipped += 1
                notes.append("Order %s skipped: no customer named '%s'." % (ref, first.get("dealer_name")))
                continue
            order_lines = []
            for line in lines:
                qty = line.get("quantity") or 0
                vals = {"product_id": labels[line["product_name"].lower()].id, "product_uom_qty": qty}
                price = float(line.get("unit_price") or 0)
                total = float(line.get("total_amount") or 0)
                if not price and total and qty:
                    price = total / qty
                if price:
                    vals["price_unit"] = price
                if line.get("discount_policy"):
                    vals["name"] = "%s\nDiscount policy: %s" % (
                        labels[line["product_name"].lower()].get_product_multiline_description_sale(),
                        line["discount_policy"])
                order_lines.append((0, 0, vals))
            note_bits = [n for n in {l.get("notes") for l in lines} if n]
            if first.get("area"):
                note_bits.append("Area: %s" % first["area"])
            try:
                with self.env.cr.savepoint():
                    order = self.env["sale.order"].create({
                        "partner_id": partner.id,
                        "client_order_ref": ref,
                        "origin": "Beatplan %s" % ref,
                        "beatplan_order_ref": ref,
                        "date_order": self._dt(first.get("created_at")) or fields.Datetime.now(),
                        "note": "\n".join(note_bits) or False,
                        "order_line": order_lines,
                    })
                    if self._flag("confirm_orders", False):
                        order.action_confirm()
                created += 1
            except Exception as exc:  # keep importing the other orders
                _logger.exception("Beatplan order %s failed", ref)
                skipped += 1
                notes.append("Order %s failed: %s" % (ref, exc))
        return self._log("orders", "Orders imported from Beatplan", created=created, skipped=skipped, notes=notes)

    def _partner_for_name(self, name, beatplan_id=None):
        Partner = self.env["res.partner"].with_context(active_test=False)
        if beatplan_id:
            partner = Partner.search([("beatplan_id", "=", beatplan_id)], limit=1)
            if partner:
                return partner
        key = norm_name(name)
        if not key:
            return Partner
        # 'green%valley%traders' finds the name whatever the spacing; then compare exactly.
        pattern = "%".join(key.split())
        for domain in ([("beatplan_sync", "=", True)], [("customer_rank", ">", 0)], []):
            for partner in Partner.search(domain + [("name", "=ilike", pattern)], limit=20):
                if norm_name(partner.name) == key:
                    if beatplan_id and not partner.beatplan_id:
                        partner.beatplan_id = beatplan_id
                    return partner
        if not self._flag("create_customers"):
            return Partner
        return Partner.create({
            "name": (name or "").strip(), "customer_rank": 1, "beatplan_sync": True,
            "beatplan_id": beatplan_id or False,
        })

    @staticmethod
    def _dt(value):
        if not value:
            return None
        value = value.replace("T", " ")[:19]
        try:
            return fields.Datetime.to_datetime(value)
        except ValueError:
            return None

    # ------------------------------------------------------------------ payments -> account.payment
    @api.model
    def pull_payments(self, client):
        rows = client.select("payments", {
            "select": "id,amount,mode,received_at,created_at,payer_name,notes,dealer_id",
            "status": "eq.validated",
            "verified": "is.true",
            "deleted_at": "is.null",
            "dealer_id": "not.is.null",
            "created_at": "gte.%s" % self._since(),
            "order": "created_at.asc",
        })
        already = set(self.env["account.payment"].search(
            [("beatplan_payment_id", "in", [r["id"] for r in rows])]).mapped("beatplan_payment_id"))
        todo = [r for r in rows if r["id"] not in already]
        if not todo:
            return self._log("payments", "Collections imported from Beatplan")
        dealer_ids = sorted({r["dealer_id"] for r in todo})
        names = {}
        for start in range(0, len(dealer_ids), 100):
            chunk = dealer_ids[start:start + 100]
            for d in client.select("eld_dealers", {"select": "id,name", "id": "in.(%s)" % ",".join(chunk)}):
                names[d["id"]] = d["name"]
        journal = self._payment_journal()
        created, skipped, notes = 0, 0, []
        for row in todo:
            partner = self._partner_for_name(names.get(row["dealer_id"]), beatplan_id=row["dealer_id"])
            if not partner:
                skipped += 1
                notes.append("Collection %s skipped: dealer not found." % row["id"])
                continue
            memo = " / ".join(x for x in ("Beatplan collection", row.get("mode"), row.get("payer_name")) if x)
            try:
                with self.env.cr.savepoint():
                    payment = self.env["account.payment"].create({
                        "payment_type": "inbound",
                        "partner_type": "customer",
                        "partner_id": partner.id,
                        "amount": float(row["amount"]),
                        "date": (self._dt(row.get("received_at") or row.get("created_at")) or fields.Datetime.now()).date(),
                        "journal_id": journal.id,
                        "memo": memo,
                        "beatplan_payment_id": row["id"],
                    })
                    if self._flag("post_payments", False):
                        payment.action_post()
                created += 1
            except Exception as exc:
                _logger.exception("Beatplan collection %s failed", row["id"])
                skipped += 1
                notes.append("Collection %s failed: %s" % (row["id"], exc))
        return self._log("payments", "Collections imported from Beatplan", created=created, skipped=skipped, notes=notes)

    def _payment_journal(self):
        journal_id = self._param("payment_journal_id")
        journal = self.env["account.journal"].browse(int(journal_id)).exists() if journal_id else None
        return journal or self.env["account.journal"].search(
            [("type", "in", ("bank", "cash")), ("company_id", "=", self.env.company.id)], limit=1)

    # ------------------------------------------------------------------ invoice numbers -> sales_orders
    @api.model
    def push_invoice_numbers(self, client):
        orders = self.env["sale.order"].search([
            ("beatplan_order_ref", "!=", False), ("beatplan_invoice_pushed", "=", False),
            ("invoice_ids.state", "=", "posted"),
        ])
        updated = 0
        for order in orders:
            invoices = order.invoice_ids.filtered(lambda m: m.state == "posted" and m.move_type == "out_invoice")
            if not invoices:
                continue
            client.update("sales_orders", {"order_ref": "eq.%s" % order.beatplan_order_ref, "invoice_no": "is.null"},
                          {"invoice_no": ", ".join(invoices.mapped("name"))})
            order.beatplan_invoice_pushed = True
            updated += 1
        return self._log("invoices", "Invoice numbers sent to Beatplan", updated=updated)
