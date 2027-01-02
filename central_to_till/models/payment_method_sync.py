"""Central -> Till synchronization for POS Payment Methods and POS Config assignments."""
import logging
import os
import uuid

from odoo import Command, api, fields, models
from odoo.addons.pos_sync.payment_identity import initialize_payment_methods
from odoo.exceptions import UserError

from .catalog_hooks import _guard_till_edit
from .sync_change import MODEL_ORDER, _checked_uuid, _ensure_uuid, sync_role

_logger = logging.getLogger(__name__)

# Register dependency order right after taxes/tags and before products.
MODEL_ORDER['pos.payment.method'] = 7
MODEL_ORDER['pos.config.payment_methods'] = 8

PAYMENT_MODELS = ('pos.payment.method', 'pos.config.payment_methods')

GUARDED_PAYMENT_METHOD_FIELDS = {
    'name',
    'sequence',
    'active',
    'journal_id',
    'outstanding_account_id',
    'receivable_account_id',
    'split_transactions',
    'payment_method_type',
    'use_payment_terminal',
    'qr_code_method',
    'image',
    'config_ids',
    'company_id',
}

GUARDED_CONFIG_PAYMENT_FIELDS = {
    'payment_method_ids',
}


def _config_pm_uuid(config):
    """Stable UUID identifying a pos.config's payment-method assignment."""
    return str(uuid.uuid5(
        uuid.NAMESPACE_URL,
        f'central_to_till/pos.config.payment_methods/{config.id}',
    ))


class PosPaymentMethodSync(models.Model):
    _inherit = 'pos.payment.method'

    def _log_payment_methods(self, operation='upsert'):
        Change = self.env['central.sync.change']
        for pm in self:
            Change._log_change(
                'pos.payment.method',
                _ensure_uuid(pm),
                res_id=pm.id,
                operation=operation,
                company_id=pm.company_id.id,
            )

    def _log_affected_configs(self, configs):
        Change = self.env['central.sync.change']
        for cfg in configs:
            Change._log_change(
                'pos.config.payment_methods',
                _config_pm_uuid(cfg),
                res_id=cfg.id,
                operation='upsert',
                company_id=cfg.company_id.id,
            )

    @api.model_create_multi
    def create(self, vals_list):
        if sync_role() == 'till' and not (
            self.env.context.get('central_to_till_applying')
            or self.env.context.get('install_mode')
            or self.env.context.get('module')
        ):
            raise UserError(
                'POS Payment Methods are managed on Central and cannot be created locally on the Till.'
            )
        for vals in vals_list:
            vals.setdefault('sync_uuid', str(uuid.uuid4()))
        records = super().create(vals_list)
        records._log_payment_methods('upsert')
        configs = records.mapped('config_ids')
        if configs:
            records._log_affected_configs(configs)
        return records

    def write(self, vals):
        _guard_till_edit(self.env, vals, GUARDED_PAYMENT_METHOD_FIELDS, 'POS Payment Method')
        before_configs = self.mapped('config_ids') if 'config_ids' in vals else self.env['pos.config']
        result = super().write(vals)
        changed = set(vals.keys()) - {'sync_uuid'}
        if changed - {'config_ids'}:
            self._log_payment_methods('upsert')
        if 'config_ids' in vals:
            after_configs = self.mapped('config_ids')
            self._log_affected_configs(before_configs | after_configs)
        return result

    def unlink(self):
        if sync_role() == 'till' and not (
            self.env.context.get('central_to_till_applying')
            or self.env.context.get('install_mode')
            or self.env.context.get('module')
        ):
            raise UserError(
                'POS Payment Methods are managed on Central and cannot be deleted locally on the Till.'
            )
        affected_configs = self.mapped('config_ids')
        meta = [(pm.id, _ensure_uuid(pm), pm.company_id.id) for pm in self]
        result = super().unlink()
        Change = self.env['central.sync.change']
        for rid, uid, cid in meta:
            Change._log_change(
                'pos.payment.method',
                uid,
                res_id=rid,
                operation='delete',
                company_id=cid,
            )
        if affected_configs:
            self._log_affected_configs(affected_configs)
        return result


class PosConfigPaymentMethodSync(models.Model):
    _inherit = 'pos.config'

    def _log_payment_method_assignment(self):
        Change = self.env['central.sync.change']
        for cfg in self:
            Change._log_change(
                'pos.config.payment_methods',
                _config_pm_uuid(cfg),
                res_id=cfg.id,
                operation='upsert',
                company_id=cfg.company_id.id,
            )

    @api.model_create_multi
    def create(self, vals_list):
        configs = super().create(vals_list)
        if any('payment_method_ids' in vals for vals in vals_list):
            configs._log_payment_method_assignment()
        return configs

    def write(self, vals):
        _guard_till_edit(self.env, vals, GUARDED_CONFIG_PAYMENT_FIELDS, 'POS Payment Methods')
        result = super().write(vals)
        if 'payment_method_ids' in vals:
            self._log_payment_method_assignment()
        return result


