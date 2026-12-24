# -*- coding: utf-8 -*-
import random
from datetime import timedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import plaintext2html

# Clave para serializar las reservas en línea de una misma compañía y evitar
# que dos clientes tomen el mismo horario al mismo tiempo.
_CLAVE_BLOQUEO_RESERVA = 74220


class SvCita(models.Model):
    _name = 'sv.cita'
    _inherit = ['sv.cita', 'portal.mixin']

    agendada_en_linea = fields.Boolean(string='Agendada en línea', readonly=True, copy=False,
                                       tracking=True)
    puede_cancelar_portal = fields.Boolean(compute='_compute_puede_cancelar_portal')

    def _compute_access_url(self):
        super()._compute_access_url()
        for rec in self:
            rec.access_url = '/my/citas/%s' % rec.id

    @api.depends('state', 'fecha_inicio', 'company_id')
    def _compute_puede_cancelar_portal(self):
        ahora = fields.Datetime.now()
        for rec in self:
            company = rec.company_id.sudo()
            limite = rec.fecha_inicio - timedelta(hours=company.sv_cita_web_horas_cancelacion or 0.0) \
                if rec.fecha_inicio else ahora
            rec.puede_cancelar_portal = (
                company.sv_cita_web_permitir_cancelar
                and rec.state in ('borrador', 'confirmada')
                and ahora <= limite)

    def action_confirmar(self):
        res = super().action_confirmar()
        # El cliente que agendó en línea espera la confirmación por correo aunque
        # el envío automático esté desactivado para las demás citas.
        self.filtered(
            lambda r: r.agendada_en_linea and not r.company_id.sv_cita_correo_confirmacion
        )._enviar_plantilla('sv_citas.mail_template_cita_confirmada')
        return res

    def _sv_web_tz(self):
        """Zona horaria para mostrar la cita al cliente."""
        self.ensure_one()
        horario = self.env['sv.cita.horario'].sudo().search(
            [('company_id', '=', self.company_id.id), ('user_ids', 'in', self.user_id.ids)], limit=1)
        return horario.tz or self.env['sv.cita.horario']._sv_tz(self.company_id)

    @api.model
    def _sv_web_agendar(self, tipo, inicio, partner, user=None, telefono=False, notas=False,
                        company=None):
        """Crea una cita pedida por un cliente desde el sitio web.

        Vuelve a calcular la disponibilidad (el horario pudo ocuparse mientras
        el cliente llenaba el formulario) y asigna el responsable elegido o, si
        el cliente no eligió, uno al azar entre los que estén libres.
        """
        company = company or self.env.company
        tipo = tipo.sudo()
        if not tipo.exists() or not tipo.web_publicado or tipo.company_id not in (company, self.env['res.company']):
            raise UserError(_('El servicio elegido no está disponible para agendar en línea.'))

        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s, %s)',
                            [_CLAVE_BLOQUEO_RESERVA, company.id])
        Horario = self.env['sv.cita.horario']
        dia = inicio.date()
        espacios = Horario._sv_espacios(tipo, dia - timedelta(days=1), dia + timedelta(days=1),
                                        user=user, company=company)
        candidatos = []
        for lista in espacios.values():
            for espacio in lista:
                if espacio['inicio'] == inicio:
                    candidatos = espacio['user_ids']
        if not candidatos:
            raise UserError(_('El horario elegido ya no está disponible. Por favor elija otro.'))

        responsable = self.env['res.users'].browse(random.choice(candidatos))
        vals = {
            'partner_id': partner.id,
            'tipo_id': tipo.id,
            'user_id': responsable.id,
            'fecha_inicio': inicio,
            'duracion': tipo.duracion,
            'company_id': company.id,
            'agendada_en_linea': True,
            'asunto': tipo.name,
            'linea_ids': [Command.create(v) for v in self._preparar_lineas_tipo(tipo)],
        }
        if telefono:
            vals['telefono'] = telefono
        if notas:
            vals['notas'] = plaintext2html(notas)
        try:
            cita = self.sudo().with_company(company).create(vals)
        except ValidationError:
            raise UserError(_('El horario elegido ya no está disponible. Por favor elija otro.'))

        cita.message_subscribe(partner_ids=(partner | responsable.partner_id).ids)
        cita._message_log(body=_('Cita agendada en línea por el cliente.'))
        if company.sv_cita_web_confirmar:
            cita.action_confirmar()
        else:
            cita.with_context(mail_activity_quick_update=True).activity_schedule(
                'mail.mail_activity_data_todo', user_id=responsable.id,
                summary=_('Confirmar cita agendada en línea'))
        return cita

    def _sv_web_cancelar(self):
        """Cancelación hecha por el cliente desde el portal."""
        motivo = self.env.ref('sv_citas.motivo_cliente_cancelo', raise_if_not_found=False)
        for rec in self.sudo():
            if not rec.puede_cancelar_portal:
                raise UserError(_('Esta cita ya no se puede cancelar en línea. '
                                  'Por favor comuníquese con nosotros.'))
            rec._cancelar(motivo, _('Cancelada por el cliente desde el portal.'))
            rec.with_context(mail_activity_quick_update=True).activity_schedule(
                'mail.mail_activity_data_todo', user_id=rec.user_id.id,
                summary=_('El cliente canceló su cita'))
