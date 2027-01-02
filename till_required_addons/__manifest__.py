# This addon has no features of its own. It is the list of addons every till must have.
#
# To switch on another addon on all tills:
#   1. Add its name to 'depends'.
#   2. Raise 'version'. Without this, tills do not notice the change.
# The next Update on each till then installs it.
#
# Do not add addons that only Central needs (for example pos_hierarchy_sales_report).
# Do not uninstall a listed addon on a till: Odoo would uninstall this one with it.
{
    'name': 'Till Required Addons',
    'summary': 'Installs the addons that every till must have.',
    'version': '18.0.1.0.0',
    'category': 'Sales/Point of Sale',
    'license': 'LGPL-3',
    'depends': [
        'pos_sync',
        'central_to_till',
        'salesperson_commission',
        'salesperson_sync',
        'custom_receipts_for_pos',
        'pos_cashier_restrictions',
        'cashier_outside_pos_ui',
        'prismify_branding',
        'hide_chat_systray',
    ],
    'installable': True,
}
