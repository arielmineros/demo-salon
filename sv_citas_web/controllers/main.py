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

# Servicios que se pueden agendar en una misma visita.
MAX_SERVICIOS = 6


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

    def _seleccion(self, seleccion):
        """Servicios elegidos, en orden, a partir de sus ids separados por guiones ("4-19").

        Los que no existen o ya no están publicados se ignoran.
        """
        ids = [int(x) for x in (seleccion or '').split('-') if x.isdecimal() and len(x) < 10]
        disponibles = set(self._tipos().ids)
        ids = [i for i in dict.fromkeys(ids) if i in disponibles]
        return request.env['sv.cita.tipo'].sudo().browse(ids[:MAX_SERVICIOS])

    def _seleccion_o_404(self, seleccion):
        """Como `_seleccion`, pero sin ignorar nada: o están todos los servicios, o 404."""
        tipos = self._seleccion(seleccion)
        if not tipos or self._clave(tipos) != seleccion:
            raise request.not_found()
        return tipos

    def _clave(self, tipos):
        return '-'.join(str(i) for i in tipos.ids)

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

    def _responsable(self, tipos, responsable_id):
        if not responsable_id:
            return request.env['res.users']
        responsables = request.env['sv.cita.horario']._sv_responsables(tipos, self._company())
        return responsables.filtered(lambda u: u.id == responsable_id)

    def _responsables_a_elegir(self, tipos):
        """Profesionales entre los que el cliente puede elegir; vacío si no hay qué elegir.

        Solo se ofrecen quienes pueden atender todos los servicios elegidos.
        """
        Horario = request.env['sv.cita.horario']
        company = self._company()
        equipo = request.env['res.users'].union(
            *(Horario._sv_responsables(tipo, company) for tipo in tipos))
        return Horario._sv_responsables(tipos, company) if len(equipo) > 1 else equipo.browse()

    def _valores_tipo(self, tipo):
        return {
            'tipo': tipo,
            'precio': self._precio(tipo),
            'duracion_txt': _duracion_txt(tipo.duracion),
        }

    def _valores_seleccion(self, tipos, url='/citas/agendar?servicios=%s'):
        """Servicios elegidos con su total, para el resumen.

        `url` es la página que se abre al quitar un servicio, con %s en el lugar de
        los que quedan. Si no queda ninguno, los pasos posteriores vuelven al inicio.
        """
        Horario = request.env['sv.cita.horario']
        elegidos = []
        for tipo in tipos:
            equipo = Horario._sv_responsables(tipo, self._company())
            # Si solo una persona hace el servicio, ya se sabe quién atenderá.
            elegidos.append({**self._valores_tipo(tipo),
                             'unico': equipo if len(equipo) == 1 else equipo.browse(),
                             'url_quitar': url % self._clave(tipos - tipo)
                             if len(tipos) > 1 or '?servicios=' in url else '/citas/agendar'})
        precios = [e['precio'] for e in elegidos if e['precio']]
        return {
            'tipos': tipos,
            'seleccion': self._clave(tipos),
            'elegidos': elegidos,
            'duracion_total': _duracion_txt(sum(tipos.mapped('duracion'))),
            'total': {
                'monto': sum(p['monto'] for p in precios),
                'moneda': precios[0]['moneda'],
                'desde': any(p['desde'] for p in precios),
            } if precios else None,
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

    def _valores_pasos(self, paso, tipos=None, responsable_id=0, fecha=None):
        """Ruta de pasos del encabezado y enlace para volver al anterior."""
        grupos = self._grupos()
        clave = self._clave(tipos) if tipos else ''
        elegidos = '?servicios=%s' % clave if tipos else ''
        pasos = []
        url_servicios = '/citas/agendar' + elegidos
        if len(grupos) > 1:
            pasos.append(('categoria', _('Categoría'), '/citas/agendar' + elegidos))
            if tipos:
                grupo = next((g for g in grupos if tipos[-1] in g['tipos']), grupos[0])
                url_servicios = '/citas/agendar/categoria/%s%s' % (grupo['id'], elegidos)
        pasos.append(('servicio', _('Servicios'), url_servicios))
        url_tipo = '/citas/agendar/%s' % clave
        # Si no hay entre quiénes elegir, se omite ese paso.
        if not tipos or self._responsables_a_elegir(tipos):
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
    def _render_servicios(self, grupos, grupo, tipos):
        url = '/citas/agendar/categoria/%s?servicios=%%s' % grupo['id'] if grupo else '/citas/agendar?servicios=%s'
        valores = self._valores_seleccion(tipos, url)
        valores.update(self._valores_pasos('servicio', tipos))
        servicios = []
        for tipo in (grupo['tipos'] if grupo else []):
            elegido = tipo in tipos
            nueva = tipos - tipo if elegido else tipos + tipo
            servicios.append({
                **self._valores_tipo(tipo),
                'elegido': elegido,
                'lleno': not elegido and len(tipos) >= MAX_SERVICIOS,
                'url': '/citas/agendar/categoria/%s?servicios=%s#servicio-%s' % (
                    grupo['id'], self._clave(nueva), tipo.id),
            })
        valores.update({'grupos': grupos, 'grupo': grupo, 'servicios': servicios})
        return request.render('sv_citas_web.agendar_servicios', valores)

    @http.route(['/citas/agendar'], type='http', auth='public', website=True, sitemap=True)
    def agendar_categorias(self, servicios=None, **kw):
        grupos = self._grupos()
        tipos = self._seleccion(servicios)
        if len(grupos) <= 1:
            return self._render_servicios(grupos, grupos[0] if grupos else None, tipos)
        valores = self._valores_seleccion(tipos)
        valores.update(self._valores_pasos('categoria', tipos))
        valores['grupos'] = grupos
        return request.render('sv_citas_web.agendar_categorias', valores)

    @http.route(['/citas/agendar/categoria/<int:categoria_id>'], type='http', auth='public',
                website=True, sitemap=False)
    def agendar_servicios(self, categoria_id, servicios=None, **kw):
        grupos = self._grupos()
        grupo = next((g for g in grupos if g['id'] == categoria_id), None)
        if not grupo:
            return request.redirect('/citas/agendar')
        return self._render_servicios(grupos, grupo, self._seleccion(servicios))

    # ------------------------------------------------------------------
    # Paso 3: profesional
    # ------------------------------------------------------------------
    @http.route(['/citas/agendar/<string:seleccion>'], type='http', auth='public', website=True,
                sitemap=False)
    def agendar_profesional(self, seleccion, **kw):
        tipos = self._seleccion_o_404(seleccion)
        responsables = self._responsables_a_elegir(tipos)
        if not responsables:
            return request.redirect('/citas/agendar/%s/horario' % self._clave(tipos))
        valores = self._valores_seleccion(tipos, '/citas/agendar/%s')
        valores.update(self._valores_pasos('profesional', tipos))
        valores['responsables'] = responsables
        return request.render('sv_citas_web.agendar_profesional', valores)

    # ------------------------------------------------------------------
    # Paso 4: día y hora
    # ------------------------------------------------------------------
    def _valores_espacios(self, tipos, responsable_id=0, fecha=None, error=None):
        company = self._company()
        Horario = request.env['sv.cita.horario']
        hoy = self._hoy(Horario._sv_tz(company))
        hasta = hoy + timedelta(days=max(company.sv_cita_web_dias, 1))
        responsable = self._responsable(tipos, responsable_id)
        espacios = Horario._sv_espacios(tipos, hoy, hasta, user=responsable or None,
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
                'url': '/citas/agendar/%s/confirmar?%s' % (self._clave(tipos), urlencode({
                    'inicio': fields.Datetime.to_string(e['inicio']),
                    'responsable': responsable.id or 0,
                })),
            })

        valores = self._valores_seleccion(
            tipos, '/citas/agendar/%%s/horario?responsable=%s&fecha=%s' % (responsable.id or 0, dia))
        valores.update(self._valores_pasos('horario', tipos, responsable.id or 0))
        valores.update({
            'responsables': self._responsables_a_elegir(tipos),
            'responsable': responsable,
            'responsable_id': responsable.id or 0,
            'mostrar_responsable': True,
            'dias': dias,
            'dia_texto': format_date(request.env, dia, date_format="EEEE d 'de' MMMM"),
            'turnos': [{'nombre': n, 'espacios': esp} for n, esp in turnos if esp],
            'error': error,
        })
        return valores

    @http.route(['/citas/agendar/<string:seleccion>/horario'], type='http', auth='public',
                website=True, sitemap=False)
    def agendar_horario(self, seleccion, responsable=0, fecha=None, **kw):
        tipos = self._seleccion_o_404(seleccion)
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        return request.render('sv_citas_web.agendar_horario',
                              self._valores_espacios(tipos, responsable_id, fecha))

    # ------------------------------------------------------------------
    # Paso 5: confirmar (requiere iniciar sesión) y guardar
    # ------------------------------------------------------------------
    def _leer_inicio(self, inicio):
        try:
            return fields.Datetime.to_datetime(inicio)
        except (ValueError, TypeError):
            return None

    @http.route(['/citas/agendar/<string:seleccion>/confirmar'], type='http', auth='user',
                website=True, sitemap=False)
    def agendar_confirmar(self, seleccion, inicio=None, responsable=0, **kw):
        tipos = self._seleccion_o_404(seleccion)
        inicio_dt = self._leer_inicio(inicio)
        if not inicio_dt:
            return request.redirect('/citas/agendar/%s/horario' % self._clave(tipos))
        try:
            responsable_id = int(responsable or 0)
        except ValueError:
            responsable_id = 0
        tz = request.env['sv.cita.horario']._sv_tz(self._company())
        local = pytz.utc.localize(inicio_dt).astimezone(pytz.timezone(tz))
        partner = request.env.user.partner_id
        company = self._company()
        # Al quitar un servicio cambia la duración: hay que volver a elegir la hora.
        valores = self._valores_seleccion(
            tipos, '/citas/agendar/%%s/horario?responsable=%s&fecha=%s' % (responsable_id, local.date()))
        valores.update(self._valores_pasos('confirmar', tipos, responsable_id, local.date()))
        valores.update({
            'inicio': fields.Datetime.to_string(inicio_dt),
            'fecha_texto': format_date(request.env, local.date(), date_format="EEEE d 'de' MMMM 'de' y"),
            'hora_texto': '%s – %s' % (
                local.strftime('%H:%M'),
                (local + timedelta(hours=sum(tipos.mapped('duracion')))).strftime('%H:%M')),
            'responsable': self._responsable(tipos, responsable_id),
            'responsable_id': responsable_id,
            'mostrar_responsable': True,
            'puede_cancelar': company.sv_cita_web_permitir_cancelar,
            'cancelar_txt': _duracion_txt(company.sv_cita_web_horas_cancelacion),
            'telefono': partner.phone or partner.mobile or '',
            'partner': partner,
        })
        return request.render('sv_citas_web.agendar_confirmar', valores)

    @http.route(['/citas/agendar/<string:seleccion>/guardar'], type='http', auth='user',
                website=True, methods=['POST'], sitemap=False)
    def agendar_guardar(self, seleccion, inicio=None, responsable=0, telefono=None, notas=None,
                        **kw):
        tipos = self._seleccion_o_404(seleccion)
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
                # Si falla a medias, no debe quedar guardada solo una parte.
                with request.env.cr.savepoint():
                    citas = request.env['sv.cita']._sv_web_agendar(
                        tipos, inicio_dt, request.env.user.partner_id,
                        user=self._responsable(tipos, responsable_id) or None,
                        telefono=(telefono or '').strip()[:64],
                        notas=(notas or '').strip()[:2000],
                        company=self._company())
            except UserError as e:
                error = str(e)
                tz = pytz.timezone(request.env['sv.cita.horario']._sv_tz(self._company()))
                fecha = pytz.utc.localize(inicio_dt).astimezone(tz).date()
            else:
                return request.redirect('/my/citas/%s?agendada=1' % citas[0].id)
        return request.render('sv_citas_web.agendar_horario',
                              self._valores_espacios(tipos, responsable_id, fecha, error))


