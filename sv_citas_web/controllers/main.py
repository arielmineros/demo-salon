# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
from urllib.parse import urlencode

import pytz

from odoo import _, fields, http
from odoo.exceptions import AccessError, MissingError, UserError
from odoo.http import request
from odoo.tools import format_date
from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager

from odoo.addons.sv_citas.models.cita import ESTADOS_LIBRES


def _duracion_txt(horas):
    minutos = int(round((horas or 0.0) * 60))
    h, m = divmod(minutos, 60)
    if h and m:
        return '%s h %s min' % (h, m)
    return '%s h' % h if h else '%s min' % m


class SvCitasWeb(http.Controller):
    """Páginas públicas para que el cliente agende su cita."""

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def _company(self):
        return request.website.company_id.sudo()

    def _tipos(self):
        company = self._company()
        return request.env['sv.cita.tipo'].sudo().search([
            ('web_publicado', '=', True),
            ('company_id', 'in', [company.id, False]),
        ])

    def _tipo(self, tipo_id):
        tipo = self._tipos().filtered(lambda t: t.id == tipo_id)
        if not tipo:
            raise request.not_found()
        return tipo

    def _precio(self, tipo):
        """Precio con impuestos del servicio del tipo, según la lista de precios del cliente."""
        company = self._company()
        product = tipo.product_id.sudo()
        if not company.sv_cita_web_mostrar_precio or not product:
            return None
        partner = request.env.user.partner_id.sudo().with_company(company)
        pricelist = partner.property_product_pricelist
        precio = pricelist._get_product_price(product, 1.0) if pricelist else product.lst_price
        moneda = pricelist.currency_id or company.currency_id
        impuestos = product.taxes_id._filter_taxes_by_company(company)
        precio = impuestos.compute_all(precio, moneda, 1.0, product=product,
                                       partner=partner)['total_included']
        return {'monto': precio, 'moneda': moneda}

    def _hoy(self, tz):
        return datetime.now(pytz.timezone(tz)).date()

    def _responsable(self, tipo, responsable_id):
        if not responsable_id:
            return request.env['res.users']
        responsables = request.env['sv.cita.horario']._sv_responsables(tipo, self._company())
        return responsables.filtered(lambda u: u.id == responsable_id)

    def _valores_tipo(self, tipo):
        return {
            'tipo': tipo,
            'precio': self._precio(tipo),
            'duracion_txt': _duracion_txt(tipo.duracion),
        }

    # ------------------------------------------------------------------
    # Paso 1: servicios
    # ------------------------------------------------------------------
    @http.route(['/citas/agendar'], type='http', auth='public', website=True, sitemap=True)
    def agendar_servicios(self, **kw):
        tipos = self._tipos()
        return request.render('sv_citas_web.agendar_servicios', {
            'servicios': [self._valores_tipo(t) for t in tipos],
        })

    # ------------------------------------------------------------------
    # Paso 2: responsable, día y hora
    # ------------------------------------------------------------------
    def _valores_espacios(self, tipo, responsable_id=0, fecha=None, error=None):
        company = self._company()
        Horario = request.env['sv.cita.horario']
        tz = Horario._sv_tz(company)
        hoy = self._hoy(tz)
        hasta = hoy + timedelta(days=max(company.sv_cita_web_dias, 1))
        responsables = Horario._sv_responsables(tipo, company)
        responsable = self._responsable(tipo, responsable_id)
        espacios = Horario._sv_espacios(tipo, hoy, hasta, user=responsable or None,
                                        company=company)
        dias = sorted(espacios)
        try:
            dia = fields.Date.to_date(fecha) if fecha else (dias[0] if dias else hoy)
        except ValueError:
            dia = dias[0] if dias else hoy
        if dia not in espacios and dias:
            dia = dias[0]
        valores = self._valores_tipo(tipo)
        valores.update({
            'responsables': responsables,
            'responsable': responsable,
            'responsable_id': responsable.id or 0,
            'dias': [{'fecha': d, 'texto': format_date(request.env, d, date_format='EEE d MMM'),
                      'valor': fields.Date.to_string(d)} for d in dias],
            'dia': dia,
            'dia_texto': format_date(request.env, dia, date_format='EEEE d MMMM'),
            'espacios': [{
                'hora': e['hora'],
                'url': '/citas/agendar/%s/confirmar?%s' % (tipo.id, urlencode({
                    'inicio': fields.Datetime.to_string(e['inicio']),
                    'responsable': responsable.id or 0,
                })),
            } for e in espacios.get(dia, [])],
            'error': error,
        })
        return valores

    @http.route(['/citas/agendar/<int:tipo_id>'], type='http', auth='public', website=True,
                sitemap=False)
    def agendar_horario(self, tipo_id, responsable=0, fecha=None, **kw):
        tipo = self._tipo(tipo_id)
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        return request.render('sv_citas_web.agendar_horario',
                              self._valores_espacios(tipo, responsable_id, fecha))

    # ------------------------------------------------------------------
    # Paso 3: confirmar (requiere iniciar sesión) y guardar
    # ------------------------------------------------------------------
    def _leer_inicio(self, inicio):
        try:
            return fields.Datetime.to_datetime(inicio)
        except (ValueError, TypeError):
            return None

    @http.route(['/citas/agendar/<int:tipo_id>/confirmar'], type='http', auth='user',
                website=True, sitemap=False)
    def agendar_confirmar(self, tipo_id, inicio=None, responsable=0, **kw):
        tipo = self._tipo(tipo_id)
        inicio_dt = self._leer_inicio(inicio)
        if not inicio_dt:
            return request.redirect('/citas/agendar/%s' % tipo.id)
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        tz = request.env['sv.cita.horario']._sv_tz(self._company())
        local = pytz.utc.localize(inicio_dt).astimezone(pytz.timezone(tz))
        partner = request.env.user.partner_id
        valores = self._valores_tipo(tipo)
        valores.update({
            'inicio': fields.Datetime.to_string(inicio_dt),
            'fecha_texto': format_date(request.env, local.date(), date_format='EEEE d MMMM y'),
            'hora_texto': local.strftime('%H:%M'),
            'responsable': self._responsable(tipo, responsable_id),
            'responsable_id': responsable_id,
            'telefono': partner.phone or partner.mobile or '',
            'partner': partner,
        })
        return request.render('sv_citas_web.agendar_confirmar', valores)

    @http.route(['/citas/agendar/<int:tipo_id>/guardar'], type='http', auth='user',
                website=True, methods=['POST'], sitemap=False)
    def agendar_guardar(self, tipo_id, inicio=None, responsable=0, telefono=None, notas=None,
                        **kw):
        tipo = self._tipo(tipo_id)
        inicio_dt = self._leer_inicio(inicio)
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        error = None
        if not inicio_dt:
            error = _('Elija un horario.')
        else:
            try:
                cita = request.env['sv.cita']._sv_web_agendar(
                    tipo, inicio_dt, request.env.user.partner_id,
                    user=self._responsable(tipo, responsable_id) or None,
                    telefono=(telefono or '').strip()[:64],
                    notas=(notas or '').strip()[:2000],
                    company=self._company())
            except UserError as e:
                error = str(e)
            else:
                return request.redirect('/my/citas/%s?agendada=1' % cita.id)
        return request.render('sv_citas_web.agendar_horario',
                              self._valores_espacios(tipo, responsable_id, error=error))


