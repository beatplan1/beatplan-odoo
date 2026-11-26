# Beatplan Field Sales Connector for Odoo 18

Connects Odoo to a self-hosted Beatplan field sales app (Supabase).

| Direction | Odoo | Beatplan table |
|---|---|---|
| Odoo → Beatplan | Customers marked *Beatplan dealer* | `eld_dealers` (matched by normalised name + area; existing dealers are linked) |
| Odoo → Beatplan | Product variants of templates marked *Sell in Beatplan* | `products` (unique `sku, pack`), plus `product_area_visibility` |
| Beatplan → Odoo | Approved orders (status `PENDING`, `DISPATCHED`, `RECEIVED`, `PAID`; never `UNDER_REVIEW`) | `sales_orders`, grouped by `order_ref` → `sale.order` |
| Beatplan → Odoo | Collections with `status = validated`, `verified = true`, not deleted | `payments` → `account.payment` (inbound) |
| Odoo → Beatplan | Posted customer invoice numbers | `sales_orders.invoice_no` (only when empty) |

## Matching rules
* Order lines name the product as `Name (pack)`, as the Beatplan app writes them. Lines naming a product not linked in Odoo (e.g. "Other product") skip the whole order and are reported in the sync log.
* Dealers are matched by name ignoring case and extra spaces. Missing customers are created unless *Create missing customers* is off.
* Prices: Beatplan `unit_price` if set; else `total_amount / quantity`; else the Odoo price.
* Idempotent: `sale.order.beatplan_order_ref` and `account.payment.beatplan_payment_id` are unique.

## Settings
Sales › Configuration › Settings › *Beatplan field sales app*. The scheduled action *Beatplan: sync customers, products, orders and collections* is installed inactive; switch it on after the first manual sync.

## Tests
`odoo-bin -d test -i beatplan_connector --test-enable --test-tags=/beatplan_connector --stop-after-init`
The tests use an in-memory fake of the Beatplan API. The module was also run end to end against the real Beatplan schema served by PostgREST (the API Supabase uses).
