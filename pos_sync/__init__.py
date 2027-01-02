from . import bridge
from . import monitor
from . import sync_key
from . import tax_identity
from . import payment_identity


def post_init_hook(env):
    tax_identity.initialize_taxes(env.cr)
    payment_identity.initialize_payment_methods(env.cr)
