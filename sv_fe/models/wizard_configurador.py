# -*- coding: utf-8 -*-
import logging
from odoo import api, Command, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Valores por defecto del documento fiscal según el código de DTE de Hacienda.
_DOC_DEFECTO = {
    '01': {'tipo_movimiento': 'out_invoice', 'contribuyente': False},
    '03': {'tipo_movimiento': 'out_invoice', 'contribuyente': True},
    '04': {'tipo_movimiento': 'entry', 'contribuyente': True},
    '05': {'tipo_movimiento': 'out_refund', 'contribuyente': True},
    '06': {'tipo_movimiento': 'out_invoice', 'contribuyente': True},
    '07': {'tipo_movimiento': 'entry', 'contribuyente': True},
    '11': {'tipo_movimiento': 'out_invoice', 'contribuyente': False},
    '14': {'tipo_movimiento': 'in_invoice', 'contribuyente': False},
    '15': {'tipo_movimiento': 'out_invoice', 'contribuyente': False},
}
_DOCS_SUGERIDOS = ('01', '03', '05')
# Documentos de proveedor (compras): se crean por caja. Los que la empresa emite ella misma a su
# proveedor (retención, sujeto excluido) llevan secuencia de control; los recibidos no.
_DOC_PROVEEDOR_DEFECTO = {
    '03': {'tipo_movimiento': 'in_invoice', 'contribuyente': True},
    '05': {'tipo_movimiento': 'in_refund', 'contribuyente': True},
    '06': {'tipo_movimiento': 'in_invoice', 'contribuyente': True},
    '07': {'tipo_movimiento': 'entry', 'contribuyente': True},
    '14': {'tipo_movimiento': 'in_invoice', 'contribuyente': False},
}
_DOCS_PROVEEDOR_EMITIDOS = ('07', '14')
_DOCS_PROVEEDOR_SUGERIDOS = ('01', '03', '05', '14')
# Datos que solo se piden (y se aplican) en la configuración inicial.
_CAMPOS_INICIAL = ('fiscal_country_id', 'account_iva_consumidor_id', 'account_iva_contribuyente_id',
                   'account_iva_compras_id', 'account_retencion_id', 'account_perceccion_id',
                   'account_isr_id', 'normativa_id')
# Campo `codigo` del documento fiscal que filtran los reportes (sv_reportes_pandas, funciones SQL de
# sv_accounting). Los tipos sin entrada usan el código de DTE, que es lo que espera el anexo 8.
_CODIGO_REPORTES = {
    '01': 'Factura',
    '03': 'ccf',
    '06': 'nota_dd',
    '11': 'Exportacion',
    '14': 'excluido',
    '15': 'donacion',
}


