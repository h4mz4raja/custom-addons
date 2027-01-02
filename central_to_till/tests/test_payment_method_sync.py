import json
import os
from unittest.mock import mock_open, patch

from odoo import Command
from odoo.addons.central_to_till.models.payment_method_sync import initialize_payment_methods
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPaymentMethodSync(TransactionCase):
    def setUp(self):
        super().setUp()
        role = patch.dict(os.environ, POS_SYNC_ROLE='central')
        role.start()
        self.addCleanup(role.stop)

        self.company = self.env.company
        self.bank_journal = self.env['account.journal'].search([
            ('company_id', '=', self.company.id), ('type', '=', 'bank'),
        ], limit=1)
        if not self.bank_journal:
            self.bank_journal = self.env['account.journal'].create({
                'name': 'Test Bank', 'code': 'TBNK', 'type': 'bank', 'company_id': self.company.id,
            })

        # Create an isolated test POS config so existing open sessions in the DB never interfere.
        self.initial_bank_pm = self.env['pos.payment.method'].create({
            'name': 'Base Bank Test',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        self.config = self.env['pos.config'].create({
            'name': 'PM Sync Test POS',
            'payment_method_ids': [Command.set([self.initial_bank_pm.id])],
        })

        # Ensure pre-existing methods have sync_uuid populated.
        initialize_payment_methods(self.env.cr)
        self.config.invalidate_recordset()
        self.env['pos.payment.method'].invalidate_model()

        self.device = dict(config=self.config.id, company=self.company.id)
        self.changes = self.env['central.sync.change']
        self.icp = self.env['ir.config_parameter'].sudo()
        self.baseline = self.changes.search([], order='id desc', limit=1).id or 0
        self.icp.set_param('central_to_till.last_version', str(self.baseline))

    def _poll(self, responses):
        with patch.dict(os.environ, POS_SYNC_ROLE='till', POS_SYNC_CONFIG=str(self.config.id),
                        POS_SYNC_URL='https://central.invalid'), \
                patch('odoo.addons.central_to_till.models.sync_change.open',
                      mock_open(read_data='test'), create=True), \
                patch.object(type(self.changes), '_pull_salespeople', lambda self: 0, create=True), \
                patch('requests.get') as get:
            get.return_value.status_code = 200
            get.return_value.json.side_effect = responses
            return self.changes._pull_once()

    def test_add_and_remove_bank_payment_method_on_pos(self):
        """Adding a new Bank payment method on Central and later removing it syncs to Till."""
        initial_uuids = set(self.config.payment_method_ids.mapped('sync_uuid'))
        baseline = self.baseline

        # 1) Simulate Central creating JazzCash + attaching to POS config, capture payload, rollback.
        with self.env.cr.savepoint() as sp:
            pm = self.env['pos.payment.method'].create({
                'name': 'JazzCash',
                'journal_id': self.bank_journal.id,
                'company_id': self.company.id,
                'sequence': 15,
            })
            pm_uuid = pm.sync_uuid
            self.config.write({'payment_method_ids': [Command.link(pm.id)]})
            add_page = self.changes._build_changes_response(self.device, baseline)
            sp.rollback()

        # Verify rollback left Till clean before pull.
        self.assertFalse(self.env['pos.payment.method'].search([('sync_uuid', '=', pm_uuid)]))
        self.assertEqual(set(self.config.payment_method_ids.mapped('sync_uuid')), initial_uuids)

        # Pull add_page on Till.
        applied = self._poll([add_page])
        self.assertEqual(applied, len(add_page['changes']))

        synced_pm = self.env['pos.payment.method'].search([('sync_uuid', '=', pm_uuid)])
        self.assertEqual(len(synced_pm), 1)
        self.assertEqual(synced_pm.name, 'JazzCash')
        self.assertEqual(synced_pm.sequence, 15)
        self.assertEqual(synced_pm.journal_id, self.bank_journal)
        self.assertIn(synced_pm, self.config.payment_method_ids)

        # 2) Simulate Central removing JazzCash from POS config (via pos.config.write).
        since2 = add_page['latest_version']
        self.icp.set_param('central_to_till.last_version', str(since2))
        with self.env.cr.savepoint() as sp:
            self.config.write({'payment_method_ids': [Command.unlink(synced_pm.id)]})
            remove_page = self.changes._build_changes_response(self.device, since2)
            sp.rollback()

        self.assertIn(synced_pm, self.config.payment_method_ids)
        applied2 = self._poll([remove_page])
        self.assertEqual(applied2, len(remove_page['changes']))
        self.assertNotIn(synced_pm, self.config.payment_method_ids)
        self.assertEqual(set(self.config.payment_method_ids.mapped('sync_uuid')), initial_uuids)

    def test_add_and_remove_via_payment_method_config_ids(self):
        """Editing config_ids directly from the pos.payment.method form also syncs POS config."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Easypaisa',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        since = self.changes.search([], order='id desc', limit=1).id
        self.icp.set_param('central_to_till.last_version', str(since))

        with self.env.cr.savepoint() as sp:
            pm.write({'config_ids': [Command.link(self.config.id)]})
            link_page = self.changes._build_changes_response(self.device, since)
            sp.rollback()

        self.assertNotIn(pm, self.config.payment_method_ids)
        self.assertEqual(self._poll([link_page]), 1)
        self.assertIn(pm, self.config.payment_method_ids)

        since2 = link_page['latest_version']
        self.icp.set_param('central_to_till.last_version', str(since2))
        with self.env.cr.savepoint() as sp:
            pm.write({'config_ids': [Command.unlink(self.config.id)]})
            unlink_page = self.changes._build_changes_response(self.device, since2)
            sp.rollback()

        self.assertIn(pm, self.config.payment_method_ids)
        self.assertEqual(self._poll([unlink_page]), 1)
        self.assertNotIn(pm, self.config.payment_method_ids)

    def test_new_cash_journal_and_cash_payment_method_autocreates_journal_on_till(self):
        """Creating a brand-new Cash journal + Cash payment method on Central auto-creates the journal on Till."""
        baseline = self.baseline
        with self.env.cr.savepoint() as sp:
            cash_j = self.env['account.journal'].create({
                'name': 'Drawer Cash 2',
                'code': 'CSH99',
                'type': 'cash',
                'company_id': self.company.id,
            })
            cash_pm = self.env['pos.payment.method'].create({
                'name': 'Cash Drawer 2',
                'journal_id': cash_j.id,
                'company_id': self.company.id,
            })
            cash_uuid = cash_pm.sync_uuid
            self.config.write({'payment_method_ids': [Command.link(cash_pm.id)]})
            page = self.changes._build_changes_response(self.device, baseline)
            sp.rollback()

        self.assertFalse(self.env['account.journal'].search([('code', '=', 'CSH99')]))
        self.assertFalse(self.env['pos.payment.method'].search([('sync_uuid', '=', cash_uuid)]))

        applied = self._poll([page])
        self.assertEqual(applied, len(page['changes']))

        created_j = self.env['account.journal'].search([
            ('company_id', '=', self.company.id), ('code', '=', 'CSH99'), ('type', '=', 'cash'),
        ])
        self.assertEqual(len(created_j), 1)
        created_pm = self.env['pos.payment.method'].search([('sync_uuid', '=', cash_uuid)])
        self.assertEqual(created_pm.journal_id, created_j)
        self.assertTrue(created_pm.is_cash_count)
        self.assertIn(created_pm, self.config.payment_method_ids)

    def test_rename_archive_and_delete_payment_method(self):
        """Renaming, archiving, and deleting a payment method on Central syncs cleanly to Till."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Card Temp',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        pm_uuid = pm.sync_uuid
        self.config.write({'payment_method_ids': [Command.link(pm.id)]})
        since = self.changes.search([], order='id desc', limit=1).id
        self.icp.set_param('central_to_till.last_version', str(since))

        # Rename
        with self.env.cr.savepoint() as sp:
            pm.write({'name': 'Card Visa', 'sequence': 22})
            rename_page = self.changes._build_changes_response(self.device, since)
            sp.rollback()

        self.assertEqual(self._poll([rename_page]), 1)
        self.assertEqual(pm.name, 'Card Visa')
        self.assertEqual(pm.sequence, 22)

        # Delete on Central (after removing from config, or directly)
        since2 = rename_page['latest_version']
        self.icp.set_param('central_to_till.last_version', str(since2))
        with self.env.cr.savepoint() as sp:
            pm.unlink()
            del_page = self.changes._build_changes_response(self.device, since2)
            sp.rollback()

        self.assertTrue(pm.exists())
        self.assertGreaterEqual(self._poll([del_page]), 1)
        self.assertFalse(
            self.env['pos.payment.method'].with_context(active_test=False).search([
                ('sync_uuid', '=', pm_uuid)
            ])
        )
        self.assertNotIn(pm.id, self.config.payment_method_ids.ids)

    def test_multi_till_config_scoping(self):
        """Payment method assignment changes on POS Config B must not be sent to Till A."""
        other_bank_pm = self.env['pos.payment.method'].create({
            'name': 'Other Store Bank',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        other_cfg = self.env['pos.config'].create({
            'name': 'Other Store POS',
            'payment_method_ids': [Command.set([other_bank_pm.id])],
        })
        since = self.changes.search([], order='id desc', limit=1).id
        other_cfg.write({'payment_method_ids': [Command.link(self.config.payment_method_ids.filtered(lambda m: m.type == 'bank')[:1].id)]})
        page = self.changes._build_changes_response(self.device, since)
        models_sent = [c['model'] for c in page['changes']]
        self.assertNotIn('pos.config.payment_methods', models_sent)

    def test_open_session_defers_to_retry_queue_and_succeeds_after_close(self):
        """While Till has an open POS session, config PM change queues for retry and applies after session closes."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Bank Deferred',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        since = self.changes.search([], order='id desc', limit=1).id
        self.icp.set_param('central_to_till.last_version', str(since))

        with self.env.cr.savepoint() as sp:
            self.config.write({'payment_method_ids': [Command.link(pm.id)]})
            page = self.changes._build_changes_response(self.device, since)
            sp.rollback()

        # Open a POS session on Till.
        session = self.env['pos.session'].create({'config_id': self.config.id, 'user_id': self.env.uid})
        self.assertTrue(self.config.session_ids.filtered(lambda s: s.state != 'closed'))

        # Pull while open -> fails cleanly into retry queue.
        with self.assertLogs('odoo.addons.central_to_till.models.sync_change', level='ERROR'):
            applied = self._poll([page])
        self.assertEqual(applied, 0)
        err = self.env['central.sync.error'].search([
            ('model_name', '=', 'pos.config.payment_methods'),
            ('state', '=', 'pending'),
        ], limit=1)
        self.assertTrue(err)
        self.assertNotIn(pm, self.config.payment_method_ids)

        # Close session -> retry succeeds!
        session.action_pos_session_closing_control()
        self.assertFalse(self.config.session_ids.filtered(lambda s: s.state != 'closed'))
        err.write({'next_retry_at': False})
        retried = self._poll([dict(changes=[], latest_version=page['latest_version'], has_more=False)])
        self.assertEqual(retried, 1)
        self.assertEqual(err.state, 'resolved')
        self.assertIn(pm, self.config.payment_method_ids)

    def _till_env(self):
        env = patch.dict(os.environ, POS_SYNC_ROLE='till', POS_SYNC_CONFIG=str(self.config.id))
        env.start()
        self.addCleanup(env.stop)

    def _queue_assignment_while_open(self):
        """Open the till register and receive a payment method assignment it must refuse."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Bank Waiting', 'journal_id': self.bank_journal.id, 'company_id': self.company.id,
        })
        since = self.changes.search([], order='id desc', limit=1).id
        self.icp.set_param('central_to_till.last_version', str(since))
        with self.env.cr.savepoint() as sp:
            self.config.write({'payment_method_ids': [Command.link(pm.id)]})
            page = self.changes._build_changes_response(self.device, since)
            sp.rollback()
        session = self.env['pos.session'].create({'config_id': self.config.id, 'user_id': self.env.uid})
        with self.assertLogs('odoo.addons.central_to_till.models.sync_change', level='ERROR'):
            self._poll([page])
        err = self.env['central.sync.error'].search([
            ('model_name', '=', 'pos.config.payment_methods'), ('state', '!=', 'resolved')], limit=1)
        empty = dict(changes=[], latest_version=page['latest_version'], has_more=False)
        return pm, session, err, empty

    def test_open_register_never_uses_up_retries(self):
        pm, session, err, empty = self._queue_assignment_while_open()
        logs = self.env['till.sync.log'].search_count([])
        for _ in range(10):
            self.assertEqual(self._poll([empty]), 0)
        self.assertEqual((err.state, err.retry_count, err.next_retry_at), ('pending', 0, False))
        self.assertEqual(self.env['till.sync.log'].search_count([]), logs)
        self._till_env()
        with self.assertLogs('odoo.addons.central_to_till.models.sync_change', level='WARNING'):
            err.action_retry_now()
        self.assertEqual((err.state, err.retry_count), ('pending', 0))
        session.action_pos_session_closing_control()
        self.assertEqual(err.state, 'resolved')
        self.assertIn(pm, self.config.payment_method_ids)

    def test_closing_recovers_change_that_already_gave_up(self):
        pm, session, err, _empty = self._queue_assignment_while_open()
        err.write({'state': 'failed', 'retry_count': 5})
        self._till_env()
        session.action_pos_session_closing_control()
        self.assertEqual(err.state, 'resolved')
        self.assertIn(pm, self.config.payment_method_ids)

    def test_broken_change_does_not_block_closing_and_still_gives_up(self):
        _pm, session, err, empty = self._queue_assignment_while_open()
        item = json.loads(err.payload_json)
        item['data']['payment_method_uuids'] = ['00000000-0000-4000-8000-000000000009']
        err.payload_json = json.dumps(item)
        self._till_env()
        logger = 'odoo.addons.central_to_till.models.sync_change'
        with self.assertLogs(logger, level='WARNING'):
            session.action_pos_session_closing_control()
        self.assertEqual((session.state, err.state, err.retry_count), ('closed', 'pending', 1))
        for _ in range(4):
            err.next_retry_at = False
            with self.assertLogs(logger, level='WARNING'):
                self._poll([empty])
        self.assertEqual(err.state, 'failed')

    def test_till_guards_block_local_payment_method_edits(self):
        """On Till, local create/write/unlink of pos.payment.method and config payment_method_ids are blocked."""
        pm = self.config.payment_method_ids[:1]
        with patch.dict(os.environ, POS_SYNC_ROLE='till'):
            with self.assertRaisesRegex(UserError, 'managed on Central'):
                self.env['pos.payment.method'].create({
                    'name': 'Rogue Local', 'journal_id': self.bank_journal.id,
                })
            with self.assertRaisesRegex(UserError, 'managed on Central'):
                pm.write({'name': 'Tampered'})
            with self.assertRaisesRegex(UserError, 'managed on Central'):
                pm.unlink()
            with self.assertRaisesRegex(UserError, 'managed on Central'):
                self.config.write({'payment_method_ids': [Command.set(pm.ids)]})

    def test_idempotent_replay_and_noop_with_open_session(self):
        """Replaying identical payment method & config payloads is idempotent and does not fail on open session."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Idempotent Bank',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
            'sequence': 19,
        })
        since = self.changes.search([], order='id desc', limit=1).id
        self.config.write({'payment_method_ids': [Command.link(pm.id)]})
        page = self.changes._build_changes_response(self.device, since)

        # Open a session while local config ALREADY matches page -> replay must be a clean no-op!
        session = self.env['pos.session'].create({'config_id': self.config.id, 'user_id': self.env.uid})
        self.icp.set_param('central_to_till.last_version', str(since))
        applied = self._poll([page])
        self.assertEqual(applied, len(page['changes']))
        self.assertEqual(self.env['pos.payment.method'].search_count([('sync_uuid', '=', pm.sync_uuid)]), 1)
        session.action_pos_session_closing_control()

    def test_archive_and_invalid_payload_handling(self):
        """Archiving syncs active=False cleanly; invalid UUID / mismatched UUID fails safely into retry queue."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Archive Me',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        since = self.changes.search([], order='id desc', limit=1).id
        self.icp.set_param('central_to_till.last_version', str(since))

        with self.env.cr.savepoint() as sp:
            pm.write({'active': False})
            arch_page = self.changes._build_changes_response(self.device, since)
            sp.rollback()

        self.assertTrue(pm.active)
        self.assertEqual(self._poll([arch_page]), 1)
        self.assertFalse(pm.active)

        # Mismatched UUID inside payload data must raise cleanly and not corrupt DB.
        bad_item = dict(
            version=arch_page['latest_version'] + 1,
            model='pos.payment.method',
            operation='upsert',
            sync_uuid=pm.sync_uuid,
            data=dict(sync_uuid='00000000-0000-4000-8000-000000000001', name='Bad'),
        )
        bad_page = dict(changes=[bad_item], latest_version=bad_item['version'], has_more=False)
        with self.assertLogs('odoo.addons.central_to_till.models.sync_change', level='ERROR'):
            self.assertEqual(self._poll([bad_page]), 0)
        self.assertEqual(pm.name, 'Archive Me')

    def test_delete_referenced_payment_method_falls_back_to_archive(self):
        """If a Till payment method is referenced by a POS payment, delete falls back to archiving cleanly."""
        pm = self.env['pos.payment.method'].create({
            'name': 'Used Bank',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
        })
        pm_uuid = pm.sync_uuid
        self.config.write({'payment_method_ids': [Command.link(pm.id)]})

        # Create a POS session + order + payment referencing pm, then close session.
        session = self.env['pos.session'].create({'config_id': self.config.id, 'user_id': self.env.uid})
        prod = self.env['product.product'].create({
            'name': 'Ref Test Prod', 'available_in_pos': True, 'list_price': 50, 'taxes_id': [(5, 0, 0)],
        })
        order = self.env['pos.order'].create({
            'session_id': session.id,
            'company_id': self.company.id,
            'pricelist_id': self.config.pricelist_id.id,
            'amount_tax': 0.0,
            'amount_total': 50.0,
            'amount_paid': 50.0,
            'amount_return': 0.0,
            'lines': [Command.create({
                'product_id': prod.id, 'qty': 1, 'price_unit': 50.0,
                'price_subtotal': 50.0, 'price_subtotal_incl': 50.0,
            })],
            'payment_ids': [Command.create({
                'payment_method_id': pm.id, 'amount': 50.0,
            })],
        })
        order.write({'state': 'paid'})
        session.action_pos_session_closing_control()

        # Apply a delete event on Till -> cannot unlink (FK), must detach and archive!
        del_item = dict(
            version=999999,
            model='pos.payment.method',
            operation='delete',
            sync_uuid=pm_uuid,
            data={},
        )
        del_page = dict(changes=[del_item], latest_version=999999, has_more=False)
        self.assertEqual(self._poll([del_page]), 1)
        pm.invalidate_recordset()
        self.assertTrue(pm.exists())
        self.assertFalse(pm.active)
        self.assertNotIn(pm, self.config.payment_method_ids)
