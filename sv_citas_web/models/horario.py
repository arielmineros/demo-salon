# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.addons.base.models.res_partner import _tz_get

from odoo.addons.sv_citas.models.cita import ESTADOS_LIBRES

DIAS = [
    ('0', 'Lunes'),
    ('1', 'Martes'),
    ('2', 'Miércoles'),
    ('3', 'Jueves'),
    ('4', 'Viernes'),
    ('5', 'Sábado'),
    ('6', 'Domingo'),
]


class SvCitaHorario(models.Model):
    _name = 'sv.cita.horario'
    _description = 'Horario de atención para citas en línea'
    _order = 'name'

    def _default_lineas(self):
        lineas = []
        for dia in ('0', '1', '2', '3', '4'):
            lineas += [(0, 0, {'dia': dia, 'hora_desde': 8.0, 'hora_hasta': 12.0}),
                       (0, 0, {'dia': dia, 'hora_desde': 13.0, 'hora_hasta': 17.0})]
        lineas.append((0, 0, {'dia': '5', 'hora_desde': 8.0, 'hora_hasta': 12.0}))
        return lineas

    name = fields.Char(string='Nombre', required=True)
    active = fields.Boolean(string='Activo', default=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True,
                                 default=lambda self: self.env.company)
    tz = fields.Selection(_tz_get, string='Zona horaria', required=True,
                          default=lambda self: self.env.user.tz or 'America/El_Salvador',
                          help='Zona horaria en la que se interpretan las horas del horario.')
    user_ids = fields.Many2many('res.users', 'sv_cita_horario_user_rel', 'horario_id', 'user_id',
                                string='Responsables', domain=[('share', '=', False)],
                                help='Personas que atienden en este horario y que los clientes '
                                     'pueden elegir al agendar en línea.')
    linea_ids = fields.One2many('sv.cita.horario.linea', 'horario_id', string='Horas de atención',
                                copy=True, default=_default_lineas)

    # ------------------------------------------------------------------
    # Disponibilidad
    # ------------------------------------------------------------------
    @api.model
    def _sv_tz(self, company=None):
        """Zona horaria del negocio: la del primer horario activo de la compañía."""
        company = company or self.env.company
        horario = self.sudo().search([('company_id', '=', company.id)], limit=1)
        return horario.tz or company.partner_id.tz or self.env.user.tz or 'UTC'

    @api.model
    def _sv_responsables(self, tipo, company=None):
        """Responsables que pueden atender el tipo de cita en línea."""
        company = company or self.env.company
        horarios = self.sudo().search([('company_id', '=', company.id)])
        usuarios = horarios.user_ids.filtered(lambda u: u.active and not u.share)
        if tipo.web_user_ids:
            usuarios &= tipo.web_user_ids
        return usuarios.sorted('name')

    @api.model
    def _sv_espacios(self, tipo, fecha_desde, fecha_hasta, user=None, company=None):
        """Horarios libres para agendar `tipo` entre dos fechas locales (incluidas).

        Devuelve {fecha_local: [{'inicio': datetime UTC, 'hora': 'HH:MM',
        'user_ids': [ids]}]} ordenado por hora. Un espacio es válido si cabe
        completo dentro del horario de atención, no se cruza con otra cita del
        responsable ni con un bloqueo, y respeta la anticipación mínima.
        """
        company = company or self.env.company
        horarios = self.sudo().search([('company_id', '=', company.id)])
        candidatos = self._sv_responsables(tipo, company)
        if user:
            candidatos &= user
        resultado = defaultdict(dict)
        if not candidatos or not tipo.duracion or tipo.duracion <= 0:
            return {}

        duracion = timedelta(hours=tipo.duracion)
        paso = timedelta(minutes=max(company.sv_cita_web_intervalo or 30, 5))
        minimo = fields.Datetime.now() + timedelta(hours=company.sv_cita_web_horas_minimas or 0.0)

        # Rango amplio en UTC para cubrir cualquier zona horaria.
        rango_ini = datetime.combine(fecha_desde, time.min) - timedelta(days=1)
        rango_fin = datetime.combine(fecha_hasta, time.max) + timedelta(days=1)
        ocupado = defaultdict(list)
        citas = self.env['sv.cita'].sudo().search([
            ('user_id', 'in', candidatos.ids),
            ('state', 'not in', ESTADOS_LIBRES),
            ('fecha_inicio', '<', rango_fin),
            ('fecha_fin', '>', rango_ini),
        ])
        for cita in citas:
            ocupado[cita.user_id.id].append((cita.fecha_inicio, cita.fecha_fin))
        bloqueos = self.env['sv.cita.bloqueo'].sudo().search([
            ('company_id', '=', company.id),
            ('fecha_inicio', '<', rango_fin),
            ('fecha_fin', '>', rango_ini),
            '|', ('user_id', '=', False), ('user_id', 'in', candidatos.ids),
        ])
        generales = [(b.fecha_inicio, b.fecha_fin) for b in bloqueos if not b.user_id]
        for bloqueo in bloqueos.filtered('user_id'):
            ocupado[bloqueo.user_id.id].append((bloqueo.fecha_inicio, bloqueo.fecha_fin))

        def libre(user_id, ini, fin):
            for b_ini, b_fin in ocupado[user_id] + generales:
                if ini < b_fin and fin > b_ini:
                    return False
            return True

        for horario in horarios:
            usuarios = horario.user_ids & candidatos
            if not usuarios:
                continue
            zona = pytz.timezone(horario.tz or 'UTC')
            dia = fecha_desde
            while dia <= fecha_hasta:
                for linea in horario.linea_ids.filtered(lambda l: l.dia == str(dia.weekday())):
                    base = datetime.combine(dia, time.min)
                    ini = zona.localize(base + timedelta(hours=linea.hora_desde)).astimezone(pytz.utc).replace(tzinfo=None)
                    fin = zona.localize(base + timedelta(hours=linea.hora_hasta)).astimezone(pytz.utc).replace(tzinfo=None)
                    t = ini
                    while t + duracion <= fin:
                        if t >= minimo:
                            libres = [u.id for u in usuarios if libre(u.id, t, t + duracion)]
                            if libres:
                                espacio = resultado[dia].setdefault(t, {
                                    'inicio': t,
                                    'hora': pytz.utc.localize(t).astimezone(zona).strftime('%H:%M'),
                                    'user_ids': [],
                                })
                                espacio['user_ids'] += [u for u in libres if u not in espacio['user_ids']]
                        t += paso
                dia += timedelta(days=1)
        return {dia: [esp[k] for k in sorted(esp)] for dia, esp in resultado.items()}


