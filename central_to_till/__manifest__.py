{
    'name': 'Central to Till Sync',
    'summary': 'Sync the product catalog to tills and monitor negative stock on Central.',
    'version': '18.0.1.12.1',
    'assets': {
        'point_of_sale._assets_pos': [
            'central_to_till/static/src/catalog_banner.js',
            'central_to_till/static/src/catalog_banner.xml',
        ],
    },
    'category': 'Sales/Point of Sale',
    'author': 'zaidV',
    'license': 'LGPL-3',
    'depends': ['point_of_sale', 'stock', 'pos_sync', 'zv_discount_engine'],
    'data': [
        'security/ir.model.access.csv',
        'views/sync_views.xml',
        'views/payment_method_sync_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