class TillSyncLogPaymentMethod(models.Model):
    _inherit = 'till.sync.log'

    @api.model
    def _build_summary(self, item):
        model = item.get('model') or ''
        op = item.get('operation') or 'upsert'
        data = item.get('data') or {}
        if model == 'pos.payment.method':
            return f"{op}: {data.get('name', '?')} ({data.get('type') or '-'})"
        if model == 'pos.config.payment_methods':
            names = [m.get('name', '?') for m in (data.get('payment_methods') or [])]
            return f"{op}: POS payment methods [{', '.join(names)}]"
        return super()._build_summary(item)


class PaymentMethodSyncError(models.Model):
    _inherit = 'central.sync.error'

    @api.model
    def _till_register_open(self):
        config = os.environ.get('POS_SYNC_CONFIG')
        return bool(sync_role() == 'till' and config and self.env['pos.session'].sudo().search_count(
            [('config_id', '=', int(config)), ('state', '!=', 'closed')], limit=1))

    @api.model
    def _due_retry_domain(self):
        domain = super()._due_retry_domain()
        if self._till_register_open():
            domain = [('model_name', 'not in', PAYMENT_MODELS)] + domain
        return domain

    @api.model
    def _record_failure(self, item, error_msg):
        error = super()._record_failure(item, error_msg)
        # Odoo refuses payment method changes while the register is open. Wait
        # for it to close instead of using up the retries.
        if item.get('model') in PAYMENT_MODELS and self._till_register_open():
            error.write({'state': 'pending', 'retry_count': 0, 'next_retry_at': False})
        return error


class PaymentMethodSyncSession(models.Model):
    _inherit = 'pos.session'

    def _validate_session(self, *args, **kwargs):
        result = super()._validate_session(*args, **kwargs)
        if (sync_role() == 'till' and self.state == 'closed'
                and str(self.config_id.id) == os.environ.get('POS_SYNC_CONFIG')):
            self._apply_waiting_payment_changes()
        return result

    def _apply_waiting_payment_changes(self):
        """Apply now, as the register may reopen before the next catalog pull."""
        Error = self.env['central.sync.error'].sudo()
        waiting = Error.search([
            ('model_name', 'in', PAYMENT_MODELS), ('state', 'in', ('pending', 'failed')),
        ], order='id asc')
        if (not waiting or Error._till_register_open()
                or not self.env['central.sync.change']._try_pull_lock(self.config_id.id)):
            return
        if any([error._attempt_apply() for error in waiting]):
            self.env['pos.config']._notify_till_catalog()


