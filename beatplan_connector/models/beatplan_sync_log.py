from odoo import fields, models


class BeatplanSyncLog(models.Model):
    _name = "beatplan.sync.log"
    _description = "Beatplan sync log"
    _order = "id desc"

    name = fields.Char(required=True)
    step = fields.Selection([
        ("customers", "Customers to Beatplan"),
        ("products", "Products to Beatplan"),
        ("orders", "Orders from Beatplan"),
        ("payments", "Collections from Beatplan"),
        ("invoices", "Invoice numbers to Beatplan"),
        ("test", "Connection test"),
    ], required=True)
    state = fields.Selection([("ok", "OK"), ("warning", "Warning"), ("error", "Error")], default="ok", required=True)
    created_count = fields.Integer("Created")
    updated_count = fields.Integer("Updated")
    skipped_count = fields.Integer("Skipped")
    message = fields.Text()
