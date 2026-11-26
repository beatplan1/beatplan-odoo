from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    beatplan_order_ref = fields.Char("Beatplan order", copy=False, index=True, readonly=True)
    beatplan_invoice_pushed = fields.Boolean(copy=False, readonly=True)

    _sql_constraints = [
        ("beatplan_order_ref_unique", "unique(beatplan_order_ref)", "This Beatplan order was already imported."),
    ]
