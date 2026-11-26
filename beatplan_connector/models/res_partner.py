from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    beatplan_sync = fields.Boolean("Beatplan dealer", copy=False,
                                   help="Send this customer to the Beatplan dealer directory.")
    beatplan_id = fields.Char("Beatplan dealer ID", copy=False, index=True, readonly=True)
    beatplan_area = fields.Char("Beatplan area", help="Area name as used in Beatplan. Empty = default area.")

    _sql_constraints = [
        ("beatplan_id_unique", "unique(beatplan_id)", "This Beatplan dealer is already linked to another contact."),
    ]
