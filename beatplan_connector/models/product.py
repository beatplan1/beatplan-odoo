from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    beatplan_sync = fields.Boolean("Sell in Beatplan", copy=False,
                                   help="Send this product (all its variants) to the Beatplan app.")
    beatplan_pack = fields.Char("Beatplan pack", help="Pack size shown to reps, e.g. 50 kg. Empty = unit of measure.")


class ProductProduct(models.Model):
    _inherit = "product.product"

    beatplan_id = fields.Char("Beatplan product ID", copy=False, index=True, readonly=True)

    def _beatplan_pack(self):
        self.ensure_one()
        return (self.product_tmpl_id.beatplan_pack or self.uom_id.name or "").strip()

    def _beatplan_name(self):
        self.ensure_one()
        return self.with_context(display_default_code=False).display_name.strip()

    def _beatplan_label(self):
        """The product name exactly as Beatplan writes it on order lines: 'Name (pack)'."""
        self.ensure_one()
        name, pack = self._beatplan_name(), self._beatplan_pack()
        if pack and not name.endswith("(%s)" % pack):
            return "%s (%s)" % (name, pack)
        return name

    @api.model
    def _beatplan_label_map(self):
        """Map every name a rep could have written for a synced product to that product."""
        result = {}
        for product in self.search([("product_tmpl_id.beatplan_sync", "=", True)]):
            for key in (product._beatplan_label(), product._beatplan_name()):
                result.setdefault(key.lower(), product)
        return result