class SvCitaHorarioLinea(models.Model):
    _name = 'sv.cita.horario.linea'
    _description = 'Horas de atención'
    _order = 'dia, hora_desde'

    horario_id = fields.Many2one('sv.cita.horario', string='Horario', required=True,
                                 ondelete='cascade', index=True)
    dia = fields.Selection(DIAS, string='Día', required=True, default='0')
    hora_desde = fields.Float(string='Desde', required=True, default=8.0)
    hora_hasta = fields.Float(string='Hasta', required=True, default=17.0)

    @api.constrains('hora_desde', 'hora_hasta')
    def _check_horas(self):
        for linea in self:
            if not (0 <= linea.hora_desde < linea.hora_hasta <= 24):
                raise ValidationError(_('Las horas de atención deben estar entre 00:00 y 24:00 '
                                        'y la hora final debe ser mayor que la inicial.'))


class SvCitaBloqueo(models.Model):
    _name = 'sv.cita.bloqueo'
    _description = 'Bloqueo de agenda'
    _order = 'fecha_inicio desc'

    name = fields.Char(string='Motivo', required=True)
    user_id = fields.Many2one('res.users', string='Responsable', domain=[('share', '=', False)],
                              help='Déjelo vacío para bloquear la agenda de todos (p. ej. feriado).')
    fecha_inicio = fields.Datetime(string='Desde', required=True)
    fecha_fin = fields.Datetime(string='Hasta', required=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True,
                                 default=lambda self: self.env.company)

    @api.constrains('fecha_inicio', 'fecha_fin')
    def _check_fechas(self):
        for bloqueo in self:
            if bloqueo.fecha_fin <= bloqueo.fecha_inicio:
                raise ValidationError(_('La fecha final del bloqueo debe ser posterior a la inicial.'))
