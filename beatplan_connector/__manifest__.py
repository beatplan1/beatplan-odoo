{
    "name": "Beatplan Field Sales Connector",
    "summary": "Sync customers and products to the Beatplan field sales app; "
               "bring rep orders and validated collections back as sale orders and payments.",
    "description": """
Connects Odoo to a self-hosted Beatplan field sales app (Supabase).

* Customers -> Beatplan dealer directory (with area)
* Products -> Beatplan product list, switched on per area
* Approved Beatplan orders -> Odoo sale orders (quotation or confirmed)
* Validated Beatplan collections -> Odoo customer payments
* Odoo invoice numbers -> written back on the Beatplan order
""",
    "version": "18.0.1.0.0",
    "category": "Sales/Sales",
    "author": "Beatplan",
    "website": "https://beatplan.app",
    "license": "LGPL-3",
    "depends": ["sale_management", "account"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "views/beatplan_sync_log_views.xml",
        "views/res_config_settings_views.xml",
        "views/res_partner_views.xml",
        "views/product_views.xml",
        "views/sale_order_views.xml",
        "views/account_payment_views.xml",
    ],
    "images": ["static/description/banner.png"],
    "installable": True,
    "application": False,
}
