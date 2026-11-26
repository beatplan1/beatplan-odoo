import uuid

from odoo.tests import TransactionCase, tagged


class FakeClient:
    """In-memory stand-in for BeatplanClient (only the filters the connector uses)."""

    def __init__(self, tables):
        self.tables = tables
        self.calls = []

    def select(self, table, params=None):
        rows = list(self.tables.get(table, []))
        params = params or {}
        if "id" in params and params["id"].startswith("in.("):
            wanted = set(params["id"][4:-1].split(","))
            rows = [r for r in rows if r["id"] in wanted]
        if "status" in params:
            op, val = params["status"].split(".", 1)
            allowed = set(val.strip("()").split(",")) if op == "in" else {val}
            rows = [r for r in rows if r.get("status") in allowed]
        return rows

    def upsert(self, table, rows, on_conflict):
        self.calls.append(("upsert", table, rows))
        keys = on_conflict.split(",")
        store = self.tables.setdefault(table, [])
        out = []
        for row in rows:
            existing = next((r for r in store if all(r.get(k) == row.get(k) for k in keys)), None)
            if existing:
                existing.update(row)
                out.append(existing)
            else:
                new = dict(row)
                new.setdefault("id", str(uuid.uuid4()))
                store.append(new)
                out.append(new)
        return out

    def update(self, table, filters, values):
        self.calls.append(("update", table, filters, values))
        return []


