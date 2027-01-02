import json
from uuid import uuid4

import psycopg2
from odoo import Command, fields
from odoo.addons.point_of_sale.tests.common import TestPoSCommon
from odoo.addons.pos_sync.closing import capture_close, receive_close, validate_close
from odoo.addons.pos_sync.payment_identity import initialize_payment_methods
from odoo.addons.pos_sync.posting import InvalidSale, match_payment
from odoo.addons.pos_sync.protocol import encode, validate
from odoo.tests import tagged


def _product_ref(env, code):
    if 'style_code' in env['product.template']._fields:
        return dict(style_code=code, size=False, product_color=False)
    return dict(default_code=code)


@tagged('post_install', '-at_install')
class TestPaymentSyncUuid(TestPoSCommon):
    def setUp(self):
        super().setUp()
        self.config = self.basic_config
        self.bank_journal = self.bank_pm1.journal_id
        self.jazzcash = self.env['pos.payment.method'].create({
            'name': 'JazzCash',
            'journal_id': self.bank_journal.id,
            'company_id': self.config.company_id.id,
            'sequence': 20,
        })
        self.config.write({
            'payment_method_ids': [Command.set([self.cash_pm1.id, self.bank_pm1.id, self.jazzcash.id])],
        })
        initialize_payment_methods(self.env.cr)
        self.env['pos.payment.method'].invalidate_model()

        self.tea = self.env['product.product'].create(dict(
            name='SSUID Test Tea',
            **_product_ref(self.env, 'SSUID-TEA'),
            available_in_pos=True,
            is_storable=True,
            taxes_id=[(5, 0, 0)],
            list_price=100,
        ))
        self.open_new_session()
        self.shift = str(uuid4())
        self.pos_session.sync_source_shift = self.shift
        self.device = dict(config=self.config.id, company=self.config.company_id.id, code='TILL-SSUID')
        self.queue = self.env['pos.sync.stage'].sudo()
        self.queue.create(dict(
            kind='session_open', event=self.shift, origin=self.device['code'],
            session_id=self.pos_session.id, state='received', payload='{}',
        ))

    def _make_sale(self, payment_dict):
        now = fields.Datetime.to_string(fields.Datetime.now())
        return dict(
            v=5,
            event=str(uuid4()),
            order=str(uuid4()),
            shift=self.shift,
            sold_utc=now,
            currency=self.config.currency_id.name,
            total=100.0,
            rounding=0.0,
            amount_return=0.0,
            stock_times=[],
            lines=[dict(
                key=self.tea.default_code or '',
                barcode=self.tea.barcode or '',
                name=self.tea.name,
                variant=[],
                options=[],
                qty=1,
                unit=100.0,
                discount=0.0,
                subtotal=100.0,
                tax_amount=0.0,
                taxes=[],
                amount=100.0,
            )],
            payments=[dict(paid_utc=now, amount=100.0, **payment_dict)],
        )

    def test_protocol_and_close_validate_payment_sync_uuid(self):
        """protocol.validate and closing.validate_close accept valid UUIDs and reject malformed ones."""
        valid = self._make_sale(dict(key='JazzCash', kind='bank', sync_uuid=self.jazzcash.sync_uuid))
        self.assertTrue(validate(valid))

        # Legacy payload without sync_uuid still passes.
        legacy = self._make_sale(dict(key='JazzCash', kind='bank'))
        self.assertTrue(validate(legacy))

        # Malformed sync_uuid must be rejected.
        for bad in ('', 'not-a-uuid', 12345, None, self.jazzcash.sync_uuid.upper()):
            bad_sale = self._make_sale(dict(key='JazzCash', kind='bank', sync_uuid=bad))
            with self.assertRaises(ValueError):
                validate(bad_sale)

        # Closing payload validation for payments and bank_diffs.
        now = fields.Datetime.to_string(fields.Datetime.now())
        close_obj = dict(
            v=1, event=str(uuid4()), shift=self.shift, currency=self.config.currency_id.name,
            opening=0.0, expected=0.0, counted=0.0, orders=1,
            signature='0' * 64, notes='', closed_at=now,
            payments=[dict(key='JazzCash', kind='bank', amount=100.0, sync_uuid=self.jazzcash.sync_uuid)],
            bank_diffs=[dict(key='JazzCash', kind='bank', amount=5.0, sync_uuid=self.jazzcash.sync_uuid)],
        )
        self.assertTrue(validate_close(close_obj))

        for bad in ('', 'bad-uuid', None, 99):
            bad_pm_close = dict(close_obj, payments=[dict(key='JazzCash', kind='bank', amount=100.0, sync_uuid=bad)])
            with self.assertRaises(ValueError):
                validate_close(bad_pm_close)
            bad_diff_close = dict(close_obj, bank_diffs=[dict(key='JazzCash', kind='bank', amount=5.0, sync_uuid=bad)])
            with self.assertRaises(ValueError):
                validate_close(bad_diff_close)

    def test_queue_sale_and_capture_close_emit_sync_uuid(self):
        """Order._queue_sale and capture_close emit payment method sync_uuid."""
        sale = self._make_sale(dict(key='JazzCash', kind='bank', sync_uuid=self.jazzcash.sync_uuid))
        res = self.queue._receive(self.device, sale, encode(sale))
        self.assertEqual(res['status'], 'posted', res)
        order = self.env['pos.order'].browse(res['order_id'])
        self.assertEqual(order.payment_ids.payment_method_id, self.jazzcash)

        # Re-queue as if on a Till and inspect emitted payment payload.
        self.queue.search([('order_id', '=', order.id)]).unlink()
        row = order._queue_sale()
        queued = json.loads(row.payload)
        self.assertEqual(queued['payments'][0]['sync_uuid'], self.jazzcash.sync_uuid)
        self.assertEqual(queued['payments'][0]['key'], 'JazzCash')
        self.assertTrue(validate(queued))

        # Capture close snapshot and verify sync_uuid on both payments and bank_diffs.
        self.pos_session.pilot_shift = self.shift
        close_vals = capture_close(self.pos_session, {self.jazzcash.id: 2.5}, False)
        self.assertEqual(close_vals['state'], 'pending', close_vals.get('message'))
        close_data = json.loads(close_vals['payload'])
        self.assertEqual(close_data['payments'][0]['sync_uuid'], self.jazzcash.sync_uuid)
        self.assertEqual(close_data['bank_diffs'][0]['sync_uuid'], self.jazzcash.sync_uuid)

    def test_offline_rename_matches_sale_and_bank_diff_by_sync_uuid(self):
        """Renaming JazzCash -> JazzCash Wallet on Central still matches queued Till sales & closing bank_diffs."""
        # Queue sale under OLD name 'JazzCash' with sync_uuid.
        sale = self._make_sale(dict(key='JazzCash', kind='bank', sync_uuid=self.jazzcash.sync_uuid))

        # Rename JazzCash on Central (bypass open-session lock via SQL/new name simulation on a fresh shift).
        self.env.cr.execute(
            "UPDATE pos_payment_method SET name = jsonb_build_object('en_US', 'JazzCash Wallet') WHERE id = %s",
            [self.jazzcash.id],
        )
        self.jazzcash.invalidate_recordset()
        self.assertEqual(self.jazzcash.name, 'JazzCash Wallet')

        # Sale with old name 'JazzCash' + sync_uuid posts cleanly to renamed 'JazzCash Wallet'!
        res = self.queue._receive(self.device, sale, encode(sale))
        self.assertEqual(res['status'], 'posted', res)
        order = self.env['pos.order'].browse(res['order_id'])
        self.assertEqual(order.payment_ids.payment_method_id, self.jazzcash)

        # Session close with bank_diff under old name 'JazzCash' + sync_uuid also closes cleanly!
        now = fields.Datetime.to_string(fields.Datetime.now())
        close_obj = dict(
            v=1, event=str(uuid4()), shift=self.shift, currency=self.config.currency_id.name,
            opening=0.0, expected=0.0, counted=0.0, orders=1,
            signature='0' * 64, notes='Renamed method close', closed_at=now,
            payments=[dict(key='JazzCash', kind='bank', amount=100.0, sync_uuid=self.jazzcash.sync_uuid)],
            bank_diffs=[dict(key='JazzCash', kind='bank', amount=1.0, sync_uuid=self.jazzcash.sync_uuid)],
        )
        close_payload = validate_close(close_obj)
        close_res = receive_close(self.queue, self.device, close_obj, close_payload)
        self.assertEqual(close_res['status'], 'closed', close_res)
        self.assertEqual(self.pos_session.state, 'closed')

    def test_removed_method_sync_uuid_is_rejected_not_misposted(self):
        """A known removed/disabled Central sync_uuid must NOT silently fall back to another bank method."""
        removed_pm = self.env['pos.payment.method'].create({
            'name': 'Removed Wallet',
            'journal_id': self.bank_journal.id,
            'company_id': self.config.company_id.id,
        })
        # Session only has cash_pm1 + bank_pm1 (1 bank method) — NOT removed_pm!
        methods = self.cash_pm1 | self.bank_pm1
        with self.assertRaisesRegex(InvalidSale, 'not enabled on the central register'):
            match_payment(methods, self.device, dict(
                key='Removed Wallet', kind='bank', sync_uuid=removed_pm.sync_uuid,
            ))

    def test_unknown_sync_uuid_falls_back_and_type_mismatch_rejected(self):
        """Unknown UUID (uncloned legacy till) falls back to name; kind mismatch is rejected."""
        methods = self.cash_pm1 | self.bank_pm1 | self.jazzcash
        # Unknown UUID falls back to exact name 'JazzCash'.
        matched = match_payment(methods, self.device, dict(
            key='JazzCash', kind='bank', sync_uuid=str(uuid4()),
        ))
        self.assertEqual(matched, self.jazzcash)

        # Cash sync_uuid sent with kind='bank' must fail!
        with self.assertRaises(InvalidSale):
            match_payment(methods, self.device, dict(
                key='Cash', kind='bank', sync_uuid=self.cash_pm1.sync_uuid,
            ))

    def test_duplicate_sync_uuid_blocked_and_initialize_is_deterministic(self):
        """DB unique constraint blocks duplicate sync_uuid, and initialize_payment_methods handles duplicate names."""
        with self.assertRaises(psycopg2.IntegrityError), self.env.cr.savepoint():
            self.env['pos.payment.method'].create({
                'name': 'Dup UUID',
                'journal_id': self.bank_journal.id,
                'company_id': self.config.company_id.id,
                'sync_uuid': self.jazzcash.sync_uuid,
            })

        # Two methods with identical names and NULL sync_uuid get distinct deterministic UUIDs.
        m1 = self.env['pos.payment.method'].create({
            'name': 'Twin Bank', 'journal_id': self.bank_journal.id, 'company_id': self.config.company_id.id,
        })
        m2 = self.env['pos.payment.method'].create({
            'name': 'Twin Bank', 'journal_id': self.bank_journal.id, 'company_id': self.config.company_id.id,
        })
        self.env.cr.execute("UPDATE pos_payment_method SET sync_uuid = NULL WHERE id IN %s", [(m1.id, m2.id)])
        initialize_payment_methods(self.env.cr)
        (m1 | m2).invalidate_recordset()
        self.assertTrue(m1.sync_uuid)
        self.assertTrue(m2.sync_uuid)
        self.assertNotEqual(m1.sync_uuid, m2.sync_uuid)
