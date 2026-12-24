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
        return {'monto': precio, 'moneda': moneda, 'desde': tipo.web_precio_desde}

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

    def _grupos(self):
        """Servicios publicados agrupados por categoría, en el orden en que se muestran.

        Los que no tienen categoría van al final en "Otros servicios" (id 0).
        """
        tipos = self._tipos()
        categorias = tipos.categoria_id.filtered('active').sorted()
        grupos = [{
            'id': c.id,
            'nombre': c.name,
            'descripcion': c.descripcion,
            'icono': c.icono,
            'imagen': c.imagen,
            'tipos': tipos.filtered(lambda t: t.categoria_id == c),
        } for c in categorias]
        resto = tipos.filtered(lambda t: t.categoria_id not in categorias)
        if resto:
            grupos.append({
                'id': 0,
                'nombre': _('Otros servicios') if grupos else _('Servicios'),
                'descripcion': False,
                'icono': 'fa-star-o',
                'imagen': False,
                'tipos': resto,
            })
        return grupos

    def _valores_pasos(self, paso, tipo=None, responsable_id=0, fecha=None):
        """Ruta de pasos del encabezado y enlace para volver al anterior."""
        grupos = self._grupos()
        pasos = []
        url_servicios = '/citas/agendar'
        if len(grupos) > 1:
            pasos.append(('categoria', _('Categoría'), '/citas/agendar'))
            if tipo:
                grupo = next((g for g in grupos if tipo in g['tipos']), grupos[0])
                url_servicios = '/citas/agendar/categoria/%s' % grupo['id']
        pasos.append(('servicio', _('Servicio'), url_servicios))
        url_tipo = '/citas/agendar/%s' % tipo.id if tipo else ''
        # Con un solo profesional no hay nada que elegir: se omite ese paso.
        if not tipo or len(request.env['sv.cita.horario']._sv_responsables(
                tipo, self._company())) > 1:
            pasos.append(('profesional', _('Profesional'), url_tipo))
        url_horario = '%s/horario?responsable=%s' % (url_tipo, responsable_id)
        if fecha:
            url_horario += '&fecha=%s' % fecha
        pasos.append(('horario', _('Fecha y hora'), url_horario))
        pasos.append(('confirmar', _('Confirmar'), ''))
        actual = [p[0] for p in pasos].index(paso)
        return {
            'pasos': [{
                'texto': texto,
                'url': url if i < actual else False,
                'actual': i == actual,
            } for i, (_clave, texto, url) in enumerate(pasos)],
            'volver': pasos[actual - 1][2] if actual else False,
            'empresa': self._company(),
        }

    # ------------------------------------------------------------------
    # Pasos 1 y 2: categoría y servicio
    # ------------------------------------------------------------------
    def _render_servicios(self, grupos, grupo):
        valores = self._valores_pasos('servicio')
        valores.update({
            'grupos': grupos,
            'grupo': grupo,
            'servicios': [self._valores_tipo(t) for t in grupo['tipos']] if grupo else [],
        })
        return request.render('sv_citas_web.agendar_servicios', valores)

    @http.route(['/citas/agendar'], type='http', auth='public', website=True, sitemap=True)
    def agendar_categorias(self, **kw):
        grupos = self._grupos()
        if len(grupos) <= 1:
            return self._render_servicios(grupos, grupos[0] if grupos else None)
        valores = self._valores_pasos('categoria')
        valores['grupos'] = grupos
        return request.render('sv_citas_web.agendar_categorias', valores)

    @http.route(['/citas/agendar/categoria/<int:categoria_id>'], type='http', auth='public',
                website=True, sitemap=False)
    def agendar_servicios(self, categoria_id, **kw):
        grupos = self._grupos()
        grupo = next((g for g in grupos if g['id'] == categoria_id), None)
        if not grupo:
            return request.redirect('/citas/agendar')
        return self._render_servicios(grupos, grupo)

    # ------------------------------------------------------------------
    # Paso 3: profesional
    # ------------------------------------------------------------------
    @http.route(['/citas/agendar/<int:tipo_id>'], type='http', auth='public', website=True,
                sitemap=False)
    def agendar_profesional(self, tipo_id, **kw):
        tipo = self._tipo(tipo_id)
        responsables = request.env['sv.cita.horario']._sv_responsables(tipo, self._company())
        if len(responsables) <= 1:
            return request.redirect('/citas/agendar/%s/horario' % tipo.id)
        valores = self._valores_tipo(tipo)
        valores.update(self._valores_pasos('profesional', tipo))
        valores['responsables'] = responsables
        return request.render('sv_citas_web.agendar_profesional', valores)

    # ------------------------------------------------------------------
    # Paso 4: día y hora
    # ------------------------------------------------------------------
    def _valores_espacios(self, tipo, responsable_id=0, fecha=None, error=None):
        company = self._company()
        Horario = request.env['sv.cita.horario']
        hoy = self._hoy(Horario._sv_tz(company))
        hasta = hoy + timedelta(days=max(company.sv_cita_web_dias, 1))
        responsable = self._responsable(tipo, responsable_id)
        espacios = Horario._sv_espacios(tipo, hoy, hasta, user=responsable or None,
                                        company=company)
        disponibles = sorted(espacios)
        try:
            dia = fields.Date.to_date(fecha) if fecha else None
        except ValueError:
            dia = None
        if dia not in espacios:
            dia = disponibles[0] if disponibles else hoy

        # Todos los días del rango, para que se vea cuáles no tienen espacio.
        dias = []
        if disponibles:
            for n in range((disponibles[-1] - hoy).days + 1):
                d = hoy + timedelta(days=n)
                dias.append({
                    'semana': format_date(request.env, d, date_format='EEE'),
                    'numero': d.day,
                    'mes': format_date(request.env, d, date_format='MMM'),
                    'texto': format_date(request.env, d, date_format="EEEE d 'de' MMMM"),
                    'valor': fields.Date.to_string(d),
                    'libre': d in espacios,
                    'elegido': d == dia,
                })

        turnos = [(_('Mañana'), []), (_('Tarde'), []), (_('Noche'), [])]
        for e in espacios.get(dia, []):
            hora = int(e['hora'][:2])
            turnos[0 if hora < 12 else 1 if hora < 18 else 2][1].append({
                'hora': e['hora'],
                'url': '/citas/agendar/%s/confirmar?%s' % (tipo.id, urlencode({
                    'inicio': fields.Datetime.to_string(e['inicio']),
                    'responsable': responsable.id or 0,
                })),
            })

        valores = self._valores_tipo(tipo)
        valores.update(self._valores_pasos('horario', tipo, responsable.id or 0))
        valores.update({
            'responsables': Horario._sv_responsables(tipo, company),
            'responsable': responsable,
            'responsable_id': responsable.id or 0,
            'mostrar_responsable': True,
            'dias': dias,
            'dia_texto': format_date(request.env, dia, date_format="EEEE d 'de' MMMM"),
            'turnos': [{'nombre': n, 'espacios': esp} for n, esp in turnos if esp],
            'error': error,
        })
        return valores

    @http.route(['/citas/agendar/<int:tipo_id>/horario'], type='http', auth='public',
                website=True, sitemap=False)
    def agendar_horario(self, tipo_id, responsable=0, fecha=None, **kw):
        tipo = self._tipo(tipo_id)
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        return request.render('sv_citas_web.agendar_horario',
                              self._valores_espacios(tipo, responsable_id, fecha))

    # ------------------------------------------------------------------
    # Paso 5: confirmar (requiere iniciar sesión) y guardar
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
            return request.redirect('/citas/agendar/%s/horario' % tipo.id)
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        tz = request.env['sv.cita.horario']._sv_tz(self._company())
        local = pytz.utc.localize(inicio_dt).astimezone(pytz.timezone(tz))
        partner = request.env.user.partner_id
        company = self._company()
        valores = self._valores_tipo(tipo)
        valores.update(self._valores_pasos('confirmar', tipo, responsable_id, local.date()))
        valores.update({
            'inicio': fields.Datetime.to_string(inicio_dt),
            'fecha_texto': format_date(request.env, local.date(), date_format="EEEE d 'de' MMMM 'de' y"),
            'hora_texto': '%s – %s' % (
                local.strftime('%H:%M'),
                (local + timedelta(hours=tipo.duracion)).strftime('%H:%M')),
            'responsable': self._responsable(tipo, responsable_id),
            'responsable_id': responsable_id,
            'mostrar_responsable': True,
            'puede_cancelar': company.sv_cita_web_permitir_cancelar,
            'cancelar_txt': _duracion_txt(company.sv_cita_web_horas_cancelacion),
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
        error = fecha = None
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
                tz = pytz.timezone(request.env['sv.cita.horario']._sv_tz(self._company()))
                fecha = pytz.utc.localize(inicio_dt).astimezone(tz).date()
            else:
                return request.redirect('/my/citas/%s?agendada=1' % cita.id)
        return request.render('sv_citas_web.agendar_horario',
                              self._valores_espacios(tipo, responsable_id, fecha, error))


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
