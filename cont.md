Here is the codebase investigation for building the Cashier restriction addon. Nothing in the workspace or Docker environment was modified, and all secrets, passwords, and customer data are omitted.

---

## 1. Odoo Environment, Architecture, Addons Paths & Test Command

- **Odoo Version & Edition**: Odoo **`18.0-20261215`** (`version_info = (18, 0, 0, 'final', 0, '')`), **Community** edition (verified directly in the pinned image; no Enterprise addons).
- **How It Runs**: Docker Compose ([compose.yaml](file:///home/zaid/Desktop/pulse-odoo18/compose.yaml)) controlled by the [pulse](file:///home/zaid/Desktop/pulse-odoo18/pulse) CLI script, running a two-node Central + Till topology:
  - **Image**: `odoo@sha256:e8a19805ceb349f5b0755516a49adb367b95e40be1f479dd49a5c431c632a2aa` + `postgres:17` (`17.10`).
  - **Central**: `pulse-center` ([start-center.sh](file:///home/zaid/Desktop/pulse-odoo18/scripts/start-center.sh), sets `POS_SYNC_ROLE=central`, runs TLS proxy [proxy.py](file:///home/zaid/Desktop/pulse-odoo18/scripts/proxy.py) on `:8443`) + `pulse-center-db`.
  - **Till**: `pulse-till` ([start-till.sh](file:///home/zaid/Desktop/pulse-odoo18/scripts/start-till.sh), sets `POS_SYNC_ROLE=till`, `POS_SYNC_URL=https://pulse-center:8443`) + `pulse-till-db`.
  - **Browser Proxy**: `pulse-browser` ([browser.py](file:///home/zaid/Desktop/pulse-odoo18/scripts/browser.py)) exposes Till on `127.0.0.1:18069` and Central on `127.0.0.1:18070`.
  - **Database**: `odoo18` (`dbfilter = ^odoo18$`, `list_db = False`, `workers = 0`; Central has `max_cron_threads = 0`, Till has `max_cron_threads = 1`).
- **Addons Paths**: Identical in [odoo-center.conf](file:///home/zaid/Desktop/pulse-odoo18/config/odoo-center.conf) and [odoo-till.conf](file:///home/zaid/Desktop/pulse-odoo18/config/odoo-till.conf):
  ```ini
  addons_path = /mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons
  ```
  Host `./custom_addons` is bind-mounted read-only at `/mnt/extra-addons:ro`.
- **Exact Command to Run Tests**:
  Following the `docker compose run` pattern in [pulse](file:///home/zaid/Desktop/pulse-odoo18/pulse#L156-L162) (run from `/home/zaid/Desktop/pulse-odoo18` against a cloned/isolated test DB—never against live data, since `-i`/`-u` and test runs mutate/require DB state):
  ```bash
  # 1. Ensure Postgres is up (e.g., pulse-center-db) and create/clone a throwaway DB (e.g., odoo18_test)
  docker compose -f compose.yaml up -d pulse-center-db

  # 2. Run tests for a specific addon (installing/upgrading it on the test DB):
  docker compose -f compose.yaml run --rm --no-deps --entrypoint /entrypoint.sh pulse-center \
    odoo -c /etc/odoo/odoo.conf -d odoo18_test --db-filter=^odoo18_test$ \
    -i <new_addon> --test-enable --test-tags /<new_addon> \
    --stop-after-init --no-http --max-cron-threads=0

  # To run existing Pulse tests (both use @tagged('post_install', '-at_install')):
  docker compose -f compose.yaml run --rm --no-deps --entrypoint /entrypoint.sh pulse-center \
    odoo -c /etc/odoo/odoo.conf -d odoo18_test --db-filter=^odoo18_test$ \
    -u pos_sync,central_to_till --test-enable --test-tags /pos_sync,/central_to_till \
    --stop-after-init --no-http --max-cron-threads=0
  ```
  > Note: `--db-filter` overrides `dbfilter = ^odoo18$` in `odoo-center.conf` when running against a test database name other than `odoo18`. Also note that existing tests (`pos_sync`, `central_to_till`) are tagged `@tagged('post_install', '-at_install')`.

---

## 2. Installed Modules (Custom & Third-Party)

**Database check caveat**: `pulse-center-db` and `pulse-till-db` are currently **stopped** (`Exited (0)`), so the live `ir_module_module` table was **not** queried. Below are (A) all modules present on disk in `/home/zaid/Desktop/pulse-odoo18/custom_addons` and (B) the installed module snapshot from `backups/pulse-center-20261221-003944.zip` (`manifest.json`, taken 2026-12-21).

### A. Modules on disk in `custom_addons` (19 total)

| Module | Version | License | Author | Depends | In 2026-12-21 Backup? |
|---|---|---|---|---|---|
| `pos_sync` | `18.0.22.0.0` | LGPL-3 | *(Pulse)* | `point_of_sale` | Yes (`18.0.12.0.0`) |
| `pos_cashier_restrictions` | `18.0.2.0.0` | LGPL-3 | *(Pulse)* | `point_of_sale` | No *(activated Dec 24 per test report)* |
| `central_to_till` | `18.0.1.10.0` | LGPL-3 | zaidV | `point_of_sale`, `stock`, `pos_sync` | No *(tested Dec 24 per test report)* |
| `advanced_pos_reports` | `18.0.1.0.1` | LGPL-3 | ZV / Cybrosys | `point_of_sale` | Yes |
| `custom_receipts_for_pos` | `18.0.1.0.5` | AGPL-3 | ZV / Cybrosys | `base`, `point_of_sale` | Yes |
| `eh_account_base` | `18.0.1.8.1` | LGPL-3 | ZV | `account` | Yes |
| `eh_account_dashboard` | `18.0.1.5.5` | LGPL-3 | ZV | `eh_account_base`, `eh_account_dynamic_reports`, `account` | Yes |
| `eh_account_dynamic_reports` | `18.0.1.8.5` | LGPL-3 | ZV | `eh_account_base` | Yes |
| `muk_web_appsbar` | `18.0.1.1.7` | LGPL-3 | ZV (MuK) | `base_setup`, `web` | Yes |
| `muk_web_chatter` | `18.0.1.2.7` | LGPL-3 | ZV (MuK) | `mail` | Yes |
| `muk_web_colors` | `18.0.1.0.6` | LGPL-3 | ZV (MuK) | `base_setup`, `web_editor` | Yes |
| `muk_web_dialog` | `18.0.1.0.5` | LGPL-3 | ZV (MuK) | `web` | Yes |
| `muk_web_theme` | `18.0.1.2.5` | LGPL-3 | ZV (MuK) | `muk_web_chatter`, `muk_web_dialog`, `muk_web_appsbar`, `muk_web_colors` | Yes |
| `novator_stock_audit` | `18.0.1.2.8` | LGPL-3 | Novator Tech | `stock` | No *(status in live DB unknown)* |
| `odoshare_reports` | `18.0.1.3.1` | OPL-1 | OdoShare | `account` | Yes |
| `odoshare_reports_accounting` | `18.0.1.0.5` | OPL-1 | OdoShare | `odoshare_reports` | Yes |
| `om_user_audit` | `0.9.1` (`18.0.0.9.1`) | LGPL-3 | Odoo Mates | `base`, `web`, `mail` | Yes |
| `query_deluxe` | `18.0.0.1` | AGPL-3 | ZV / Yvan Dotet | `base`, `mail` | Yes |
| `zehntech_recycle_bin` | `18.0.1.0.6` | OPL-1 | Zehntech | `sale_management`, `contacts`, `base`, `web` | Yes |

### B. Core Odoo 18 Modules Installed (from 2026-12-21 backup `manifest.json`)
`account`, `account_add_gln`, `account_edi_ubl_cii`, `account_payment`, `analytic`, `auth_signup`, `auth_totp`, `auth_totp_mail`, `auth_totp_portal`, `barcodes`, `barcodes_gs1_nomenclature`, `base`, `base_import`, `base_import_module`, `base_install_request`, `base_setup`, `bus`, `contacts`, `digest`, `google_gmail`, `html_editor`, `iap`, `iap_mail`, `l10n_us`, `l10n_us_account`, `mail`, `mail_bot`, `onboarding`, `partner_autocomplete`, `payment`, `phone_validation`, `point_of_sale`, `portal`, `pos_epson_printer`, `pos_online_payment`, `pos_sale`, `pos_sms`, `privacy_lookup`, `product`, `purchase`, `purchase_edi_ubl_bis3`, `purchase_stock`, `resource`, `resource_mail`, `sale`, `sale_async_emails`, `sale_edi_ubl`, `sale_management`, `sale_pdf_quote_builder`, `sale_purchase`, `sale_purchase_stock`, `sale_sms`, `sale_stock`, `sales_team`, `sms`, `snailmail`, `snailmail_account`, `spreadsheet`, `spreadsheet_account`, `spreadsheet_dashboard`, `spreadsheet_dashboard_account`, `spreadsheet_dashboard_sale`, `spreadsheet_dashboard_stock_account`, `stock`, `stock_account`, `stock_sms`, `uom`, `utm`, `web`, `web_editor`, `web_tour`, `web_unsplash`.

*(Notable POS core extensions installed: `pos_sale`, `pos_online_payment`, `pos_sms`, `pos_epson_printer`. Not installed: `pos_restaurant`, `pos_hr`, `pos_loyalty`, `pos_discount`—though `pos_cashier_restrictions` supports `pos_discount` if enabled.)*

---

## 3. Every Custom Change to `point_of_sale`

Five custom addons modify `point_of_sale` directly (plus `odoshare_reports` queries POS models via JS).

### 3.1 `pos_cashier_restrictions` (POS UI tweaks only — no security/menu/RPC restrictions)
- **[pos_config.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/pos_config.py)**: Non-stored computed field on `pos.config` driven by `POS_SYNC_ROLE == 'till'`:
  ```python
  class PosConfig(models.Model):
      _inherit = 'pos.config'

      hide_till_actions_and_customer = fields.Boolean(compute='_compute_till_restrictions')

      def _compute_till_restrictions(self):
          restricted = os.getenv('POS_SYNC_ROLE') == 'till'
          for config in self:
              config.hide_till_actions_and_customer = restricted
  ```
- **[pos_order.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/pos_order.py)**: Adds plain-text `contact_name` and `contact_phone` fields on `pos.order`.
- **[views/pos_order_views.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/views/pos_order_views.xml)**: Adds `contact_name`/`contact_phone` (readonly) to `point_of_sale.view_pos_order_tree` and `point_of_sale.view_pos_pos_form`.
- **POS JS/XML patches** (`point_of_sale._assets_pos`):
  - [control_buttons.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/static/src/xml/control_buttons.xml): When `pos.config.hide_till_actions_and_customer` is true (on tills), hides `OrderlineNoteButton`, `SelectPartnerButton`, `more-btn` (Actions dialog), `mobile-more-button`, `partner-button`, and `js_invoice`; adds a standalone Global Discount button (`clickDiscount()`) and a per-line remove button (`removeTillLine(line)`). Always adds a "Customer Info" button on `PaymentScreenButtons`.
  - [order_summary.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/static/src/order_summary.js): Patches `OrderSummary.prototype` (`removeTillLine`, `isTillDiscountLine`, `updateSelectedOrderline` locking the global discount line).
  - [customer_info.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/static/src/customer_info.js) & [customer_info.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/static/src/xml/customer_info.xml): Patches `PaymentScreen.prototype` (`customerInfoLabel`, `editCustomerInfo`) with `CustomerInfoPopup`.
- **Security**: None.

### 3.2 `pos_sync`
- **Python overrides**:
  - [bridge.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/bridge.py):
    - `pos.session` (`Shift`): adds `pilot_shift`, `sync_source_shift` (unique SQL constraint); overrides `_set_opening_control_data`, `try_cash_in_out`, and `_validate_session` to stage events in `pos.sync.stage` via `sudo()` on tills.
    - `pos.order` (`Order`): overrides `sync_from_ui` to stage paid orders in `pos.sync.stage` via `sudo()` on tills.
    - `pos.sync.stage` (`Queue`): internal queue model (**no** `ir.model.access.csv` — intentional: *"No queue access grants for ordinary users"*).
    - HTTP Controller `Sync(http.Controller)` ([bridge.py#L430-L510](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/bridge.py#L430-L510)): Bearer-authenticated Central endpoints `/api/sync/v1/open`, `/api/sync/v1/cash`, `/api/sync/v1/close`, `/api/sync/v1/push`, `/api/sync/v1/bootstrap`.
  - [monitor.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/monitor.py#L65-L85): Extends `pos.config` with `sync_receipt_code` and RPC method `till_sync_status` (**must remain callable by cashiers!**):
    ```python
    class PosConfig(models.Model):
        _inherit = 'pos.config'

        sync_receipt_code = fields.Char(compute='_compute_sync_receipt_code')

        def till_sync_status(self, details=False):
            self.ensure_one()
            if not self.env.user.has_group('point_of_sale.group_pos_user'):
                raise AccessError('POS user required')
            self.check_access('read')
            if (os.getenv('POS_SYNC_ROLE') != 'till' or str(self.id) != os.getenv('POS_SYNC_CONFIG')
                    or self.company_id not in self.env.companies):
                return {}
            return self._till_channels(bool(details))
    ```
  - [closing.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/closing.py#L28-L57): Overrides `pos.session._accumulate_amounts`, `pos.session._create_bank_payment_moves`, and `account.bank.statement.line.create` (only active inside a `ContextVar` during Central sync replay).
  - [cash.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/cash.py#L14-L32): Adds `pos_sync_moved_at` on `account.bank.statement.line` and overrides `pos.session._prepare_account_bank_statement_line_vals`.
  - [tax_identity.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/tax_identity.py#L29-L36): Sets `context={'active_test': False}` on `pos.order.line.tax_ids` and `tax_ids_after_fiscal_position`.
  - [posting.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/posting.py#L9-L17): Overrides `stock.picking._set_scheduled_date` (sentinel-gated for Central replay).
- **POS JS/XML patches** (`point_of_sale._assets_pos`):
  - [receipt_code.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/static/src/receipt_code.js): Patches `PosStore.prototype.generate_unique_id` to prepend `this.config.sync_receipt_code`.
  - [sync_status.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/static/src/sync_status.js) & [sync_status.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/static/src/sync_status.xml): Patches `Navbar.prototype` to poll `orm.call("pos.config", "till_sync_status", [[this.pos.config.id]])` every 30s and on window focus, and `[[configId], true]` when the status pill is clicked.
- **Data/Views/Security**: Only [cron.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/cron.xml). No `ir.model.access.csv` or views.

### 3.3 `central_to_till`
- **Python overrides**:
  - [models/sync_change.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/models/sync_change.py#L81-L153): Extends `pos.config` with `till_catalog_revision`, `_till_channels`, `_notify_till_catalog` (sends bus event `TILL_CATALOG_UPDATED`).
  - [models/catalog_hooks.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/models/catalog_hooks.py#L127-L165): Extends `pos.category` (plus `product.template`, `product.product`, `product.attribute`, `product.attribute.value`, `product.tag`, `product.packaging`, `product.template.attribute.value`) with `sync_uuid`, change logging on Central, and edit/delete guards on Till.
  - [models/stock_hooks.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/models/stock_hooks.py): Overrides `ir.ui.menu._visible_menu_ids` (see §4) and `stock.quant` `create`/`write` to maintain `central.stock.alert` for POS source locations on Central.
  - [controllers/catalog_api.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/controllers/catalog_api.py): Bearer-auth `GET /api/sync/v1/catalog/changes`.
- **POS JS/XML patches** (`point_of_sale._assets_pos`):
  - [static/src/catalog_banner.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/static/src/catalog_banner.js) & [catalog_banner.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/static/src/catalog_banner.xml): Patches `Navbar.prototype` to subscribe to `${odoo.access_token}-TILL_CATALOG_UPDATED` on `bus_service` and periodically call `orm.read("pos.config", [this.pos.config.id], ["till_catalog_revision"])` (**must remain callable by cashiers!**).
- **Views & Security**:
  - [views/sync_views.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/views/sync_views.xml#L152-L181): Adds `menu_central_to_till_root` under `point_of_sale.menu_point_config_product` with `groups="point_of_sale.group_pos_manager"`.
  - [security/ir.model.access.csv](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/security/ir.model.access.csv): Grants `point_of_sale.group_pos_user` read-only (`1,0,0,0`) on `central.sync.change`, `central.stock.alert`, `central.sync.error`, `till.sync.log` (and full CRUD to `group_pos_manager`).

### 3.4 `custom_receipts_for_pos`
- **Python**: [models/pos_config.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/models/pos_config.py) adds `receipt_design_id`, `design_receipt`, `logo`, `is_custom_receipt` to `pos.config`; [models/pos_receipt.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/models/pos_receipt.py) defines `pos.receipt`.
- **Security**: [security/ir.model.access.csv](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/security/ir.model.access.csv) grants **`base.group_user` full CRUD (`1,1,1,1`)** on `pos.receipt`!
  ```csv
  access_pos_receipt_user,access.pos.receipt.user,model_pos_receipt,base.group_user,1,1,1,1
  ```
- **Views**: [views/pos_config_views.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/views/pos_config_views.xml) extends `point_of_sale.pos_config_view_form`; [views/pos_receipt_views.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/views/pos_receipt_views.xml) adds menu `pos_receipt_menu_action` under `point_of_sale.menu_point_config_product` (no explicit `groups`, inherits parent's `group_pos_manager`).
- **POS JS/XML**: [static/src/js/receipt_design.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/static/src/js/receipt_design.js) patches `OrderReceipt.prototype`; [static/src/xml/order_receipt.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/custom_receipts_for_pos/static/src/xml/order_receipt.xml) inherits `point_of_sale.OrderReceipt`.

### 3.5 `advanced_pos_reports` (IMPORTANT for POS load & RPC blocking!)
- **Python**:
  - [models/pos_config.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/advanced_pos_reports/models/pos_config.py): **Injects `stock.location` into POS boot data without `sudo()`**, and exposes `get_location_summary`:
    ```python
    class PosSession(models.Model):
        _inherit = 'pos.session'

        @api.model
        def _load_pos_data_models(self, config_id):
            data = super()._load_pos_data_models(config_id)
            data += ['stock.location']
            return data

    class StockLocation(models.Model):
        _inherit = 'stock.location'

        @api.model
        def _load_pos_data_fields(self, config_id):
            return ['id', 'name']

        def _load_pos_data(self, data):
            fields = self._load_pos_data_fields(data['pos.config']['data'][0]['id'])
            domain = [('usage', '=', 'internal')]
            return {
                'data': self.search_read(domain, fields, load=False) if domain is not False else [],
                'fields': fields,
            }
    ```
    *(Note: `pos.session.load_data` wraps each model's `_load_pos_data` in `try/except AccessError`, returning an error entry instead of crashing the load, unless JS assumes locations exist.)*
  - [models/pos_order.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/advanced_pos_reports/models/pos_order.py) & [models/pos_payment.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/advanced_pos_reports/models/pos_payment.py): Add public RPC methods `pos.order.get_category_summary`, `get_product_summary`, `get_order_summary`, `pos.payment.get_payment_summary`, and `pos.config.get_location_summary` — **several run raw SQL without group checks** (a key RPC surface to block for Cashiers!).
- **POS JS/XML**: Patches `ControlButtons.prototype` and `point_of_sale.ControlButtons` (`Category`, `Location`, `Order`, `Payment`, `Product` summary buttons inside the `showRemainingButtons` Actions dialog — hidden on tills by `pos_cashier_restrictions`, visible on Central).
- **Views & Security**: [wizard/advanced_pos_reports_wizard.xml](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/advanced_pos_reports/wizard/advanced_pos_reports_wizard.xml) adds `pos_sale_top_selling_menu` and `pos_sale_ongoing_menu` under `point_of_sale.menu_point_rep`; [security/ir.model.access.csv](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/advanced_pos_reports/security/ir.model.access.csv) restricts both wizards to `point_of_sale.group_pos_manager`.

### 3.6 `odoshare_reports` (Indirect)
- [static/src/report_defs.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/odoshare_reports/static/src/report_defs.js#L111-L284) defines client-side reports over `report.pos.order`, `pos.order`, `pos.session`, and `pos.payment` under client action `odoshare_reports.action_reports` (`tag='odoshare_reports'`, no `groups` restriction on the action itself).

---

## 4. Existing Addons Overriding Menus, Controllers, `ir.ui.menu`, `check_access`, `get_views`, or ORM Hooks

**None** of the existing addons override `check_access`, `get_views`, `web.Home` (`/web`, `/odoo`), or `web.Action` (`/web/action/load`, `/web/action/run`, `/web/action/load_breadcrumbs`), nor do any restrict URLs/actions/RPCs for cashiers. However, **four existing addons hook the exact layers your new addon will interact with**:

### 4.1 `central_to_till` — overrides `ir.ui.menu._visible_menu_ids`
[central_to_till/models/stock_hooks.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/models/stock_hooks.py#L7-L16):
```python
class StockAlertMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _visible_menu_ids(self, debug=False):
        ids = super()._visible_menu_ids(debug)
        if sync_role() == 'central':
            return ids
        alert = self.env.ref('central_to_till.menu_central_stock_alert', raise_if_not_found=False)
        return ids - {alert.id} if alert else ids
```
*(Your addon's `_visible_menu_ids` override should also call `super()` and narrow the returned set.)*

### 4.2 `om_user_audit` — overrides Web/RPC Controllers, `ir.http`, `execute_cr`, and `base` ORM
- **[om_user_audit/controllers/main.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/om_user_audit/controllers/main.py)**:
  - Subclasses `DataSet` (`call_kw`, `call_button`), `WebJsonController` (`_get_action`), `Export` (`get_fields`), `CSVExport` (`web_export_csv`), `ExcelExport` (`web_export_xlsx`), `Session` (`destroy`, `logout`), and `ReportController` (`report_routes`).
  - Monkey-patches `odoo.addons.base.controllers.rpc.dispatch_rpc`:
    ```python
    base_rpc.dispatch_rpc = with_address(base_rpc.dispatch_rpc)
    ```
- **[om_user_audit/models/client_call.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/om_user_audit/models/client_call.py)**: Monkey-patches `odoo.service.model.execute_cr` (handles XML-RPC / JSON-RPC `/xmlrpc/2/object` & `/jsonrpc`).
- **[om_user_audit/models/ir_http.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/om_user_audit/models/ir_http.py)**: Overrides `ir.http._authenticate_explicit` to enforce idle session timeout.
- **[om_user_audit/models/base.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/om_user_audit/models/base.py)**: Overrides `create`, `write`, `unlink`, `read`, `web_read`, `search_read`, `web_search_read`, `web_read_group`, `formatted_read_group`, `export_data`, `load` on `base` (non-blocking audit logging; skips when `self.env.su`).
- **Implication**: Always use `super()` in any controller/model override; remember `/xmlrpc/2/<service>` and `/jsonrpc` go through `base.controllers.rpc.dispatch_rpc` -> `odoo.service.model.execute_cr`, while `/web/dataset/call_kw`, `/web/dataset/call_button`, `/web/dataset/resequence`, `/web/action/*`, `/web/export/*`, `/web/pivot/export_xlsx`, `/json/<subpath>`, `/json/1/<subpath>`, `/report/*`, and `/pos/sale_details_report` are separate HTTP routes.

### 4.3 `zehntech_recycle_bin` — global `base.unlink()` hook (WATCH OUT!)
[zehntech_recycle_bin/models/base_model.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/zehntech_recycle_bin/models/base_model.py#L22-L109):
- Overrides `base.unlink()` for every model NOT in `bypass_models` or ICP `recycle_bin.exclude_models`.
- **`pos.order`, `pos.order.line`, `pos.payment`, `pos.session`, `pos.config` are NOT in `bypass_models`.**
- When unlinking any non-bypassed record, it calls `self.env['recycle.bin'].create(...)` **without `sudo()`** (and `self.env['ir.model'].search(...)` without `sudo()`), while [zehntech_recycle_bin/security/ir.model.access.csv](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/zehntech_recycle_bin/security/ir.model.access.csv) only gives `base.group_user` read (`1,0,0,0`) on `recycle.bin`!
- **Implication**: If a cashier cancels/deletes a draft `pos.order` or `pos.order.line` (or if your addon blocks `recycle.bin` / `ir.model` access during RPC), `BaseModelExtended.unlink()` can fail with `AccessError` unless those models are in `recycle_bin.exclude_models` or `unlink()` runs under `sudo()` (like `pos.session._delete_session()`).

### 4.4 `muk_web_appsbar` & `muk_web_theme` — App Menu / Sidebar / Command Palette UI
- [muk_web_appsbar/static/src/webclient/menus/app_menu_service.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/muk_web_appsbar/static/src/webclient/menus/app_menu_service.js): Computes sidebar/app-switcher items directly from `menu.getMenuAsTree('root')` (which comes from `ir.ui.menu.load_web_menus` -> `_visible_menu_ids`).
- [muk_web_theme/static/src/webclient/appsmenu/appsmenu.js](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/muk_web_theme/static/src/webclient/appsmenu/appsmenu.js): Opens the command palette (`/` search) when typing in the apps menu; it also relies on Odoo's `menu` service.
- All four `muk_web_*` modules override `ir.http.session_info()` to append UI preferences (`has_appsbar_image`, `chatter_position`, `dialog_size`, `has_background_image`).

---

## 5. Existing Cashier / POS Groups, Implications, Access Rights & Record Rules

There is **no existing Cashier group** in either core Odoo 18 or `custom_addons`. Only the two standard POS groups exist, defined in `point_of_sale/security/point_of_sale_security.xml`:

```xml
<record id="group_pos_user" model="res.groups">
    <field name="name">User</field>
    <field name="category_id" ref="base.module_category_sales_point_of_sale"/>
</record>
<record id="group_pos_manager" model="res.groups">
    <field name="name">Administrator</field>
    <field name="category_id" ref="base.module_category_sales_point_of_sale"/>
    <field name="implied_ids" eval="[(4, ref('group_pos_user')), (4, ref('stock.group_stock_user'))]"/>
    <field name="users" eval="[(4, ref('base.user_root')), (4, ref('base.user_admin'))]"/>
</record>
```

### What they imply
- `point_of_sale.group_pos_user`: implies **nothing** explicitly. (Every internal user also has `base.group_user`, which implies `purchase.group_send_reminder` and `base.group_no_one` when debug mode is active.)
- `point_of_sale.group_pos_manager`: implies `point_of_sale.group_pos_user` and `stock.group_stock_user`. Also added to `base.default_user`.

### Critical Hardcoded `group_pos_user` Checks in This Codebase
Any Cashier group **must either imply `point_of_sale.group_pos_user`** (and then restrict what Cashiers can access on top of it) **or** override all four of these checks:
1. `point_of_sale/models/pos_session.py:352` (`PosSession.create`): `if self.env.user.has_group('point_of_sale.group_pos_user'): sessions = super(PosSession, self.sudo()).create(vals_list)`
2. `point_of_sale/models/pos_session.py:429` (`PosSession._validate_session`): `sudo = self.env.user.has_group('point_of_sale.group_pos_user')` — retries `_create_account_move` with `sudo()` on `AccessError` **only** if this is true!
3. `point_of_sale/models/pos_session.py:752` (`PosSession.get_closing_control_data`): `if not self.env.user.has_group('point_of_sale.group_pos_user'): raise AccessError(...)`
4. [pos_sync/monitor.py#L78](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/monitor.py#L78) (`PosConfig.till_sync_status`): `if not self.env.user.has_group('point_of_sale.group_pos_user'): raise AccessError('POS user required')`

### Access Rights (`ir.model.access.csv`) for `group_pos_user` across Installed/Custom Addons

From `point_of_sale/security/ir.model.access.csv`:

| Model | R | W | C | D |
|---|---|---|---|---|
| `pos.config` | 1 | 1 | 0 | 0 |
| `pos.session` | 1 | 1 | 1 | 0 |
| `pos.order` | 1 | 1 | 1 | 1 |
| `pos.order.line` | 1 | 1 | 1 | 1 |
| `pos.pack.operation.lot` | 1 | 1 | 1 | 1 |
| `pos.payment` | 1 | 1 | 1 | 1 |
| `pos.payment.method` | 1 | 0 | 0 | 0 |
| `pos.category` | 1 | 0 | 0 | 0 |
| `pos.printer` | 1 | 0 | 0 | 0 |
| `pos.bill` | 1 | 1 | 1 | 1 |
| `pos.note` | 1 | 0 | 0 | 0 |
| `pos.close.session.wizard` | 1 | 1 | 1 | 0 |
| `report.pos.order` | 1 | 0 | 0 | 0 |
| `stock.picking` | 1 | 1 | 1 | 1 |
| `stock.move` | 1 | 1 | 1 | 1 |
| `stock.warehouse` | 1 | 0 | 0 | 0 |
| `account.journal` | 1 | 0 | 0 | 0 |
| `account.bank.statement.line` | 1 | 1 | 1 | 0 |
| `account.cash.rounding` | 1 | 0 | 0 | 0 |
| `account.move` | 1 | 0 | 0 | 0 |
| `account.move.line` | 1 | 0 | 0 | 0 |
| `product.product`, `product.template`, `product.pricelist`, `product.supplierinfo`, `product.packaging`, `product.combo`, `product.combo.item` | 1 | 0 | 0 | 0 |
| `barcode.nomenclature`, `barcode.rule`, `decimal.precision` | 1 | 0 | 0 | 0 |

Additional installed/custom CSV entries touching `group_pos_user` / `group_pos_manager` / `base.group_user`:
- **`central_to_till`**: `group_pos_user` gets read (`1,0,0,0`) on `central.sync.change`, `central.stock.alert`, `central.sync.error`, `till.sync.log`; `group_pos_manager` gets full CRUD.
- **`advanced_pos_reports`**: `group_pos_manager` gets R/W/C on `pos.sale.top.selling`, `pos.sale.ongoing` (`group_pos_user` has none).
- **`custom_receipts_for_pos`**: `base.group_user` gets full CRUD (`1,1,1,1`) on `pos.receipt`.
- **`pos_sale`**: `group_pos_manager` gets full CRUD on `crm.team`.
- **`pos_online_payment`**: `group_pos_manager` gets read on `payment.provider`.

*(Note: `group_pos_user` has **no** direct `ir.model.access` row for `stock.location`—only `group_pos_manager` gets read on `stock.location` in `point_of_sale`, though `stock` itself grants `stock.group_stock_user`.)*

### Record Rules (`ir.rule`) in `point_of_sale_security.xml` & `pos_sale_security.xml`
- **Global multi-company rules** (`company_id in company_ids` or `config_id.company_id in company_ids`):
  - `rule_pos_multi_company` (`pos.order`)
  - `rule_pos_order_line_multi_company` (`pos.order.line`)
  - `rule_pos_session_multi_company` (`pos.session`)
  - `rule_pos_config_multi_company` (`pos.config`)
  - `rule_pos_order_report_multi_company` (`report.pos.order`)
  - `rule_pos_payment_method_multi_company` (`pos.payment.method`)
  - `rule_pos_payment_multi_company` (`pos.payment`)
- **Group-specific rules for `group_pos_user`**:
  - `rule_pos_bank_statement_line_user` (`account.bank.statement.line`): `[('pos_session_id', '!=', False)]`
  - `rule_invoice_pos_user` (`account.move`): `[('pos_order_ids', '!=', False)]`
  - `rule_invoice_line_pos_user` (`account.move.line`): `[('move_id.pos_order_ids', '!=', False)]`
- **Group-specific rules for `group_pos_manager`**:
  - `product_attribute_custom_value_pos_rule` (`product.attribute.custom.value`): `[(1, '=', 1)]`
  - `pos_sale.pos_sale_rule_pos_channel_pos_manager` (`crm.team`): `[(1, '=', 1)]`

---

## 6. Menus Visible to a POS User & the Dashboard Action

For a non-debug internal user whose only groups are `base.group_user` + `point_of_sale.group_pos_user` (assuming no extra `product.group_product_variant` / `product.group_product_pricelist` toggles are set on `base.group_user`):

### A. Under Point of Sale (`point_of_sale.menu_point_root`)

| Menu XML ID | Label | Action XML ID | Action Type / Model / Path |
|---|---|---|---|
| `point_of_sale.menu_point_root` | Point of Sale | *(folder)* | `groups="group_pos_manager,group_pos_user"` |
| `point_of_sale.menu_pos_dashboard` | **Dashboard** | `point_of_sale.action_pos_config_kanban` | `act_window`, `pos.config`, `path="point-of-sale"` |
| `point_of_sale.menu_point_of_sale` | Orders | *(folder)* | — |
| └ `point_of_sale.menu_point_ofsale` | Orders | `point_of_sale.action_pos_pos_form` | `act_window`, `pos.order`, `path="pos-orders"` |
| └ `point_of_sale.menu_pos_payment` | Payments | `point_of_sale.action_pos_payment_form` | `act_window`, `pos.payment` |
| └ `point_of_sale.menu_pos_preparation_printer` | Preparation Printers | `point_of_sale.action_pos_printer_form` | `act_window`, `pos.printer` |
| └ `point_of_sale.menu_point_of_sale_customer` | Customers | `account.res_partner_action_customer` | `act_window`, `res.partner`, `path="customers"` |
| `point_of_sale.pos_config_menu_catalog` | Products | *(folder)* | — |
| └ `point_of_sale.menu_pos_products` | Products | `point_of_sale.product_template_action_pos_product` | `act_window`, `product.template` |
| └ `point_of_sale.menu_product_combo` | Combo Choices | `product.product_combo_action` | `act_window`, `product.combo` |
| *(if Variants enabled)* `point_of_sale.pos_config_menu_action_product_product` | Product Variants | `point_of_sale.product_product_action` | `act_window`, `product.product` (`groups="product.group_product_variant"`) |
| *(if Pricelists enabled)* `point_of_sale.pos_config_menu_action_product_pricelist` | Pricelists | `product.product_pricelist_action2` | `act_window`, `product.pricelist` (`groups="product.group_product_pricelist"`) |
| `point_of_sale.menu_point_rep` | Reporting | *(folder)* | — |
| └ `point_of_sale.menu_report_pos_order_all` | Orders | `point_of_sale.action_report_pos_order_all` | `act_window`, `report.pos.order` |

*(Hidden from `group_pos_user`: `menu_pos_session_all`, `menu_point_config_product` + all its children including `central_to_till` & `custom_receipts_for_pos`, `menu_report_order_details`, `menu_report_daily_details`, and `advanced_pos_reports` wizard menus—because of `group_pos_manager` on the menu or model ACL.)*

### B. Other Top-Level Apps Visible to a POS User (via `base.group_user` / no group)

| Root Menu XML ID | App | Visible Child Menu XML IDs & Actions |
|---|---|---|
| `mail.menu_root_discuss` | Discuss | Root action `mail.action_discuss` (`ir.actions.client`, `path="discuss"`); Configuration → `mail.menu_notification_settings` (`mail.discuss_notification_settings_action`), `mail.menu_call_settings` (`mail.discuss_call_settings_action`), `mail.menu_canned_responses` (`mail.mail_canned_response_action`, `mail.canned.response`) |
| `contacts.menu_contacts` | Contacts | `contacts.res_partner_menu_contacts` → `contacts.action_contacts` (`res.partner`, `path="contacts"`) |
| `spreadsheet_dashboard.spreadsheet_dashboard_menu_root` | Dashboards | Root & `spreadsheet_dashboard_menu_dashboard` → `spreadsheet_dashboard.ir_actions_dashboard_action` (`ir.actions.client`, `path="dashboards"`); Configuration → `spreadsheet_dashboard_menu_configuration_dashboards` (`spreadsheet.dashboard.group`) |
| `zehntech_recycle_bin.menu_recycle_bin_root` | Recycle Bin | `zehntech_recycle_bin.menu_recycle_bin` → `action_recycle_bin` (`recycle.bin`); `menu_recycle_bin_audit_log` → `action_recycle_bin_audit_log` (`recycle.bin.audit.log`) |

*(Apps `base.menu_management` and Settings `base.menu_administration` are gated by `base.group_system` / `base.group_erp_manager`, so they are not visible to a plain POS user.)*

### C. The Dashboard Menu's Action & Related Redirects/Card Links

From `point_of_sale/views/pos_config_view.xml`:
```xml
<record id="action_pos_config_kanban" model="ir.actions.act_window">
    <field name="name">Point of Sale</field>
    <field name="path">point-of-sale</field>
    <field name="res_model">pos.config</field>
    <field name="view_mode">kanban,list,form</field>
    <field name="domain"></field>
    <field name="search_view_id" ref="view_pos_config_search" />
    ...
</record>

<menuitem id="menu_pos_dashboard"
          action="action_pos_config_kanban"
          parent="menu_point_root"
          name="Dashboard"
          sequence="1"/>
```

**Three critical Dashboard details your addon must handle**:
1. **Return-to-backend client action**: Closing a session or clicking "Backend" in POS (`pos_store.js:2357`) and invalid `/pos/ui` redirects (`point_of_sale/controllers/main.py:57`) navigate to `/odoo/action-point_of_sale.action_client_pos_menu`, defined in `point_of_sale/data/point_of_sale_data.xml`:
   ```xml
   <record id="action_client_pos_menu" model="ir.actions.client">
       <field name="name">Reload POS Menu</field>
       <field name="tag">reload</field>
       <field name="params" eval="{'menu_id': ref('menu_point_root')}"/>
   </record>
   ```
   Your URL/action allowlist **must allow** both `point_of_sale.action_pos_config_kanban` (URL `/odoo/point-of-sale`) and `point_of_sale.action_client_pos_menu` (URL `/odoo/action-point_of_sale.action_client_pos_menu`), plus `/pos/ui` and `/pos/web`.
2. **Dashboard Kanban JS boot call**: `point_of_sale/static/src/backend/pos_kanban_view/pos_kanban_view.js` calls `orm.call("pos.config", "get_pos_kanban_view_state")` on mount (which runs `pos.config.search_count` and `ir.module.module.sudo().search_count`).
3. **Escape hatches inside `point_of_sale.view_pos_config_kanban`** (`point_of_sale/views/point_of_sale_dashboard.xml`):
   ```xml
   <t t-name="menu">
       <div class="container dropdown-pos-config">
           <div class="row" style="min-width:200px">
               <div class="col-6 o_kanban_manage_view">
                   <div role="menuitem"><a name="%(action_pos_order_filtered)d" type="action">Orders</a></div>
                   <div role="menuitem"><a name="%(action_pos_session_filtered)d" type="action">Sessions</a></div>
                   <div role="menuitem" invisible="customer_display_type != 'remote'">
                       <a t-attf-href="/pos_customer_display/#{record.id.value}/#{record.access_token.value}" target="_blank">Customer Display</a>
                   </div>
               </div>
               <div class="col-6">
                   <div role="menuitem"><a name="%(action_report_pos_order_all_filtered)d" type="action">Orders</a></div>
               </div>
           </div>
           <div t-if="widget.editable" class="o_kanban_card_manage_settings row" groups="point_of_sale.group_pos_manager">
               <div role="menuitem" class="col-12"><a name="action_pos_config_modal_edit" type="object">Edit</a></div>
           </div>
       </div>
   </t>
   ```
   And on the card body:
   - `name="open_ui"` (`type="object"`) — opens/resumes the register (keep!).
   - `name="open_existing_session_cb"` (`type="object"`) — opens `pos.session` form when `current_session_state == 'closing_control'`.
   - `name="open_opened_rescue_session_form"` (`type="object"`) — opens `pos.session` list/form for rescue sessions.
   - `action_pos_config_kanban` also has `view_mode="kanban,list,form"` (a user could switch to list/form view unless restricted).

---

## 7. Register Open, Sale Payment & Register Close: Models Touched & `sudo()` Usage

### 7.1 Opening a Register

| Step / Entrypoint | Models Created or Written | `sudo()` Used? |
|---|---|---|
| **Dashboard button**: `pos.config.open_ui()` (via `/web/dataset/call_button`) → `_action_to_open_ui()` | If no active session: creates `pos.session` (`PosSession.create`). Calls `action_pos_session_open()` (writes `pos.session.cash_register_balance_start`). Returns `ir.actions.act_url` to `/pos/ui?config_id=...&from_backend=True`. | `PosSession.create` uses **`self.sudo()` ONLY if `has_group('point_of_sale.group_pos_user')`** (`pos_session.py:352`). `action_pos_session_open` runs **without** `sudo()` (writes `pos.session`). |
| **HTTP load**: `GET /pos/ui` or `/pos/web` (`PosController.pos_web`) | Searches `pos.config` & `pos.session` with `sudo()`. Calls `pos_config.open_ui()` if no active session. Calls `pos_session.login()` which creates (if missing) & increments `ir.sequence` (`code="pos.session.login_number<id>"`). | `PosController.pos_web` fetches `pos_session` with **`sudo()`**, so `pos_session.login()` runs **as `sudo()`** (creating/incrementing `ir.sequence`). |
| **POS boot RPC**: `pos.session.load_data(models_to_load)` | Read-only across ~45 models: core `_load_pos_data_models` (42 models including `pos.config`, `pos.order`, `pos.payment.method`, `product.product`, `product.template`, `account.tax`, `res.partner`, `res.users`, `ir.ui.view`, `ir.module.module`, etc.) + `pos_sale` (`sale.order`, `sale.order.line`) + `advanced_pos_reports` (`stock.location`). | **No `sudo()`** (each model's `_load_pos_data` runs as the logged-in user; `AccessError` is caught per-model in `load_data` and returned as an error entry). |
| **POS Navbar background polls** (custom addons) | `pos.config.till_sync_status` (`pos_sync`, every 30s) & `pos.config.read(['till_catalog_revision'])` (`central_to_till`, every 60s + bus). Read-only. | `till_sync_status` checks `has_group('group_pos_user')` + `self.check_access('read')`, then reads `pos.sync.stage`, `pos.sync.activity`, `central.sync.error`, `till.sync.log` with **`sudo()`**. `_compute_till_catalog_revision` uses **`sudo()`**. |
| **Opening cash confirmation**: `pos.session.set_opening_control(cashbox_value, notes)` | Writes `pos.session` (`state='opened'`, `start_at`, `opening_notes`, `cash_register_balance_start`, `name` via `ir.sequence.next_by_code('pos.session')`). Posts chatter message (`mail.message` via `self.message_post`).<br>**Custom (`pos_sync/bridge.py`)**: On tills, `_set_opening_control_data` creates a `pos.sync.stage` row (`kind='session_open'`). | Core `set_opening_control` / `_set_opening_control_data` / `message_post` / `ir.sequence.next_by_code`: **NO `sudo()`**.<br>`pos_sync`: creates `pos.sync.stage` **WITH `sudo()`**. |
| *(Optional)* **Cancel opening modal**: `pos.session.delete_opening_control_session()` | Unlinks the `opening_control` `pos.session` (and `statement_line_ids`). | Calls `self.sudo().unlink()` (**with `sudo()`**; triggers `zehntech_recycle_bin` under `sudo()`). |
| *(Optional)* **Cash In/Out**: `pos.session.try_cash_in_out(_type, amount, reason, extras)` | Creates `account.bank.statement.line` (which creates & posts an `account.move` + `account.move.line`!).<br>**Custom (`pos_sync/bridge.py`)**: On tills, locks `pos_session` row, runs `native(...)`, then calls `capture_cash` creating `pos.sync.stage` (`kind='cash'`). | Core `try_cash_in_out`: **NO `sudo()`** (Note: `_load_pos_data` sets `_has_cash_move_perm = self.env.user.has_group('account.group_account_invoice')`, which hides Cash In/Out UI for non-accountant POS users!).<br>`pos_sync`: reads/creates `pos.sync.stage` **WITH `sudo()`**. |

### 7.2 Paying a Sale

Triggered via RPC `pos.order.sync_from_ui(orders)`:

| Step | Models Created or Written | `sudo()` Used? |
|---|---|---|
| **Order & line persistence** (`_process_order`) | Creates or writes `pos.order`, `pos.order.line`, `pos.payment`, `pos.pack.operation.lot`, `product.attribute.custom.value` (and `contact_name`/`contact_phone` from `pos_cashier_restrictions`). If change is returned (`amount_return != 0`), `_process_payment_lines` calls `add_payment` creating a negative `pos.payment` (`is_change=True`). | **NO `sudo()`**. |
| **Mark paid** (`action_pos_order_paid`) | Writes `pos.order.state = 'paid'`. | **NO `sudo()`**. |
| **Stock picking (real-time mode)** (`_create_order_picking`, when `not session.update_stock_at_closing`) | Calls `stock.picking._create_picking_from_pos_order_lines`: creates `stock.picking`, `stock.move`, `stock.move.line`, updates `stock.quant`, and if automated stock valuation is enabled creates `stock.valuation.layer` + `account.move` / `account.move.line`. Writes `pos_session_id`, `pos_order_id`, `origin` on `stock.picking`.<br>**Custom (`central_to_till/models/stock_hooks.py`)**: On Central, `stock.quant` create/write creates/updates `central.stock.alert`. | Core `_create_order_picking` / `_create_picking_from_pos_order_lines`: **NO `sudo()`** (only the `shipping_date` branch uses `self.sudo().lines._launch_stock_rule_from_pos_order_lines()`). Note `stock.picking._action_done()` internally uses `sudo()` for some valuation/quant steps, while `stock.picking` & `stock.move` creation requires user ACLs.<br>`central_to_till`: writes `central.stock.alert` **WITH `sudo()`**. |
| **Cost computation** (`_compute_total_cost_in_real_time`) | Writes `pos.order.line.total_cost` / `is_total_cost_computed`. | **NO `sudo()`**. |
| **Invoicing** (only if `to_invoice=True`; hidden on tills by `pos_cashier_restrictions`) | `_generate_pos_order_invoice` → `_create_invoice` creates/posts `account.move` + `account.move.line` and posts chatter message. | `_create_invoice` creates/writes `account.move` **WITH `sudo()`**. |
| **Down-payments** (`pos_sale` override of `sync_from_ui`) | Only if order lines reference `sale_order_origin_id`: creates/writes `sale.order.line`. | **NO `sudo()`**. |
| **Access token & bus sync** (`sync_from_ui`) | Writes `pos.order.access_token`, calls `pos.config.notify_synchronisation` → creates `bus.bus` notification. | `bus.bus._sendone` uses `sudo()` internally; `access_token` write is **NO `sudo()`**. |
| **Custom (`pos_sync/bridge.py`)** (`Order.sync_from_ui`) | On tills, reads `o.sudo().picking_ids`, creates `pos.sync.stage` (`kind='sale'`). | **WITH `sudo()`** for `picking_ids` read and `pos.sync.stage` create. |
| **Audit (`om_user_audit`)** | If audit rules match non-`su` writes/creates, buffers `om.user.audit.log` rows (written via `sudo()`/`SUPERUSER_ID`). | **WITH `sudo()` / `SUPERUSER_ID`**. |

### 7.3 Closing a Register

The POS Closing Popup executes 4 sequential RPCs on `pos.session`:

1. **`pos.session.get_closing_control_data()`** — Read-only (checks `has_group('point_of_sale.group_pos_user')`, reads `self.sudo().statement_line_ids`, returns expected cash/card totals).
2. **`pos.session.post_closing_cash_details(counted_cash)`** — Writes `pos.session.cash_register_balance_end_real` (**NO `sudo()`**).
3. **`pos.session.update_closing_control_state_session(notes)`** — Writes `pos.session` (`state='closing_control'`, `stop_at`, `closing_notes`) and posts chatter `mail.message` via `self.message_post` (**NO `sudo()`**).
4. **`pos.session.close_session_from_ui(bank_payment_method_diff_pairs)`** → `action_pos_session_closing_control` → `action_pos_session_validate` → `action_pos_session_close` → **`_validate_session`**:

| Step inside `_validate_session` / `close_session_from_ui` | Models Created or Written | `sudo()` Used? |
|---|---|---|
| **Custom (`pos_sync/bridge.py`) pre-hook** | On tills, calls `capture_close(self.sudo(), ...)` (reads orders/payments/statement lines/stage rows via `sudo()`). | **WITH `sudo()`**. |
| **Session state update** (`action_pos_session_closing_control`) | Writes `pos.session` (`state='closing_control'`, `stop_at`). | **NO `sudo()`**. |
| **End-of-session stock picking** (if `self.update_stock_at_closing`) | `_create_picking_at_end_of_session` creates `stock.picking`, `stock.move`, `stock.move.line`, updates `stock.quant`, computes `pos.order.line` total cost. | **NO `sudo()`**. |
| **Accounting entries** (`_create_account_move`) | Creates `account.move` (session journal entry), writes `pos.session.move_id`, creates `account.move.line`s, creates & posts `account.payment`s (for bank/card payment methods via `_create_combine_account_payment` / `_create_split_account_payments`), creates `account.bank.statement.line`s (+ their `account.move`s) for cash sales. | First tried **without `sudo()`** inside a savepoint; on `AccessError`, **retried WITH `self.sudo()` ONLY IF `has_group('point_of_sale.group_pos_user')`** (`pos_session.py:447-455`)! |
| **Imbalance fallback** (`_close_session_action`, if move unbalanced) | Rolls back and creates `pos.close.session.wizard` (returns `redirect: True` to backend). | **NO `sudo()`**. |
| **Cash difference** (`_post_statement_difference`) | If cash count differs from expected: creates `account.bank.statement.line` (+ its `account.move`) and posts chatter message on the move. | **WITH `self.sudo()`** (`pos_session.py:471, 480`). |
| **Posting & order finalization** | Posts `self.move_id` (or unlinks if empty). Updates paid `pos.order` records to `state='done'`. Reconciles `account.move.line`s (`account.partial.reconcile` / `account.full.reconcile`). Triggers stock scheduler (`picking_ids.move_ids.sudo()._trigger_scheduler()`). | `move_id._post()` / `unlink()`, `_reconcile_account_move_lines()`, `_trigger_scheduler()`: **WITH `sudo()`**.<br>`pos.order.write({'state': 'done'})`: **NO `sudo()`**.<br>`pos.session.write({'state': 'closed'})`: **NO `sudo()`**. |
| **Custom (`pos_sync/bridge.py`) post-hook** | On tills, reads `self.sudo().move_id.date` and creates `pos.sync.stage` (`kind='session_close'`). | **WITH `sudo()`**. |
| **Close chatter message** (`post_close_register_message`) | Creates `mail.message` (`'Closed Register'`) on `pos.session`. | **NO `sudo()`**. |

**Takeaway for RPC blocking**: Even if you block direct RPC calls to `account.*`, `stock.*`, `mail.*`, `ir.sequence`, etc., **do NOT break ORM-internal calls triggered by allowed POS endpoints** (like `pos.session.set_opening_control`, `pos.order.sync_from_ui`, `pos.session.close_session_from_ui`). Enforcing RPC restrictions at the HTTP/RPC entrypoint (`DataSet.call_kw`, `DataSet.call_button`, `DataSet.resequence`, `Action.load/run/load_breadcrumbs`, `WebJsonController`, `Export`/`CSVExport`/`ExcelExport`/`Pivot`, `ReportController`, `PosController.print_sale_details`, and `base.controllers.rpc.dispatch_rpc` / `execute_cr`)—rather than stripping ORM `check_access` on models needed during sale/session execution—avoids breaking internal stock/chatter/sequence writes that run without `sudo()`.

---

## 8. Project Conventions

### First-Party Pulse Addons (`pos_sync`, `pos_cashier_restrictions`, `central_to_till`)
- **Module naming**: Lowercase `snake_case`, POS-prefixed (`pos_sync`, `pos_cashier_restrictions`, `central_to_till`).
- **License**: **`LGPL-3`** across all first-party addons.
- **Versioning**: `18.0.X.Y.Z` (e.g., `18.0.2.0.0`, `18.0.22.0.0`, `18.0.1.10.0`).
- **Manifest style**: Minimal, single-quoted Python dict; `installable: True`; omits boilerplate keys unless needed (compare [pos_cashier_restrictions/\_\_manifest\_\_.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_cashier_restrictions/__manifest__.py) and [central_to_till/\_\_manifest\_\_.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/__manifest__.py)):
  ```python
  {
      'name': 'POS Cashier UI',
      'summary': '...',
      'version': '18.0.2.0.0',
      'license': 'LGPL-3',
      'depends': ['point_of_sale'],
      'data': [
          'views/pos_order_views.xml',
      ],
      'assets': {
          'point_of_sale._assets_pos': [...],
      },
      'installable': True,
  }
  ```
- **Code layout**:
  - Smaller addons (`pos_sync`, `pos_cashier_restrictions`) put Python modules at the addon root (imported from `__init__.py`); larger addons (`central_to_till`) use `models/`, `controllers/`, `security/`, `views/`, `tests/`.
  - Never persist node role (`till`/`central`) in the database (read `os.getenv('POS_SYNC_ROLE')` dynamically if role-aware, because Central backups are cloned to Tills).
- **Existing Tests**:
  - [pos_sync/tests/test_posting.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/pos_sync/tests/test_posting.py): `@tagged('post_install', '-at_install')`, inherits `odoo.addons.point_of_sale.tests.common.TestPoSCommon` (52 tests).
  - [central_to_till/tests/test_catalog_only.py](file:///home/zaid/Desktop/pulse-odoo18/custom_addons/central_to_till/tests/test_catalog_only.py): `@tagged('post_install', '-at_install')`, inherits `odoo.tests.TransactionCase` (18 tests; includes a menu visibility test using `self.env['ir.ui.menu']._visible_menu_ids()`).
  - Both use `unittest.mock.patch.dict(os.environ, ...)` to test Central vs Till behavior.
  - Note: for testing HTTP/URL/RPC blocking (web routes, `/web/dataset/call_kw`, `/web/action/load`, `/odoo/...`, `/jsonrpc`), Odoo's `HttpCase` (`@tagged('post_install', '-at_install')`) will be needed alongside `TransactionCase` / `TestPoSCommon`.

---

## What Could Not Be Verified

1. **Live database state** (`pulse-center-db` and `pulse-till-db` are stopped and were not started):
   - Exact current `ir_module_module` list (specifically whether `pos_cashier_restrictions`, `central_to_till`, and `novator_stock_audit` are all currently `installed` in both `pulse-center-db` and `pulse-till-db`, and whether `pos_discount` or any other core module was installed after the 2026-12-21 backup).
   - Existing `res.users` accounts, their assigned groups, and whether any user has a custom `action_id` (Home Action) set.
   - Database-level `ir.config_parameter` values (such as `recycle_bin.exclude_models` for `zehntech_recycle_bin`, `om_user_audit.idle_minutes`, or `point_of_sale.*`).
   - Live `pos.config` flags (`cash_control`, `update_stock_at_closing`, `module_pos_discount`, `customer_display_type`, `set_maximum_difference`, `order_edit_tracking`).
   - Live `om.user.audit.rule` records and any manual Studio/UI edits to `ir.ui.menu`, `ir.rule`, `ir.model.access`, or `res.groups` (including whether `product.group_product_variant` or `product.group_product_pricelist` is enabled on `base.group_user`).
2. **Test execution**: The exact Docker test command above was derived from [compose.yaml](file:///home/zaid/Desktop/pulse-odoo18/compose.yaml), [pulse](file:///home/zaid/Desktop/pulse-odoo18/pulse), and [odoo-center.conf](file:///home/zaid/Desktop/pulse-odoo18/config/odoo-center.conf), but was not executed because containers are stopped and no state changes were permitted.
