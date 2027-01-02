"""Stable POS payment method identity shared with central_to_till."""
import uuid

from odoo import api, fields, models


def initialize_payment_methods(cr):
    """Assign deterministic sync_uuid to pre-existing POS payment methods.

    Central and cloned Tills share the same journal codes and en_US method
    names, so deriving a deterministic UUIDv5 links pre-existing Cash/Bank
    methods without duplicating them.
    """
    cr.execute("""
        SELECT pm.id,
               COALESCE(pm.company_id, 0),
               COALESCE(j.type, 'pay_later'),
               COALESCE(j.code, ''),
               COALESCE(pm.name->>'en_US', ''),
               pm.sync_uuid
          FROM pos_payment_method pm
          LEFT JOIN account_journal j ON j.id = pm.journal_id
         ORDER BY pm.id ASC
    """)
    rows = cr.fetchall()
    used_uuids = set()
    seen_keys = {}

    for pm_id, comp_id, jtype, jcode, name, existing_uuid in rows:
        if existing_uuid and existing_uuid not in used_uuids:
            used_uuids.add(existing_uuid)
            continue
        base_key = f'central_to_till/pos.payment.method/{comp_id}/{jtype}/{jcode}/{name}'
        occ = seen_keys.get(base_key, 0)
        seen_keys[base_key] = occ + 1
        seed = base_key if occ == 0 else f'{base_key}#{occ}'
        new_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, seed))
        while new_uuid in used_uuids:
            occ += 1
            new_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f'{base_key}#{occ}'))
        used_uuids.add(new_uuid)
        cr.execute(
            'UPDATE pos_payment_method SET sync_uuid = %s WHERE id = %s',
            (new_uuid, pm_id),
        )


class PaymentMethodIdentity(models.Model):
    _inherit = 'pos.payment.method'

    sync_uuid = fields.Char(
        string='Sync UUID',
        copy=False,
        readonly=True,
        index=True,
    )

    _sql_constraints = [
        (
            'central_pm_uuid_unique',
            'unique(sync_uuid)',
            'POS payment method sync UUID must be unique.',
        ),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault('sync_uuid', str(uuid.uuid4()))
        return super().create(vals_list)