@tagged("post_install", "-at_install")
class TestBeatplanSync(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sync = cls.env["beatplan.sync"]
        cls.env["ir.config_parameter"].sudo().set_param("beatplan_connector.default_area", "Multan")
        cls.dealer = cls.env["res.partner"].create({"name": "Green  Valley Traders", "beatplan_sync": True,
                                                    "customer_rank": 1, "phone": "0300"})
        cls.new_dealer = cls.env["res.partner"].create({"name": "Fresh Dealer", "beatplan_sync": True,
                                                        "beatplan_area": "Bahawalpur"})
        cls.urea = cls.env["product.product"].create({"name": "Urea", "default_code": "UREA",
                                                      "list_price": 4500, "beatplan_sync": True,
                                                      "beatplan_pack": "50 kg"})
        cls.dap = cls.env["product.product"].create({"name": "DAP", "default_code": "DAP",
                                                     "list_price": 12000, "beatplan_sync": True,
                                                     "beatplan_pack": "50 kg"})
        cls.nosku = cls.env["product.product"].create({"name": "No SKU", "beatplan_sync": True})
        cls.existing_dealer_id = str(uuid.uuid4())

    def _client(self, **extra):
        tables = {
            "areas": [{"id": 1, "area_name": "Multan", "active": True},
                      {"id": 2, "area_name": "Bahawal pur", "active": True}],
            "eld_dealers": [{"id": self.existing_dealer_id, "name": "Green Valley Traders",
                             "name_normalized": "green valley traders", "area_id": 1}],
            "products": [],
        }
        tables.update(extra)
        return FakeClient(tables)

    def test_push_customers_links_existing_and_creates_new(self):
        client = self._client()
        log = self.sync.push_customers(client)
        self.assertEqual(self.dealer.beatplan_id, self.existing_dealer_id, "should adopt the rep-created dealer")
        self.assertTrue(self.new_dealer.beatplan_id)
        rows = {r["id"]: r for r in client.calls[0][2]}
        self.assertEqual(rows[self.new_dealer.beatplan_id]["area_id"], 2, "area match ignores spaces/case")
        self.assertEqual(rows[self.existing_dealer_id]["name_normalized"], "green valley traders")
        self.assertEqual((log.created_count, log.updated_count), (1, 1))

    def test_push_products_and_visibility(self):
        client = self._client()
        log = self.sync.push_products(client)
        self.assertTrue(self.urea.beatplan_id)
        self.assertEqual(log.skipped_count, 1, "product without SKU is skipped")
        vis = [c for c in client.calls if c[1] == "product_area_visibility"]
        self.assertEqual(len(vis[0][2]), 2 * 2, "2 new products x 2 areas")
        # second run: nothing new, no visibility rows
        client.calls.clear()
        self.sync.push_products(client)
        self.assertFalse([c for c in client.calls if c[1] == "product_area_visibility"])

    def test_pull_orders_groups_lines_and_is_idempotent(self):
        rows = [
            {"id": "a", "order_ref": "SO-1", "dealer_name": "green valley traders", "product_name": "Urea (50 kg)",
             "quantity": 10, "unit_price": 4400, "total_amount": 44000, "status": "PENDING",
             "created_at": "2026-11-20T10:00:00+00:00", "notes": "Deliver Friday", "area": "Multan",
             "discount_policy": "Winter"},
            {"id": "b", "order_ref": "SO-1", "dealer_name": "green valley traders", "product_name": "DAP (50 kg)",
             "quantity": 2, "unit_price": 0, "total_amount": 0, "status": "PENDING",
             "created_at": "2026-11-20T10:00:00+00:00"},
            {"id": "c", "order_ref": "SO-2", "dealer_name": "Unknown Shop", "product_name": "Mystery (1 kg)",
             "quantity": 1, "status": "DISPATCHED", "created_at": "2026-11-21T10:00:00+00:00"},
            {"id": "d", "order_ref": "SO-3", "dealer_name": "Brand New Dealer", "product_name": "Urea",
             "quantity": 5, "unit_price": 0, "total_amount": 22500, "status": "PAID",
             "created_at": "2026-11-22T10:00:00+00:00"},
            {"id": "e", "order_ref": "SO-4", "dealer_name": "Green Valley Traders", "product_name": "Urea (50 kg)",
             "quantity": 1, "status": "UNDER_REVIEW", "created_at": "2026-11-22T10:00:00+00:00"},
        ]
        client = self._client(sales_orders=rows)
        log = self.sync.pull_orders(client)
        self.assertEqual((log.created_count, log.skipped_count), (2, 1))
        so1 = self.env["sale.order"].search([("beatplan_order_ref", "=", "SO-1")])
        self.assertEqual(so1.partner_id, self.dealer)
        self.assertEqual(len(so1.order_line), 2)
        urea_line = so1.order_line.filtered(lambda l: l.product_id == self.urea)
        self.assertEqual(urea_line.price_unit, 4400, "Beatplan price wins when set")
        self.assertIn("Winter", urea_line.name)
        dap_line = so1.order_line.filtered(lambda l: l.product_id == self.dap)
        self.assertEqual(dap_line.price_unit, 12000, "falls back to Odoo price")
        so3 = self.env["sale.order"].search([("beatplan_order_ref", "=", "SO-3")])
        self.assertEqual(so3.partner_id.name, "Brand New Dealer", "missing customer created")
        self.assertEqual(so3.order_line.price_unit, 4500, "unit price derived from total / qty")
        self.assertFalse(self.env["sale.order"].search([("beatplan_order_ref", "=", "SO-4")]),
                         "orders under review are not imported")
        log2 = self.sync.pull_orders(client)
        self.assertEqual(log2.created_count, 0, "second run imports nothing twice")

    def test_pull_orders_confirm(self):
        self.env["ir.config_parameter"].sudo().set_param("beatplan_connector.confirm_orders", "True")
        client = self._client(sales_orders=[
            {"id": "x", "order_ref": "SO-9", "dealer_name": "Fresh Dealer", "product_name": "DAP (50 kg)",
             "quantity": 1, "status": "PENDING", "created_at": "2026-11-20T10:00:00+00:00"}])
        self.sync.pull_orders(client)
        order = self.env["sale.order"].search([("beatplan_order_ref", "=", "SO-9")])
        self.assertEqual(order.state, "sale")

    def test_pull_payments(self):
        self.dealer.beatplan_id = self.existing_dealer_id
        other_id = str(uuid.uuid4())
        client = self._client(payments=[
            {"id": "p1", "amount": 150000, "mode": "bank", "received_at": "2026-11-20T09:00:00+00:00",
             "payer_name": "Ali", "dealer_id": self.existing_dealer_id, "status": "validated"},
            {"id": "p2", "amount": 5000, "mode": "cash", "created_at": "2026-11-21T09:00:00+00:00",
             "dealer_id": other_id, "status": "validated"},
        ])
        client.tables["eld_dealers"].append({"id": other_id, "name": "Rep Added Dealer"})
        log = self.sync.pull_payments(client)
        self.assertEqual(log.created_count, 2)
        p1 = self.env["account.payment"].search([("beatplan_payment_id", "=", "p1")])
        self.assertEqual((p1.partner_id, p1.amount, str(p1.date)), (self.dealer, 150000, "2026-11-20"))
        self.assertIn("Ali", p1.memo)
        p2 = self.env["account.payment"].search([("beatplan_payment_id", "=", "p2")])
        self.assertEqual(p2.partner_id.beatplan_id, other_id, "new customer linked to the Beatplan dealer")
        self.assertEqual(self.sync.pull_payments(client).created_count, 0)

    def test_run_all_survives_api_error(self):
        from ..models.beatplan_client import BeatplanError

        class Broken(FakeClient):
            def select(self, table, params=None):
                if table == "sales_orders":
                    raise BeatplanError("boom")
                return super().select(table, params)

        client = Broken(self._client().tables)
        self.sync.run_all(client)
        logs = self.env["beatplan.sync.log"].search([], order="id")
        self.assertIn("error", logs.mapped("state"))
        self.assertTrue(self.urea.beatplan_id, "steps before the failure are kept")
