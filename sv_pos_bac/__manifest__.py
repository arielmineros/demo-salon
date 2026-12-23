# -*- coding: utf-8 -*-
{
    'name': "sv_pos_bac",
    'summary': "Cobro con tarjeta en el POS con el datáfono de BAC Credomatic (Transaction Manager)",
    'description': """
Integra el Punto de Venta con el BAC Transaction Manager (TM) que corre en la PC de la caja
(http://localhost:2493) y maneja el PinPad Ingenico.

- Venta (SALE): al elegir el método de pago BAC el monto llega solo al datáfono.
- Anulación (VOID): al revertir en el POS un pago con tarjeta ya aprobado.
- Reversa (REVERSE): automática cuando la venta termina sin respuesta segura (timeout / error de comunicación).
- Consulta de lote (BATCH_INQUIRY) y Cierre de lote (BATCH_SETTLEMENT): desde el menú del POS;
  el cierre de lote también se hace al cerrar la caja.
- Bitácora de todas las operaciones enviadas al datáfono, con los tiempos de cada cobro
  (Odoo, datáfono y BAC, ticket y Hacienda) para ubicar dónde se va el tiempo.
    """,
    'author': "IPCOMLA  S.A. de C.V.",
    'website': "https://odoo.ipcomla.com/",
    'category': 'Sales/Point of Sale',
    'version': '18.0.1.2.0',
    'depends': ['point_of_sale'],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_sequence.xml',
        'views/pos_payment_method_views.xml',
        'views/bac_transaccion_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'sv_pos_bac/static/src/app/**/*',
        ],
    },
    'installable': True,
    'license': 'LGPL-3',
}