class SvCitasPortal(CustomerPortal):
    """Sección "Mis citas" del portal del cliente."""

    def _sv_citas_dominio(self):
        partner = request.env.user.partner_id.commercial_partner_id
        return [('partner_id', 'child_of', partner.id)]

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'sv_cita_count' in counters:
            Cita = request.env['sv.cita']
            values['sv_cita_count'] = Cita.search_count(self._sv_citas_dominio()) \
                if Cita.has_access('read') else 0
        return values

    @http.route(['/my/citas', '/my/citas/page/<int:page>'], type='http', auth='user',
                website=True)
    def portal_mis_citas(self, page=1, filterby='proximas', **kw):
        Cita = request.env['sv.cita']
        filtros = {
            'proximas': {'label': _('Próximas'), 'domain': [
                ('fecha_inicio', '>=', fields.Datetime.now() - timedelta(hours=12)),
                ('state', 'not in', ESTADOS_LIBRES + ('realizada',))]},
            'todas': {'label': _('Todas'), 'domain': []},
        }
        if filterby not in filtros:
            filterby = 'proximas'
        dominio = self._sv_citas_dominio() + filtros[filterby]['domain']
        orden = 'fecha_inicio asc' if filterby == 'proximas' else 'fecha_inicio desc'
        total = Cita.search_count(dominio) if Cita.has_access('read') else 0
        pager = portal_pager(url='/my/citas', url_args={'filterby': filterby}, total=total,
                             page=page, step=self._items_per_page)
        citas = Cita.search(dominio, order=orden, limit=self._items_per_page,
                            offset=pager['offset']) if total else Cita
        values = self._prepare_portal_layout_values()
        values.update({
            'citas': citas.sudo(),
            'page_name': 'sv_citas',
            'pager': pager,
            'default_url': '/my/citas',
            'searchbar_filters': filtros,
            'filterby': filterby,
            'tz': request.env['sv.cita.horario']._sv_tz(),
        })
        return request.render('sv_citas_web.portal_mis_citas', values)

    @http.route(['/my/citas/<int:cita_id>'], type='http', auth='public', website=True)
    def portal_cita(self, cita_id, access_token=None, **kw):
        try:
            cita = self._document_check_access('sv.cita', cita_id, access_token=access_token)
        except (AccessError, MissingError):
            return request.redirect('/my')
        values = {
            'cita': cita,
            'page_name': 'sv_cita',
            'tz': cita._sv_web_tz(),
            'duracion_txt': _duracion_txt(cita.duracion),
            'agendada': kw.get('agendada'),
            'cancelada': kw.get('cancelada'),
            'error': kw.get('error'),
        }
        values = self._get_page_view_values(cita, access_token, values, 'my_sv_citas_history',
                                            False, **kw)
        return request.render('sv_citas_web.portal_cita', values)

    @http.route(['/my/citas/<int:cita_id>/cancelar'], type='http', auth='public', website=True,
                methods=['POST'])
    def portal_cita_cancelar(self, cita_id, access_token=None, **kw):
        try:
            cita = self._document_check_access('sv.cita', cita_id, access_token=access_token)
        except (AccessError, MissingError):
            return request.redirect('/my')
        token = '&access_token=%s' % access_token if access_token else ''
        try:
            cita._sv_web_cancelar()
        except UserError:
            return request.redirect('/my/citas/%s?error=cancelar%s' % (cita.id, token))
        return request.redirect('/my/citas/%s?cancelada=1%s' % (cita.id, token))
