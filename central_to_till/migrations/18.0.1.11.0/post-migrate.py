from odoo import SUPERUSER_ID, api

from odoo.addons.central_to_till.models.sync_change import _ensure_uuid


def migrate(cr, version):
    # Products already given a ZV Discount Engine discount: send them again so
    # tills get the new field. Only central logs changes.
    env = api.Environment(cr, SUPERUSER_ID, {})
    templates = env['product.template'].with_context(active_test=False)
    for tmpl in templates.search([('zv_pos_discount', '!=', 0)]):
        env['central.sync.change']._log_change(
            'product.template', _ensure_uuid(tmpl), res_id=tmpl.id, company_id=tmpl.company_id.id)
