from odoo.addons.pos_sync.payment_identity import initialize_payment_methods


def migrate(cr, version):
    initialize_payment_methods(cr)
