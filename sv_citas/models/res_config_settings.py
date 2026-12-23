# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sv_cita_politica_facturacion = fields.Selection(
        related='company_id.sv_cita_politica_facturacion', readonly=False, required=True)
    sv_cita_exigir_pago = fields.Boolean(
        related='company_id.sv_cita_exigir_pago', readonly=False)
    sv_cita_correo_confirmacion = fields.Boolean(
        related='company_id.sv_cita_correo_confirmacion', readonly=False)
    sv_cita_horas_recordatorio = fields.Float(
        related='company_id.sv_cita_horas_recordatorio', readonly=False)
    sv_cita_cerrar_vencidas = fields.Boolean(
        related='company_id.sv_cita_cerrar_vencidas', readonly=False)
    sv_cita_dias_seguimiento = fields.Integer(
        related='company_id.sv_cita_dias_seguimiento', readonly=False)
    sv_cita_tipo_actividad_id = fields.Many2one(
        related='company_id.sv_cita_tipo_actividad_id', readonly=False)
    sv_cita_ubicacion_origen_id = fields.Many2one(
        related='company_id.sv_cita_ubicacion_origen_id', readonly=False)
    sv_cita_ubicacion_venta_id = fields.Many2one(
        related='company_id.sv_cita_ubicacion_venta_id', readonly=False)
    sv_cita_ubicacion_consumo_id = fields.Many2one(
        related='company_id.sv_cita_ubicacion_consumo_id', readonly=False)
