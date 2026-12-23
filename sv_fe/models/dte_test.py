# -*- coding: utf-8 -*-
"""DTE TEST: simulación de la transmisión de un DTE para demostraciones, sin acceso a Hacienda.

Arma el JSON y el PDF con los mismos métodos que el envío real, pero no firma, no transmite, no
envía correo y no toca `sello`, `dte_estado` ni la respuesta de MH: el resultado queda en campos
propios (dte_test_*). Así la factura sigue pendiente para los reportes fiscales y los crons, y se
puede transmitir de verdad después.
"""
import json
import uuid
from datetime import datetime, timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# CAT-001 de Hacienda: modo prueba
AMBIENTE_PRUEBAS = '00'

DTE_TEST_ESTADOS = [
    ('PROCESADO', 'PROCESADO'),
    ('RECHAZADO', 'RECHAZADO'),
    ('INVALIDADO', 'INVALIDADO'),
    ('POR TRANSMITIR', 'POR TRANSMITIR'),
]
ESTADOS_CON_SELLO = ('PROCESADO', 'INVALIDADO')

# estado simulado -> (descripcionMsg, observaciones) de la respuesta
_RESPUESTAS = {
    'PROCESADO': ('RECIBIDO', []),
    'RECHAZADO': ('DOCUMENTO RECHAZADO', ['[receptor.numDocumento] VALOR NO VÁLIDO (rechazo simulado)']),
    'INVALIDADO': ('DOCUMENTO INVALIDADO', []),
    'POR TRANSMITIR': ('SIN RESPUESTA DE HACIENDA', ['Hacienda fuera de línea (simulado)']),
}


class sv_fe_move_dte_test(models.Model):
    _inherit = 'account.move'

    dte_test_estado = fields.Selection(DTE_TEST_ESTADOS, string="Estado DTE TEST", copy=False, readonly=True)
    dte_test_sello = fields.Char("Sello DTE TEST", copy=False, readonly=True)
    dte_test_respuesta = fields.Text("Respuesta simulada", copy=False, readonly=True)

    @api.depends('dte_test_sello')
    def get_qr(self):
        super().get_qr()
        for r in self:
            if not r.sello and r.dte_test_sello:
                r.dte_qr = ('https://admin.factura.gob.sv/consultaPublica%%3Fambiente=%s%%26codGen=%s%%26fechaEmi=%s'
                            % (AMBIENTE_PRUEBAS, r.uuid, r._fe_fecha_emision_original()))

    def button_draft(self):
        # la factura va a cambiar: el resultado simulado ya no le corresponde
        res = super().button_draft()
        self.filtered('dte_test_estado').write({
            'dte_test_estado': False, 'dte_test_sello': False, 'dte_test_respuesta': False})
        return res

    def action_dte_test(self):
        """Abre el asistente para elegir el estado que se quiere mostrar."""
        self.ensure_one()
        self._fe_test_validar()
        return {
            'type': 'ir.actions.act_window',
            'name': _('DTE TEST'),
            'res_model': 'sv_fe.dte_test',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_move_id': self.id},
        }

    def _fe_test_validar(self):
        self.ensure_one()
        if self.state != 'posted':
            raise UserError(_('Publique la factura antes de generar el DTE TEST.'))
        if self.sello:
            raise UserError(_('El DTE %s ya fue transmitido a Hacienda.', self.display_name))
        if self.fe_job_activo:
            raise UserError(_('El DTE %s está en cola para Hacienda.', self.display_name))

    def _fe_test_simular(self, estado):
        """Genera el JSON y el PDF, los adjunta en el chatter y deja el estado simulado."""
        self._fe_test_validar()
        self._fe_resolver_esquema()
        # asigna código de generación y número de control (hace commit: va antes de lo demás)
        self.ensure_identificacion_data()
        # el JSON de donación exige date_confirm, que solo debe quedar fija al transmitir de verdad
        sin_fecha = not self.date_confirm
        if sin_fecha:
            self.date_confirm = fields.Datetime.now()
        self._fe_json_vista_previa()
        sello = False
        if estado in ESTADOS_CON_SELLO:
            sello = self.dte_test_sello or 'TEST' + uuid.uuid4().hex.upper()
        descripcion, observaciones = _RESPUESTAS[estado]
        self.write({
            'dte_test_estado': estado,
            'dte_test_sello': sello,
            'dte_test_respuesta': json.dumps({
                'ambiente': AMBIENTE_PRUEBAS,
                'estado': estado,
                'codigoGeneracion': self.uuid,
                'selloRecibido': sello or None,
                'fhProcesamiento': (datetime.now() + timedelta(hours=-6)).strftime('%d/%m/%Y %H:%M:%S'),
                'descripcionMsg': descripcion,
                'observaciones': observaciones,
            }, ensure_ascii=False),
        })
        # el PDF vuelve a armar doc_json: el JSON se toma después para que ambos coincidan
        pdf = self._fe_test_pdf()
        nombre = 'TEST-%s' % self.control
        adjuntos = self.env['ir.attachment'].create([
            {'name': nombre + extension, 'raw': contenido, 'res_model': self._name, 'res_id': self.id}
            for extension, contenido in (('.pdf', pdf), ('.json', self._fe_test_json()))])
        # _message_log y no message_post: no notifica a los seguidores ni exige que el usuario tenga correo
        self._message_log(
            body=Markup('<strong>%s</strong><br/>%s') % (
                _('DTE TEST: %s', estado),
                _('Simulación para demostración: no se transmitió a Hacienda y no tiene validez fiscal.')),
            attachment_ids=adjuntos.ids)
        if sin_fecha:
            self.date_confirm = False

    def _fe_test_pdf(self):
        self.ensure_one()
        reporte = 'sv_fe.dte_report_general_dte_ipcomla'
        if self._fe_codigo_dte() == '15':
            reporte = 'sv_fe.dte_report_general_dte_donacion'
        return self.env['ir.actions.report']._render_qweb_pdf(reporte, self.ids)[0]

    def _fe_test_json(self):
        self.ensure_one()
        datos = json.loads(self.doc_json)
        datos['identificacion']['ambiente'] = AMBIENTE_PRUEBAS
        datos['documento'] = None
        datos['selloRecepcion'] = self.dte_test_sello or None
        return json.dumps(datos, indent=4, ensure_ascii=False).encode()


class sv_fe_dte_test(models.TransientModel):
    _name = 'sv_fe.dte_test'
    _description = 'Simular la transmisión de un DTE (demostración)'

    move_id = fields.Many2one('account.move', string="Factura", required=True, ondelete='cascade')
    estado = fields.Selection(DTE_TEST_ESTADOS, string="Estado a simular", required=True, default='PROCESADO')

    def action_simular(self):
        self.ensure_one()
        self.move_id._fe_test_simular(self.estado)
        return {'type': 'ir.actions.act_window_close'}
