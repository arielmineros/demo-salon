# -*- coding: utf-8 -*-
{
    'name': "sv_electronica",

    'summary': """
       Contiene las configuraciones para la facturacion electronica de El Salvador""",

    'description': """
        Contiene las configuraciones para la facturacion electronica de El Salvador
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

    'author': "RG Ingenieros",
    'website': "https://rgingenierossv.com/",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/13.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Uncategorized',
    'version': '18.0.17.2.0',

    # any module necessary for this one to work correctly
    'depends': ['base','account','sv_accounting','sv_caja','web','bus','queue_job'],

    'assets': {
        'web.assets_backend': [
            'sv_fe/static/src/js/fe_refresh.js',
        ],
    },

    # always loaded
    'data': [
        # datos para la sv_fe
        #---------------------------------------------------------------------------'data',
        'data/data_actividades.xml',
        'data/data_ambiente.xml',
        'data/data_condicion_pago.xml',
        'data/data_contingencia.xml',
        'data/data_departamento.xml',
        'data/data_doc_asociados.xml',
        'data/data_doc_contingencia.xml',
        'data/data_domicilio.xml',
        'data/data_establecimiento.xml',
        'data/data_forma_pago.xml',
        'data/data_generacion.xml',
        'data/data_icoterms.xml',
        'data/data_identificaciones.xml',
        'data/data_medida.xml',
        'data/data_modelo.xml',
        'data/data_municipios.xml',
        'data/data_distrito.xml',
        'data/data_normativa.xml',
        'data/data_nota_remision.xml',
        'data/data_paises.xml',
        'data/data_plazo.xml',
        'data/data_regimen.xml',
        'data/data_resinto.xml',
        'data/data_retenciones.xml',
        'data/data_servicios_medicos.xml',
        'data/data_tipo_documento.xml',
        'data/data_tipo_persona.xml',
        'data/data_tipos_donacion.xml',
        'data/data_transmision.xml',
        'data/data_transporte.xml',
        'data/data_tributo.xml',
        'data/data_validaciones.xml',
        'data/sv_tipo_item.xml',
        'data/secuencias.xml',
        'data/queue_job.xml',
        
        
        #fin de los datos para sv fe
        #-------------------------------------------------------------reportes
        'reports/dte_json.xml',
        'reports/DTE-IPCOMLA.xml',
        'reports/dte_general.xml',
        'reports/dte_remison.xml',
        'reports/json_remision.xml',
        'reports/dte_donacion.xml',
        'reports/dte_retencion.xml',
        #--------------------------------------------------------------vistas
        'views/account_move.xml',
        'views/retencion.xml',
        'views/account_fields.xml',
        'views/account_tax.xml',
        'views/ambiente_fe.xml',
        'views/contingencia.xml',
        'views/country.xml',
        'views/documentos.xml',
        'views/icoterms.xml',
        'views/journal.xml',
        'views/oum_categoria.xml',
        'views/patner.xml',
        'views/payment.xml',
        'views/product.xml',
        'views/res_company.xml',
        'views/stock.xml',
        'views/descarga_dtes.xml',
        'views/dte_test.xml',
        'views/cron.xml',
        'views/coste.xml',
        
        
        
        
        
        'security/security.xml',

        
        #--------------------------------------------------------------grupos y seguridad
        'security/ir.model.access.csv',
        #--------------------------------------------------------------normativas FE (después de la seguridad: usa sus grupos)
        'views/normativa.xml',
        'views/configurador.xml',
        #--------------------------------------------------------------wizard
        'wizard/donacion.xml'
       
    ],
}
