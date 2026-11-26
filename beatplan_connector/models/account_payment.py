from odoo import fields, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    beatplan_payment_id = fields.Char("Beatplan collection", copy=False, index=True, readonly=True)

    _sql_constraints = [
        ("beatplan_payment_id_unique", "unique(beatplan_payment_id)", "This Beatplan collection was already imported."),
    ]