class sv_fe_configurador(models.TransientModel):
    """Asistente de FE. Modo inicial: contabilidad, normativa, cajas y documentos.
    Modo ampliar (empresa ya configurada): solo agrega cajas y documentos, sin tocar lo demás."""
    _name = 'sv_fe.configurador'
    _description = 'Configurador inicial de facturación electrónica'

    company_id = fields.Many2one('res.company', string="Empresa", required=True,
                                 default=lambda self: self.env.company)
    fe_configurado = fields.Boolean(related='company_id.fe_configurado')
    modo = fields.Selection([('inicial', "Configuración inicial"),
                             ('ampliar', "Agregar cajas y documentos")],
                            string="Modo", required=True, default='inicial')
    fiscal_country_id = fields.Many2one('res.country', string="País fiscal",
                                        default=lambda self: self.env.ref('base.sv', raise_if_not_found=False))
    account_iva_consumidor_id = fields.Many2one('account.account', string="Cuenta de IVA consumidor (Venta)")
    account_iva_contribuyente_id = fields.Many2one('account.account', string="Cuenta de IVA contribuyente (Venta)")
    account_iva_compras_id = fields.Many2one('account.account', string="Cuenta de IVA Compras (Compra)")
    account_retencion_id = fields.Many2one('account.account', string="Cuenta de Retencion (Venta)")
    account_perceccion_id = fields.Many2one('account.account', string="Cuenta de Percepcion (Compras)")
    account_isr_id = fields.Many2one('account.account', string="Cuenta de ISR (Compras)")
    configurar_productos = fields.Boolean("Asignar impuestos a los productos", default=lambda self: self._default_masivo())
    configurar_partners = fields.Boolean("Asignar posición fiscal a los asociados", default=lambda self: self._default_masivo())
    configurar_db = fields.Boolean("Crear funciones de base de datos", default=True)
    normativa_actual_id = fields.Many2one(related='company_id.fe_normativa_id', string="Normativa actual")
    normativa_id = fields.Many2one('sv_fe.normativa', string="Versión de FE (normativa)",
                                   domain=[('esquema_ids.implementado', '=', True)],
                                   default=lambda self: self.env['sv_fe.normativa']._predeterminada())
    tiene_dte = fields.Boolean(compute='_compute_tiene_dte')
    cantidad_cajas = fields.Integer("Cantidad de cajas facturadoras", default=1)
    caja_ids = fields.One2many('sv_fe.configurador.caja', 'configurador_id', string="Cajas facturadoras")
    tipo_doc_ids = fields.Many2many('sv_fe.tipo_doc', string="Documentos de cliente a crear",
                                    default=lambda self: self._default_tipo_doc_ids())
    tipo_doc_disponible_ids = fields.Many2many('sv_fe.tipo_doc', compute='_compute_tipo_doc_disponible')
    tipo_doc_proveedor_ids = fields.Many2many('sv_fe.tipo_doc', 'sv_fe_configurador_tipo_doc_proveedor_rel',
                                              'configurador_id', 'tipo_doc_id',
                                              string="Documentos de proveedor a crear",
                                              default=lambda self: self._default_tipo_doc_proveedor_ids())
    tipo_doc_proveedor_disponible_ids = fields.Many2many('sv_fe.tipo_doc',
                                                         compute='_compute_tipo_doc_disponible')
    advertencias = fields.Text("Advertencias", compute='_compute_advertencias')

    @api.model
    def _default_tipo_doc_ids(self):
        return self.env['sv_fe.tipo_doc'].search([('codigo', 'in', _DOCS_SUGERIDOS)])

    @api.model
    def _default_tipo_doc_proveedor_ids(self):
        return self.env['sv_fe.tipo_doc'].search([('codigo', 'in', _DOCS_PROVEEDOR_SUGERIDOS)])

    @api.model
    def _default_masivo(self):
        """Reescribir productos y asociados solo se propone en empresas que aún no facturan."""
        return not self.env['account.move'].sudo().search_count(
            [('company_id', '=', self.env.company.id), ('state', '=', 'posted')], limit=1)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        company = self.env['res.company'].browse(res.get('company_id') or self.env.company.id)
        for campo in ('account_iva_consumidor_id', 'account_iva_contribuyente_id', 'account_iva_compras_id',
                      'account_retencion_id', 'account_perceccion_id', 'account_isr_id'):
            if campo in fields_list and company[campo]:
                res[campo] = company[campo].id
        if 'modo' in fields_list and not self.env.context.get('default_modo'):
            res['modo'] = 'ampliar' if company.fe_configurado else 'inicial'
        if res.get('modo') == 'ampliar':
            res.update(self._valores_ampliar(company, fields_list))
        elif 'caja_ids' in fields_list and 'caja_ids' not in res:
            res['caja_ids'] = [Command.create(self._valores_caja(1))]
        return res

    @api.model
    def _valores_ampliar(self, company, fields_list=None):
        """Valores del modo ampliar: normativa vigente, cajas existentes precargadas y nada masivo."""
        cajas = self.env['odoosv.caja'].search([('company_id', 'in', (company.id, False))])
        valores = {
            'normativa_id': company.fe_normativa_id.id,
            'configurar_productos': False,
            'configurar_partners': False,
            'configurar_db': False,
            'tipo_doc_ids': [Command.clear()],
            'tipo_doc_proveedor_ids': [Command.clear()],
            'cantidad_cajas': len(cajas),
            'caja_ids': [Command.create(self.env['sv_fe.configurador.caja']._valores_desde_caja(c))
                         for c in cajas],
        }
        if fields_list is not None:
            valores = {k: v for k, v in valores.items() if k in fields_list}
        return valores

    @api.model
    def _valores_caja(self, n):
        return {'name': _("Caja %s", n), 'cod_stable': 'S%03d' % n, 'cod_punto_venta': 'P%03d' % n}

    @api.depends('company_id')
    def _compute_tiene_dte(self):
        for w in self:
            w.tiene_dte = bool(w.company_id and self.env['account.move'].sudo().search_count(
                [('company_id', '=', w.company_id.id), ('sello', '!=', False)], limit=1))

    @api.depends('normativa_id')
    def _compute_tipo_doc_disponible(self):
        Esquema = self.env['sv_fe.esquema_dte']
        for w in self:
            codigos = Esquema.search([('normativa_id', '=', w.normativa_id.id),
                                      ('implementado', '=', True)]).mapped('codigo')
            w.tipo_doc_disponible_ids = self.env['sv_fe.tipo_doc'].search([('codigo', 'in', codigos)])
            # De proveedor: los recibidos no dependen del esquema; los que emite la empresa sí.
            no_implementados = [c for c in _DOCS_PROVEEDOR_EMITIDOS if c not in codigos]
            w.tipo_doc_proveedor_disponible_ids = self.env['sv_fe.tipo_doc'].search(
                [('codigo', 'not in', no_implementados)])

    @api.depends('company_id', 'normativa_id', 'tipo_doc_ids', 'tipo_doc_proveedor_ids',
                 'caja_ids.name', 'caja_ids.caja_id')
    def _compute_advertencias(self):
        for w in self:
            avisos = []
            if w.normativa_id and w.normativa_id._desde('2.0') and w.company_id \
                    and not w.company_id.partner_id.fe_distrito_id:
                avisos.append(_("La empresa emisora no tiene Distrito: complételo en el contacto de la empresa "
                                "antes de emitir con %s.", w.normativa_id.name))
            existentes = w._series_existentes()
            if existentes:
                avisos.append(_("Ya existen y no se duplicarán: %s.", ", ".join(
                    "%s (%s)" % (s.tipo_documento_id.name, s.caja_id.name) for s in existentes)))
            proveedor = w._documentos_proveedor_existentes()
            if proveedor:
                avisos.append(_("Documentos de proveedor que ya existen y no se duplicarán: %s.", ", ".join(
                    "%s (%s)" % (d.name, d.caja_id.name) for d in proveedor)))
            w.advertencias = "\n".join(avisos) or False

    def _series_existentes(self):
        """Series de cliente (caja + documento) que ya existen para las cajas y documentos elegidos."""
        self.ensure_one()
        tipos = self.tipo_doc_ids
        if not tipos or not self.caja_ids:
            return self.env['odoosv.serie']
        return self.env['odoosv.serie'].search([
            '|', ('caja_id', 'in', self.caja_ids.caja_id.ids),
            ('caja_id.name', 'in', self.caja_ids.filtered(lambda l: not l.caja_id).mapped('name')),
            ('tipo_documento_id.fe_tipo_doc_id', 'in', tipos.ids)])

    @api.model
    def _defecto_proveedor(self, tipo):
        return _DOC_PROVEEDOR_DEFECTO.get(tipo.codigo, {'tipo_movimiento': 'in_invoice', 'contribuyente': False})

    def _documentos_proveedor_existentes(self, cajas=None):
        """Documentos de proveedor de los tipos elegidos que ya existen en las cajas indicadas
        (por defecto, las cajas existentes elegidas en el asistente)."""
        self.ensure_one()
        if cajas is None:
            cajas = self.caja_ids.caja_id
        if not self.tipo_doc_proveedor_ids or not cajas:
            return self.env['odoosv.fiscal.document']
        movimientos = {self._defecto_proveedor(t)['tipo_movimiento'] for t in self.tipo_doc_proveedor_ids}
        return self.env['odoosv.fiscal.document'].search([
            ('caja_id', 'in', cajas.ids),
            ('fe_tipo_doc_id', 'in', self.tipo_doc_proveedor_ids.ids),
            ('tipo_movimiento', 'in', list(movimientos))])

    @api.onchange('cantidad_cajas')
    def _onchange_cantidad_cajas(self):
        """Ajusta las líneas de cajas a la cantidad indicada, conservando lo ya escrito."""
        cantidad = max(self.cantidad_cajas or 0, 0)
        actuales = len(self.caja_ids)
        if cantidad > actuales:
            self.caja_ids = [Command.create(self._valores_caja(n)) for n in range(actuales + 1, cantidad + 1)]
        elif cantidad < actuales:
            self.caja_ids = self.caja_ids[:cantidad]

    @api.onchange('modo')
    def _onchange_modo(self):
        """Rehace cajas y valores por defecto según el modo elegido."""
        if self.modo == 'ampliar':
            self.update(self._valores_ampliar(self.company_id))
        else:
            self.update({
                'normativa_id': self.env['sv_fe.normativa']._predeterminada().id,
                'configurar_productos': self._default_masivo(),
                'configurar_partners': self._default_masivo(),
                'configurar_db': True,
                'tipo_doc_ids': [Command.set(self._default_tipo_doc_ids().ids)],
                'tipo_doc_proveedor_ids': [Command.set(self._default_tipo_doc_proveedor_ids().ids)],
                'cantidad_cajas': 1,
                'caja_ids': [Command.clear(), Command.create(self._valores_caja(1))],
            })

    @api.onchange('normativa_id')
    def _onchange_normativa_id(self):
        self.tipo_doc_ids &= self.tipo_doc_disponible_ids
        self.tipo_doc_proveedor_ids &= self.tipo_doc_proveedor_disponible_ids

    def _configurar_contabilidad(self):
        """Mismos pasos que configurar() de sv_accounting, con las cuentas elegidas aquí.
        Los documentos fiscales no se crean en este paso: los crea _crear_documentos."""
        self.ensure_one()
        company = self.company_id
        company.write({
            'sv': True,
            'account_fiscal_country_id': self.fiscal_country_id.id,
            'account_iva_consumidor_id': self.account_iva_consumidor_id.id,
            'account_iva_contribuyente_id': self.account_iva_contribuyente_id.id,
            'account_iva_compras_id': self.account_iva_compras_id.id,
            'account_retencion_id': self.account_retencion_id.id,
            'account_perceccion_id': self.account_perceccion_id.id,
            'account_isr_id': self.account_isr_id.id,
        })
        company.create_tax_groups()
        company.create_tax()
        company.create_fiscal_position()
        company.configure_settings()
        if self.configurar_productos:
            company.configurar_productos()
        if self.configurar_partners:
            company.configurar_partners()
        if self.configurar_db:
            company.configure_db()

    def _cambiar_normativa(self):
        self.ensure_one()
        company = self.company_id
        if not self.normativa_id or company.fe_normativa_id == self.normativa_id:
            return
        if self.tiene_dte:
            # Instancia que ya factura: se usa la transición completa con sus validaciones.
            activar = self.env['sv_fe.activar_normativa'].create(
                {'company_id': company.id, 'normativa_id': self.normativa_id.id})
            activar.action_activar()
        else:
            company.fe_normativa_id = self.normativa_id

    def _crear_cajas(self):
        """Devuelve {línea: caja} (reutiliza la caja si ya existe una con ese nombre) y las cajas nuevas."""
        self.ensure_one()
        Caja = self.env['odoosv.caja']
        cajas, nuevas = {}, Caja
        for linea in self.caja_ids.filtered(lambda l: l.caja_id or l.name):
            if linea.caja_id:
                cajas[linea] = linea.caja_id
                continue
            caja = Caja.search([('name', '=', linea.name),
                                ('company_id', 'in', (linea.warehouse_id.company_id | self.company_id).ids)], limit=1)
            if not caja:
                caja = Caja.create({
                    'name': linea.name,
                    'company_id': linea.warehouse_id.company_id.id or self.company_id.id,
                    'warehouse_id': linea.warehouse_id.id,
                    'location_id': linea.warehouse_id.lot_stock_id.id,
                    'cod_stable': linea.cod_stable,
                    'cod_punto_venta': linea.cod_punto_venta,
                    'cod_estable_mh': linea.cod_stable,
                    'cod_punto_venta_mh': linea.cod_punto_venta,
                })
                nuevas |= caja
            cajas[linea] = caja
        return cajas, nuevas

    def _crear_documento(self, tipo, defecto, caja, con_secuencia=True):
        """Crea el documento fiscal de la caja y su serie; con_secuencia: también su secuencia de control
        (solo los documentos que emite la empresa; los recibidos de un proveedor no la necesitan)."""
        generacion = self.env.ref('sv_fe.svfe_generacion_2', raise_if_not_found=False)
        valores = {
            'name': tipo.name,
            'company_id': (caja and caja.company_id.id) or self.company_id.id,
            'fe_tipo_doc_id': tipo.id,
            'codigo': _CODIGO_REPORTES.get(tipo.codigo, tipo.codigo),
            'fe_generacion_id': generacion.id if generacion else False,
            'tipo_movimiento': defecto['tipo_movimiento'],
            'contribuyente': defecto['contribuyente'],
        }
        valores['caja_id'] = caja.id
        secuencia = self.env['ir.sequence']
        if con_secuencia:
            secuencia = self.env['ir.sequence'].create({
                'name': _("DTE %(tipo)s - %(caja)s", tipo=tipo.name, caja=caja.name),
                'prefix': 'DTE-%s-%s%s-' % (tipo.codigo.zfill(2), caja.cod_stable or '0000',
                                            caja.cod_punto_venta or '0000'),
                'padding': 15,
            })
            valores['sequencia_id'] = secuencia.id
        doc = self.env['odoosv.fiscal.document'].create(valores)
        self.env['odoosv.serie'].create({
            'name': doc.name,
            'caja_id': caja.id,
            'tipo_documento_id': doc.id,
            'sv_sequence_id': secuencia.id or False,
        })
        return doc

    def _crear_documentos(self, cajas):
        """Un documento por caja y tipo elegido (de cliente y de proveedor), con su serie.
        No se duplica lo que la caja ya tiene para ese tipo y movimiento."""
        self.ensure_one()
        creados = self.env['odoosv.fiscal.document']
        for caja in self.env['odoosv.caja'].union(*cajas.values()):
            for tipo in self.tipo_doc_ids:
                if caja.serie_ids.filtered(lambda s: s.tipo_documento_id.fe_tipo_doc_id == tipo):
                    continue
                defecto = _DOC_DEFECTO.get(tipo.codigo, {'tipo_movimiento': 'out_invoice', 'contribuyente': False})
                creados |= self._crear_documento(tipo, defecto, caja)
            existentes = self._documentos_proveedor_existentes(caja)
            for tipo in self.tipo_doc_proveedor_ids:
                defecto = self._defecto_proveedor(tipo)
                if existentes.filtered(lambda d: d.fe_tipo_doc_id == tipo
                                       and d.tipo_movimiento == defecto['tipo_movimiento']):
                    continue
                creados |= self._crear_documento(tipo, defecto, caja,
                                                 con_secuencia=tipo.codigo in _DOCS_PROVEEDOR_EMITIDOS)
        return creados

    def action_configurar(self):
        self.ensure_one()
        if not self.env.user.has_group('sv_fe.admin_sv_fe') and not self.env.user.has_group('base.group_system'):
            raise UserError(_("Solo un administrador de FE puede ejecutar el configurador."))
        if not self.tipo_doc_ids and not self.tipo_doc_proveedor_ids:
            raise UserError(_("Elija al menos un documento a crear (de cliente o de proveedor)."))
        if not self.caja_ids:
            raise UserError(_("Indique al menos una caja facturadora (nueva o existente)."))
        if self.modo == 'inicial':
            faltantes = [self._fields[c].string for c in _CAMPOS_INICIAL if not self[c]]
            if faltantes:
                raise UserError(_("Complete los datos de la configuración inicial: %s.", ", ".join(faltantes)))
        self = self.sudo()
        if self.modo == 'inicial':
            self._configurar_contabilidad()
            self._cambiar_normativa()
        cajas, nuevas = self._crear_cajas()
        documentos = self._crear_documentos(cajas)
        self.company_id.fe_configurado = True
        _logger.info("Configurador FE (%s, modo %s): normativa %s, %s cajas, %s documentos",
                     self.company_id.name, self.modo, self.company_id.fe_normativa_id.name,
                     len(nuevas), len(documentos))
        mensaje = _("Cajas creadas: %(cajas)s. Documentos creados: %(docs)s.",
                    cajas=len(nuevas), docs=len(documentos))
        if self.modo == 'ampliar':
            mensaje += " " + _("La contabilidad y la normativa no se modificaron.")
        creado = bool(nuevas or documentos)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Facturación electrónica configurada") if self.modo == 'inicial' and creado
                         else _("Cajas y documentos agregados") if creado
                         else _("No se creó nada: todo lo elegido ya existía"),
                'message': mensaje,
                'type': 'success' if creado else 'warning',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class sv_fe_configurador_caja(models.TransientModel):
    _name = 'sv_fe.configurador.caja'
    _description = 'Caja facturadora a crear desde el configurador FE'

    configurador_id = fields.Many2one('sv_fe.configurador', required=True, ondelete='cascade')
    name = fields.Char("Nombre de la caja", required=True)
    warehouse_id = fields.Many2one('stock.warehouse', string="Sucursal (almacén)")
    cod_stable = fields.Char("codEstable")
    cod_punto_venta = fields.Char("codPuntoVenta")
    caja_id = fields.Many2one('odoosv.caja', string="Caja existente",
                              help="Vacío: se crea una caja nueva con estos datos.")

    @api.model
    def _valores_desde_caja(self, caja):
        return {
            'caja_id': caja.id,
            'name': caja.name,
            'warehouse_id': caja.warehouse_id.id,
            'cod_stable': caja.cod_stable,
            'cod_punto_venta': caja.cod_punto_venta,
        }

    @api.onchange('caja_id')
    def _onchange_caja_id(self):
        if self.caja_id:
            self.update(self._valores_desde_caja(self.caja_id))