class SvCitasPortal(CustomerPortal):
    """Sección "Mis citas" del portal del cliente."""

    def _sv_citas_dominio(self):
        partner = request.env.user.partner_id.commercial_partner_id
        return [('partner_id', 'child_of', partner.id)]

    def _sv_visitas(self, citas):
        """Agrupa las citas por visita, en el orden recibido. Las citas de cada
        visita quedan por hora."""
        visitas = {}
        for cita in citas:
            clave = (cita.visita, cita.partner_id.id, cita.company_id.id) if cita.visita else cita.id
            visitas[clave] = visitas.get(clave, citas.browse()) | cita
        return [visita.sorted('fecha_inicio') for visita in visitas.values()]

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'sv_cita_count' in counters:
            Cita = request.env['sv.cita']
            values['sv_cita_count'] = len(self._sv_visitas(Cita.search(self._sv_citas_dominio()))) \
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
        visitas = self._sv_visitas(Cita.search(dominio, order=orden)) \
            if Cita.has_access('read') else []
        pager = portal_pager(url='/my/citas', url_args={'filterby': filterby}, total=len(visitas),
                             page=page, step=self._items_per_page)
        visitas = visitas[pager['offset']:pager['offset'] + self._items_per_page]
        values = self._prepare_portal_layout_values()
        values.update({
            'visitas': [visita.sudo() for visita in visitas],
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
        citas = cita._citas_visita()
        vigentes = citas.filtered(lambda c: c.state not in ESTADOS_LIBRES) or citas
        values = {
            'cita': cita,
            'citas': citas,
            'vigentes': vigentes,
            'puede_cancelar': citas._sv_web_puede_cancelar(),
            'page_name': 'sv_cita',
            'tz': cita._sv_web_tz(),
            'duracion_txt': _duracion_txt(sum(vigentes.mapped('duracion'))),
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
