from odoo import _, fields, models

from .beatplan_client import BeatplanClient, BeatplanError

DEFAULT_STATUSES = "PENDING,DISPATCHED,RECEIVED,PAID"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    beatplan_url = fields.Char("Supabase URL", config_parameter="beatplan_connector.url",
                               help="Your Beatplan Supabase project URL, e.g. https://abcd.supabase.co")
    beatplan_service_key = fields.Char("Service role key", config_parameter="beatplan_connector.service_key",
                                       help="Supabase > Project Settings > API > service_role key. "
                                            "Kept on the server; never sent to browsers or phones.")
    beatplan_default_area = fields.Char("Default area", config_parameter="beatplan_connector.default_area",
                                        help="Beatplan area used for customers that have no area set.")
    beatplan_push_customers = fields.Boolean("Send customers to Beatplan",
                                             config_parameter="beatplan_connector.push_customers", default=True)
    beatplan_push_products = fields.Boolean("Send products to Beatplan",
                                            config_parameter="beatplan_connector.push_products", default=True)
    beatplan_products_all_areas = fields.Boolean("Show new products in every area",
                                                 config_parameter="beatplan_connector.products_all_areas", default=True)
    beatplan_pull_orders = fields.Boolean("Import approved orders",
                                          config_parameter="beatplan_connector.pull_orders", default=True)
    beatplan_order_statuses = fields.Char("Order statuses to import", config_parameter="beatplan_connector.order_statuses",
                                          default=DEFAULT_STATUSES,
                                          help="Beatplan order statuses that count as approved. "
                                               "Orders still UNDER_REVIEW are never imported.")
    beatplan_confirm_orders = fields.Boolean("Confirm imported orders",
                                             config_parameter="beatplan_connector.confirm_orders")
    beatplan_create_customers = fields.Boolean("Create missing customers",
                                               config_parameter="beatplan_connector.create_customers", default=True)
    beatplan_pull_payments = fields.Boolean("Import validated collections",
                                            config_parameter="beatplan_connector.pull_payments", default=True)
    beatplan_payment_journal_id = fields.Many2one(
        "account.journal", "Collections journal", domain=[("type", "in", ("bank", "cash"))],
        config_parameter="beatplan_connector.payment_journal_id")
    beatplan_post_payments = fields.Boolean("Post imported payments",
                                            config_parameter="beatplan_connector.post_payments")
    beatplan_push_invoices = fields.Boolean("Write invoice numbers back to Beatplan",
                                            config_parameter="beatplan_connector.push_invoices", default=True)
    beatplan_lookback_days = fields.Integer("Look back (days)", config_parameter="beatplan_connector.lookback_days",
                                            default=60)

    def action_beatplan_test(self):
        self.ensure_one()
        try:
            BeatplanClient(self.beatplan_url, self.beatplan_service_key).ping()
        except BeatplanError as exc:
            message, kind = str(exc), "danger"
        else:
            message, kind = _("Connected to Beatplan."), "success"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Beatplan"), "message": message, "type": kind, "sticky": kind == "danger"},
        }

    def action_beatplan_sync_now(self):
        self.env["beatplan.sync"].run_all()
        return self.env["ir.actions.act_window"]._for_xml_id("beatplan_connector.action_beatplan_sync_log")