class PaymentMethodSyncChange(models.Model):
    _inherit = 'central.sync.change'

    model_name = fields.Selection(
        selection_add=[
            ('pos.payment.method', 'POS Payment Method'),
            ('pos.config.payment_methods', 'POS Config Payment Methods'),
        ],
        ondelete={
            'pos.payment.method': 'cascade',
            'pos.config.payment_methods': 'cascade',
        },
    )

    # ------------------------------------------------------------------
    # CENTRAL: Filtering & Serialization
    # ------------------------------------------------------------------

    @api.model
    def _should_include_change_row(self, row, config, company):
        if row.model_name == 'pos.config.payment_methods':
            return row.res_id == config.id
        return super()._should_include_change_row(row, config, company)

    @api.model
    def _serialize_payment_method(self, pm):
        pm = pm.with_company(pm.company_id).with_context(active_test=False, lang='en_US')
        journal = pm.journal_id
        journal_spec = False
        if journal:
            j = journal.with_context(lang='en_US')
            journal_spec = {
                'code': j.code,
                'name': j.name,
                'type': j.type,
                'default_account_code': j.default_account_id.code or False,
                'currency_code': j.currency_id.name or False,
            }
        image_val = False
        if pm.image:
            image_val = pm.image.decode('ascii') if isinstance(pm.image, bytes) else pm.image
        return {
            'sync_uuid': _ensure_uuid(pm),
            'name': pm.name,
            'sequence': pm.sequence,
            'active': bool(pm.active),
            'type': pm.type or False,
            'split_transactions': bool(pm.split_transactions),
            'payment_method_type': pm.payment_method_type or 'none',
            'use_payment_terminal': pm.use_payment_terminal or False,
            'qr_code_method': pm.qr_code_method or False,
            'image': image_val,
            'journal': journal_spec,
            'outstanding_account_code': pm.outstanding_account_id.code or False,
            'receivable_account_code': pm.receivable_account_id.code or False,
        }

    @api.model
    def _serialize_config_payment_methods(self, config):
        config = config.with_company(config.company_id).with_context(active_test=False, lang='en_US')
        methods = config.payment_method_ids.filtered(lambda m: m.active)
        specs = [self._serialize_payment_method(pm) for pm in methods]
        return {
            'sync_uuid': _config_pm_uuid(config),
            'name': config.name,
            'payment_method_uuids': [s['sync_uuid'] for s in specs],
            'payment_methods': specs,
        }

    @api.model
    def _serialize_change_row(self, row, config, company):
        if row.model_name == 'pos.payment.method':
            PM = self.env['pos.payment.method'].sudo().with_context(active_test=False)
            rec = PM.search([
                ('sync_uuid', '=', row.record_uuid),
                ('company_id', '=', company.id),
            ], limit=1)
            if not rec and row.res_id:
                cand = PM.browse(row.res_id).exists()
                if cand and cand.company_id.id == company.id:
                    rec = cand
            if not rec:
                return None
            return self._serialize_payment_method(rec)

        if row.model_name == 'pos.config.payment_methods':
            if row.res_id != config.id:
                return None
            return self._serialize_config_payment_methods(config)

        return super()._serialize_change_row(row, config, company)

    # ------------------------------------------------------------------
    # TILL: Apply changes from Central
    # ------------------------------------------------------------------

    @api.model
    def _apply_change(self, item):
        model_name = item['model']
        if model_name == 'pos.payment.method':
            rec_uuid = _checked_uuid(item['sync_uuid'])
            data = item.get('data') or {}
            if data.get('sync_uuid', rec_uuid) != rec_uuid:
                raise UserError('Catalog change and record UUIDs differ')
            self._apply_payment_method(item['operation'], rec_uuid, data, self._catalog_company())
            return
        if model_name == 'pos.config.payment_methods':
            rec_uuid = _checked_uuid(item['sync_uuid'])
            data = item.get('data') or {}
            if data.get('sync_uuid', rec_uuid) != rec_uuid:
                raise UserError('Catalog change and record UUIDs differ')
            self._apply_config_payment_methods(item['operation'], rec_uuid, data)
            return
        return super()._apply_change(item)

    @api.model
    def _find_account_by_code(self, company, code, label):
        if not code:
            return False
        accounts = self.env['account.account'].sudo().with_company(company).search([
            ('company_ids', 'in', [company.id]),
            ('code', '=', code),
        ])
        if len(accounts) != 1:
            raise UserError(f'Missing or ambiguous {label} account {code}')
        return accounts.id

    @api.model
    def _find_or_create_payment_journal(self, jspec, company):
        if not jspec:
            return False
        Journal = self.env['account.journal'].sudo().with_company(company).with_context(
            active_test=False, lang='en_US'
        )
        journal = Journal.search([
            ('company_id', '=', company.id),
            ('code', '=', jspec['code']),
            ('type', '=', jspec['type']),
        ], limit=1)
        if journal:
            if not journal.active:
                journal.write({'active': True})
            return journal

        vals = {
            'name': jspec['name'],
            'code': jspec['code'],
            'type': jspec['type'],
            'company_id': company.id,
        }
        if jspec.get('default_account_code'):
            # Reuse the matching liquidity account if it already exists on Till;
            # otherwise let Odoo's journal create() auto-generate its liquidity
            # account just as Central did when the new cash/bank journal was created.
            accounts = self.env['account.account'].sudo().with_company(company).search([
                ('company_ids', 'in', [company.id]),
                ('code', '=', jspec['default_account_code']),
            ])
            if len(accounts) == 1:
                vals['default_account_id'] = accounts.id
        if jspec.get('currency_code'):
            cur = self.env['res.currency'].sudo().with_context(active_test=False).search([
                ('name', '=', jspec['currency_code'])
            ], limit=1)
            if cur and cur != company.currency_id:
                vals['currency_id'] = cur.id
        return Journal.create(vals)

    @api.model
    def _till_local_pos_config(self):
        cfg_id = os.environ.get('POS_SYNC_CONFIG')
        if cfg_id:
            cfg = self.env['pos.config'].sudo().browse(int(cfg_id)).exists()
            if not cfg:
                raise UserError('Invalid till POS configuration')
            return cfg
        cfg = self.env['pos.config'].sudo().search(
            [('company_id', '=', self._catalog_company().id)], limit=1
        )
        if not cfg:
            raise UserError('No POS configuration found on Till')
        return cfg

    @api.model
    def _apply_payment_method(self, op, key, spec, company):
        PM = self.env['pos.payment.method'].sudo().with_company(company).with_context(
            active_test=False, lang='en_US'
        )
        pm = PM.search([('sync_uuid', '=', _checked_uuid(key))], limit=1)
        if pm and pm.company_id != company:
            raise UserError('POS payment method UUID belongs to a different company')

        if op == 'delete':
            if not pm:
                return pm
            # Detach from configs that still have at least one other payment method.
            for cfg in pm.config_ids:
                remaining = cfg.payment_method_ids - pm
                if remaining:
                    cfg.write({'payment_method_ids': [Command.unlink(pm.id)]})
            try:
                with self.env.cr.savepoint():
                    pm.unlink()
                    return PM
            except Exception:
                _logger.info(
                    'Could not unlink pos.payment.method %s (referenced by payments); archiving instead',
                    key,
                )
                if pm.active:
                    pm.write({'active': False})
                return pm

        journal = self._find_or_create_payment_journal(spec.get('journal'), company)
        outstanding_id = self._find_account_by_code(
            company, spec.get('outstanding_account_code'), 'outstanding'
        )
        receivable_id = self._find_account_by_code(
            company, spec.get('receivable_account_code'), 'receivable'
        )

        # If not matched by UUID yet and this is a cash journal already tied to
        # an unlinked local method of the same name, bind it cleanly instead of
        # colliding with Odoo's 1-to-1 cash journal constraint.
        if not pm and journal and journal.type == 'cash':
            existing_cash = PM.search([
                ('company_id', '=', company.id),
                ('journal_id', '=', journal.id),
            ], limit=1)
            if existing_cash and not existing_cash.sync_uuid:
                existing_cash.write({'sync_uuid': key})
                pm = existing_cash

        allowed_pmt = {k for k, _ in PM._get_payment_method_type()}
        pmt = spec.get('payment_method_type') or 'none'
        if pmt not in allowed_pmt:
            pmt = 'none'

        allowed_terminals = {k for k, _ in PM._get_payment_terminal_selection()}
        terminal = spec.get('use_payment_terminal') or False
        if terminal and terminal not in allowed_terminals:
            terminal = False

        allowed_qr = {k for k, _ in self.env['res.partner.bank'].get_available_qr_methods_in_sequence()}
        qr_method = spec.get('qr_code_method') or False
        if qr_method and qr_method not in allowed_qr:
            qr_method = False

        vals = {
            'name': spec['name'],
            'sequence': int(spec.get('sequence') or 0),
            'active': bool(spec.get('active', True)),
            'split_transactions': bool(spec.get('split_transactions', False)),
            'journal_id': journal.id if journal else False,
            'outstanding_account_id': outstanding_id,
            'receivable_account_id': receivable_id,
            'payment_method_type': pmt,
            'use_payment_terminal': terminal if pmt == 'terminal' else False,
            'qr_code_method': qr_method if pmt == 'qr_code' else False,
            'image': spec.get('image') or False,
        }

        if pm:
            # Write only actually changed fields to avoid unnecessary open-session locks.
            changes = {}
            for field_name, new_val in vals.items():
                cur = pm[field_name]
                if field_name in ('journal_id', 'outstanding_account_id', 'receivable_account_id'):
                    cur_val = cur.id if cur else False
                elif field_name == 'image':
                    cur_val = cur.decode('ascii') if isinstance(cur, bytes) else (cur or False)
                else:
                    cur_val = cur
                if cur_val != new_val:
                    changes[field_name] = new_val
            if changes:
                pm.write(changes)
            return pm

        return PM.create(dict(vals, sync_uuid=key, company_id=company.id))

    @api.model
    def _apply_config_payment_methods(self, op, key, data):
        if op == 'delete':
            return
        local_config = self._till_local_pos_config()
        company = local_config.company_id
        PM = self.env['pos.payment.method'].sudo().with_company(company).with_context(
            active_test=False, lang='en_US'
        )

        target_ids = []
        specs_by_uuid = {
            s['sync_uuid']: s for s in (data.get('payment_methods') or []) if s.get('sync_uuid')
        }
        for pm_uuid in (data.get('payment_method_uuids') or []):
            pm_uuid = _checked_uuid(pm_uuid)
            pm = PM.search([('sync_uuid', '=', pm_uuid), ('company_id', '=', company.id)], limit=1)
            if not pm:
                spec = specs_by_uuid.get(pm_uuid)
                if not spec:
                    raise UserError(f'Missing POS payment method {pm_uuid} on Till')
                pm = self._apply_payment_method('upsert', pm_uuid, spec, company)
            if pm and pm.active:
                target_ids.append(pm.id)

        if not target_ids:
            raise UserError('Cannot remove all payment methods from POS configuration')

        # Skip write when unchanged so open Till sessions are not disrupted by no-ops.
        if set(local_config.payment_method_ids.ids) != set(target_ids):
            local_config.write({'payment_method_ids': [Command.set(target_ids)]})
