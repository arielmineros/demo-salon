# -*- coding: utf-8 -*-
{
    'name': "sv_point_of_sale",

    'summary': """
      modifcaiones para el punto de venta de la version 18 
      
      """,

    'description': """
    echo por el layox
    ⠄⠄⠄⠄⢠⣿⣿⣿⣿⣿⢻⣿⣿⣿⣿⣿⣿⣿⣿⣯⢻⣿⣿⣿⣿⣆⠄⠄⠄
    ⠄⠄⣼⢀⣿⣿⣿⣿⣏⡏⠄⠹⣿⣿⣿⣿⣿⣿⣿⣿⣧⢻⣿⣿⣿⣿⡆⠄⠄
    ⠄⠄⡟⣼⣿⣿⣿⣿⣿⠄⠄⠄⠈⠻⣿⣿⣿⣿⣿⣿⣿⣇⢻⣿⣿⣿⣿⠄⠄
    ⠄⢰⠃⣿⣿⠿⣿⣿⣿⠄⠄⠄⠄⠄⠄⠙⠿⣿⣿⣿⣿⣿⠄⢿⣿⣿⣿⡄⠄
    ⠄⢸⢠⣿⣿⣧⡙⣿⣿⡆⠄⠄⠄⠄⠄⠄⠄⠈⠛⢿⣿⣿⡇⠸⣿⡿⣸⡇⠄
    ⠄⠈⡆⣿⣿⣿⣿⣦⡙⠳⠄⠄⠄⠄⠄⠄⢀⣠⣤⣀⣈⠙⠃⠄⠿⢇⣿⡇⠄
    ⠄⠄⡇⢿⣿⣿⣿⣿⡇⠄⠄⠄⠄⠄⣠⣶⣿⣿⣿⣿⣿⣿⣷⣆⡀⣼⣿⡇⠄
    ⠄⠄⢹⡘⣿⣿⣿⢿⣷⡀⠄⢀⣴⣾⣟⠉⠉⠉⠉⣽⣿⣿⣿⣿⠇⢹⣿⠃⠄
    ⠄⠄⠄⢷⡘⢿⣿⣎⢻⣷⠰⣿⣿⣿⣿⣦⣀⣀⣴⣿⣿⣿⠟⢫⡾⢸⡟⠄.
    ⠄⠄⠄⠄⠻⣦⡙⠿⣧⠙⢷⠙⠻⠿⢿⡿⠿⠿⠛⠋⠉⠄⠂⠘⠁⠞⠄⠄⠄
    ⠄⠄⠄⠄⠄⠈⠙⠑⣠⣤⣴⡖⠄⠿⣋⣉⣉⡁⠄⢾⣦⠄⠄⠄⠄⠄⠄⠄⠄
    """,

    'author': "IPCOMLA  S.A. de C.V.",
    'website': "https://odoo.ipcomla.com/",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/13.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Uncategorized',
    'version': '18.0',

    # any module necessary for this one to work correctly
    'depends': ['base','account','point_of_sale','pos_self_order','sv_accounting','web', 'bus', 'mail', 'hr', 'mrp', 'sv_fe'],
    # always loaded
    'data': [
        'data/cron.xml',
        # Antes que las vistas: product_template_view.xml usa el grupo
        # 'Ve productos restringidos' que se crea aquí.
        'security/pos_config_rules.xml',
        'views/pos_order_back.xml',
        # Antes que pos_config_view.xml: las dos vistas heredan el formulario de
        # ajustes y, si se quita un campo de esta, la versión anterior en la base
        # rompe la validación de la otra durante la actualización.
        'views/res_config_settings_views.xml',
        'views/pos_config_view.xml',
        'views/product_template_view.xml',
        'views/mrp_bom_views.xml',
        'views/extra_catalog_views.xml',
        'views/pos_order.xml',
        'views/account_move.xml',
        
        

        
        'views/nocontrol.xml',
        'views/account.xml',
        'views/pos_kitchen_display_views.xml',
        'security/ir.model.access.csv',
        'views/res_users_views.xml',
        'views/pos_screen_views.xml',


       
    ],
    'qweb': [
        'static/src/xml/payment_method.xml',
    ],
     'assets': {
        'point_of_sale._assets_pos': [
            'sv_point_of_sale/static/src/css/sv_theme_tokens.css',
            'sv_point_of_sale/static/src/js/payment_method.js',
            'sv_point_of_sale/static/src/js/supervisor_pin/supervisor_pin.js',
            'sv_point_of_sale/static/src/js/cajon/abrir_cajon.js',
            'sv_point_of_sale/static/src/js/validation.js',
            'sv_point_of_sale/static/src/js/print.js',
            'sv_point_of_sale/static/src/overrides/models/pos_order.js',
            'sv_point_of_sale/static/src/js/paymentorder.js',
            'sv_point_of_sale/static/src/js/bton_dte_receipt.js',
            'sv_point_of_sale/static/src/js/ticket_screen_dte_print.js',
            'sv_point_of_sale/static/src/js/tips.js',
            'sv_point_of_sale/static/src/js/preCuenta.js',
            'sv_point_of_sale/static/src/js/cash_open_box.js',
            'sv_point_of_sale/static/src/js/product_price_badge.js',
            'sv_point_of_sale/static/src/css/product_price_badge.css',
            'sv_point_of_sale/static/src/js/kitchen.js',
            'sv_point_of_sale/static/src/js/ticket_screen_refund.js',
            'sv_point_of_sale/static/src/js/OrdenScreen.js',
            'sv_point_of_sale/static/src/js/ProductScreen.js',
            'sv_point_of_sale/static/src/css/display_stock.css',
            'sv_point_of_sale/static/src/css/sold_out.css',
            'sv_point_of_sale/static/src/css/order_type.css',
            'sv_point_of_sale/static/src/js/order_type/order_type.js',
            'sv_point_of_sale/static/src/js/combo_price/combo_price.js',
            'sv_point_of_sale/static/src/css/ingredient_picker.css',
            'sv_point_of_sale/static/src/css/product_card_image.css',
            'sv_point_of_sale/static/src/js/validateOrder.js',
            "sv_point_of_sale/static/src/js/payment_pin.js",

            
            
            


            'sv_point_of_sale/static/src/xml/**/*',
            'sv_point_of_sale/static/src/js/product_screen.js',
            'sv_point_of_sale/static/src/js/customer_name/customer_name.js',
            'sv_point_of_sale/static/src/js/discount_pin/discount_pin.js',
            'sv_point_of_sale/static/src/js/supervisor_pin/remove_line_pin.js',
            'sv_point_of_sale/static/src/js/supervisor_pin/cancel_order_pin.js',
            'sv_point_of_sale/static/src/js/recetas/receta_qty_display.js',
            'sv_point_of_sale/static/src/js/extras/extras.js',
            'sv_point_of_sale/static/src/js/recetas/receta_validation.js',
            'sv_point_of_sale/static/src/js/recetas/combo_stock_validation.js',
            'sv_point_of_sale/static/src/js/recetas/ingredient_picker_popup.js',
            'sv_point_of_sale/static/src/js/recetas/ingredient_picker.js',
            'sv_point_of_sale/static/src/css/edit_order.css',
            'sv_point_of_sale/static/src/js/edit_order/edit_order.js',
            'sv_point_of_sale/static/src/css/drink_picker.css',
            'sv_point_of_sale/static/src/js/drink_picker/drink_picker_popup.js',
            'sv_point_of_sale/static/src/js/drink_picker/drink_picker.js',
            #'sv_point_of_sale/static/src/js/customer.js'
         
            #'sv_point_of_sale/static/src/js/dte_recipt_screem.js',
            #"sv_point_of_sale/static/src/xml/ticket_screen.xml",

        ],
        "point_of_sale.assets": [
        #"sv_point_of_sale/static/src/xml/dte.xml",
        ],
        "pos_self_order.assets": [
            'sv_point_of_sale/static/src/js/self_order/kiosk_payment_methods.js',
            'sv_point_of_sale/static/src/js/self_order/cheapest_variant.js',
            'sv_point_of_sale/static/src/js/self_order/customize_popup.js',
            'sv_point_of_sale/static/src/js/self_order/customize_popup.xml',
            'sv_point_of_sale/static/src/js/self_order/customize.js',
            'sv_point_of_sale/static/src/css/kiosk_customize.css',
            'sv_point_of_sale/static/src/css/product_card_image.css',
        ],
        'web.assets_qweb': [
       # "sv_point_of_sale/static/src/xml/dte.xml",
        ],
        'web._assets_primary_variables': [
            ('prepend', 'sv_point_of_sale/static/src/scss/theme_colors.scss'),
        ],
        'web.assets_backend': [
              'sv_point_of_sale/static/src/css/account_style.css',
              'sv_point_of_sale/static/src/css/sv_theme_tokens.css',
              'sv_point_of_sale/static/src/xml/icons.xml',
              'sv_point_of_sale/static/src/js/services/*.js',
              'sv_point_of_sale/static/src/js/kitchen_display/key_labels.js',
              'sv_point_of_sale/static/src/js/key_capture/key_capture.js',
              'sv_point_of_sale/static/src/js/key_capture/key_capture.xml',
              'sv_point_of_sale/static/src/js/kitchen_display/kitchen_display_action.js',
              'sv_point_of_sale/static/src/js/kitchen_display/kitchen_display_action.xml',
              'sv_point_of_sale/static/src/css/kitchen_display.css',
              'sv_point_of_sale/static/src/js/order_board/order_board_action.js',
              'sv_point_of_sale/static/src/js/order_board/order_board_action.xml',
              'sv_point_of_sale/static/src/css/order_board.css',
        ],
        
    },
}
