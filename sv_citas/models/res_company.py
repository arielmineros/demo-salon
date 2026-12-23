# -*- coding: utf-8 -*-
from odoo import fields, models

from .cita_tipo import POLITICAS_FACTURACION


class ResCompany(models.Model):
    _inherit = 'res.company'

    sv_cita_politica_facturacion = fields.Selection(
        POLITICAS_FACTURACION, string='Política de facturación de citas',
        default='al_final', required=True)
    sv_cita_exigir_pago = fields.Boolean(
        string='Exigir pago para confirmar citas',
        help='Si la cita ya tiene factura, no se puede confirmar hasta que esté pagada.')
    sv_cita_correo_confirmacion = fields.Boolean(
        string='Enviar correo al confirmar la cita')
    sv_cita_horas_recordatorio = fields.Float(
        string='Recordatorio (horas antes)', default=24.0,
        help='Horas antes de la cita en que se envía el recordatorio por correo. '
             'Con 0 no se envían recordatorios.')
    sv_cita_cerrar_vencidas = fields.Boolean(
        string='Cerrar citas vencidas automáticamente',
        help='Cada día, las citas de días anteriores en borrador se cancelan y '
             'las confirmadas se marcan como "No asistió".')
    sv_cita_dias_seguimiento = fields.Integer(
        string='Próxima visita en (días)',
        help='Días después de la cita en que se sugiere la próxima visita. '
             'Con 0 no se sugiere. Cada tipo de cita puede definir su propio valor.')
    sv_cita_tipo_actividad_id = fields.Many2one(
        'mail.activity.type', string='Actividad de seguimiento',
        help='Actividad que se programa al responsable para contactar al cliente '
             'antes de su próxima visita. Por defecto: Llamada.')
    sv_cita_ubicacion_origen_id = fields.Many2one(
        'stock.location', string='Ubicación de existencias para citas',
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [id, False])]",
        help='De aquí se descuentan los productos usados o vendidos en las citas. '
             'Si se deja vacío se usa la ubicación de existencias del primer almacén.')
    sv_cita_ubicacion_venta_id = fields.Many2one(
        'stock.location', string='Destino de productos cobrados',
        domain="[('usage', '=', 'customer')]",
        help='Ubicación a la que salen los productos que se cobran al cliente. '
             'Por defecto: Clientes.')
    sv_cita_ubicacion_consumo_id = fields.Many2one(
        'stock.location', string='Destino del consumo interno',
        domain="[('usage', 'in', ('inventory', 'production'))]",
        help='Ubicación a la que salen los insumos usados en el servicio que no se '
             'cobran. Por defecto: "Consumo en citas".')
