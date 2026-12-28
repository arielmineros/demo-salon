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

    def _enviar_plantilla(self, plantilla):
        # Las citas en línea usan su propio correo de confirmación, que puede
        # reunir todos los servicios de una misma visita.
        if plantilla == 'sv_citas.mail_template_cita_confirmada':
            en_linea = self.filtered('agendada_en_linea')
            if not self.env.context.get('sv_cita_web_agendando'):
                for rec in en_linea:
                    rec._sv_web_correo_confirmacion()
            self -= en_linea
        return super()._enviar_plantilla(plantilla)

    def _sv_web_correo_confirmacion(self):
        """Un solo correo al cliente con todas las citas de `self` (una misma visita)."""
        primera = self[:1]
        primera.with_context(
            sv_citas=self, sv_tz=primera._sv_web_tz(),
        )._enviar_plantilla('sv_citas_web.mail_template_cita_agendada')

    def _sv_web_tz(self):
        """Zona horaria para mostrar la cita al cliente."""
        self.ensure_one()
        horario = self.env['sv.cita.horario'].sudo().search(
            [('company_id', '=', self.company_id.id), ('user_ids', 'in', self.user_id.ids)], limit=1)
        return horario.tz or self.env['sv.cita.horario']._sv_tz(self.company_id)

    @api.model
    def _sv_web_agendar(self, tipos, inicio, partner, user=None, telefono=False, notas=False,
                        company=None):
        """Crea las citas pedidas por un cliente desde el sitio web, una por responsable.

        Los servicios van uno tras otro a partir de `inicio`, y los que atiende de
        corrido la misma persona quedan en una sola cita. Vuelve a calcular la
        disponibilidad (el horario pudo ocuparse mientras el cliente llenaba el
        formulario) y asigna el responsable elegido. Si el cliente no eligió, sortea
        entre quienes pueden atender toda la visita o, si nadie puede, reparte los
        servicios entre la menor cantidad de personas.
        """
        company = company or self.env.company
        tipos = tipos.sudo()
        if not tipos or tipos != tipos.exists() or any(
                not tipo.web_publicado or tipo.company_id not in (company, self.env['res.company'])
                for tipo in tipos):
            raise UserError(_('El servicio elegido no está disponible para agendar en línea.'))

        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s, %s)',
                            [_CLAVE_BLOQUEO_RESERVA, company.id])
        dia = inicio.date()
        espacios = self.env['sv.cita.horario']._sv_espacios(
            tipos, dia - timedelta(days=1), dia + timedelta(days=1), user=user, company=company)
        espacio = next((e for lista in espacios.values() for e in lista if e['inicio'] == inicio), None)
        if not espacio:
            raise UserError(_('El horario elegido ya no está disponible. Por favor elija otro.'))
        if espacio['user_ids']:
            asignados = [random.choice(espacio['user_ids'])] * len(tipos)
        else:
            asignados = self._sv_web_repartir(espacio['opciones'])
        tipos = self.env['sv.cita.horario']._sv_ordenar_visita(tipos)

        # Un bloque por cita. No se mezclan servicios que se facturan distinto,
        # porque la política de facturación es de la cita completa.
        bloques = []
        for tipo, user_id in zip(tipos, asignados):
            clave = (user_id, tipo.politica_facturacion)
            if bloques and bloques[-1][0] == clave:
                bloques[-1][1] += tipo
            else:
                bloques.append([clave, tipo])

        citas = self.sudo().browse()
        try:
            for (user_id, _politica), servicios in bloques:
                duracion = sum(servicios.mapped('duracion'))
                vals = {
                    'partner_id': partner.id,
                    'tipo_id': servicios[0].id,
                    'tipo_extra_ids': [Command.set(servicios[1:].ids)],
                    'user_id': user_id,
                    'fecha_inicio': inicio,
                    'duracion': duracion,
                    'company_id': company.id,
                    'agendada_en_linea': True,
                    'asunto': ', '.join(servicios.mapped('name')),
                    'linea_ids': [Command.create(v) for tipo in servicios
                                  for v in self._preparar_lineas_tipo(tipo)],
                }
                if telefono:
                    vals['telefono'] = telefono
                if notas:
                    vals['notas'] = plaintext2html(notas)
                citas += self.sudo().with_company(company).create(vals)
                inicio += timedelta(hours=duracion)
        except ValidationError:
            raise UserError(_('El horario elegido ya no está disponible. Por favor elija otro.'))

        if len(citas) > 1:
            citas.visita = citas[0].name
        for cita in citas:
            responsable = cita.user_id
            cita.message_subscribe(partner_ids=(partner | responsable.partner_id).ids)
            cita._message_log(body=_('Cita agendada en línea por el cliente.'))
            if len(citas) > 1:
                cita._message_log(body=_(
                    'Parte de una misma visita con: %s',
                    ', '.join('%s %s (%s)' % (c.name, c.servicios, c.user_id.name)
                              for c in citas - cita)))
            if company.sv_cita_web_confirmar:
                cita.with_context(sv_cita_web_agendando=True).action_confirmar()
            else:
                cita.with_context(mail_activity_quick_update=True).activity_schedule(
                    'mail.mail_activity_data_todo', user_id=responsable.id,
                    summary=_('Confirmar cita agendada en línea'))
        if company.sv_cita_web_confirmar:
            citas._sv_web_correo_confirmacion()
        return citas

    @api.model
    def _sv_web_repartir(self, opciones):
        """Asigna un responsable a cada servicio, cambiando de persona lo menos posible.

        `opciones` trae, por servicio, los ids de quienes están libres. Entre
        quienes pueden seguir más servicios de corrido, se elige al azar.
        """
        asignados = []
        while len(asignados) < len(opciones):
            comunes = opciones[len(asignados)]
            cuantos = 0
            for libres in opciones[len(asignados):]:
                siguen = [u for u in comunes if u in libres]
                if not siguen:
                    break
                comunes = siguen
                cuantos += 1
            asignados += [random.choice(comunes)] * cuantos
        return asignados

    def _sv_web_puede_cancelar(self):
        """La visita se cancela completa: ninguna de sus citas vigentes puede haber
        empezado ni pasado el límite para cancelar."""
        vigentes = self.filtered(lambda c: c.state not in ('cancelada', 'no_asistio'))
        return bool(vigentes) and all(vigentes.mapped('puede_cancelar_portal'))

    def _sv_web_cancelar(self):
        """Cancelación hecha por el cliente desde el portal, de toda la visita."""
        motivo = self.env.ref('sv_citas.motivo_cliente_cancelo', raise_if_not_found=False)
        citas = self.sudo()._citas_visita()
        if not citas._sv_web_puede_cancelar():
            raise UserError(_('Esta cita ya no se puede cancelar en línea. '
                              'Por favor comuníquese con nosotros.'))
        for rec in citas.filtered(lambda c: c.state not in ('cancelada', 'no_asistio')):
            rec._cancelar(motivo, _('Cancelada por el cliente desde el portal.'))
            rec.with_context(mail_activity_quick_update=True).activity_schedule(
                'mail.mail_activity_data_todo', user_id=rec.user_id.id,
                summary=_('El cliente canceló su cita'))
