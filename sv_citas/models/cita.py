# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .cita_tipo import POLITICAS_FACTURACION

ESTADOS = [
    ('borrador', 'Borrador'),
    ('confirmada', 'Confirmada'),
    ('en_espera', 'En espera'),
    ('en_curso', 'En curso'),
    ('pausada', 'Pausada'),
    ('por_facturar', 'Por facturar'),
    ('realizada', 'Realizada'),
    ('cancelada', 'Cancelada'),
    ('no_asistio', 'No asistió'),
]
# Estados en los que la cita no ocupa agenda.
ESTADOS_LIBRES = ('cancelada', 'no_asistio')
# Columnas que siempre se muestran en el kanban.
ESTADOS_KANBAN = ('borrador', 'confirmada', 'en_espera', 'en_curso', 'por_facturar', 'realizada')


def _horas_entre(inicio, fin):
    if not inicio or not fin:
        return 0.0
    return max((fin - inicio).total_seconds() / 3600.0, 0.0)


class SvCita(models.Model):
    _name = 'sv.cita'
    _description = 'Cita'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'fecha_inicio desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Número', readonly=True, copy=False, default='Nuevo')
    asunto = fields.Char(string='Asunto', tracking=True)
    partner_id = fields.Many2one('res.partner', string='Cliente', required=True,
                                 tracking=True, index=True)
    telefono = fields.Char(string='Teléfono', compute='_compute_contacto',
                           store=True, readonly=False)
    email = fields.Char(string='Correo', compute='_compute_contacto',
                        store=True, readonly=False)
    tipo_id = fields.Many2one('sv.cita.tipo', string='Tipo de cita', tracking=True,
                              check_company=True)
    tipo_extra_ids = fields.Many2many(
        'sv.cita.tipo', 'sv_cita_tipo_extra_rel', 'cita_id', 'tipo_id',
        string='Servicios adicionales', check_company=True,
        help='Otros servicios que el mismo responsable atiende en esta cita. Suman '
             'su duración y sus productos a los del tipo de cita.')
    servicios = fields.Char(string='Servicios', compute='_compute_servicios')
    visita = fields.Char(
        string='Visita', readonly=True, copy=False, index='btree_not_null',
        help='Identifica las citas que un cliente agendó juntas con varios responsables. '
             'Se cobran en una sola factura.')
    visita_count = fields.Integer(string='Citas de la visita', compute='_compute_visita_count')
    user_id = fields.Many2one('res.users', string='Responsable', required=True,
                              default=lambda self: self.env.user, tracking=True,
                              index=True)
    cabina_id = fields.Many2one('sv.cita.cabina', string='Cabina / Estación',
                                tracking=True, check_company=True, index=True)
    fecha_inicio = fields.Datetime(string='Inicio', required=True, tracking=True,
                                   default=lambda self: fields.Datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
    duracion = fields.Float(string='Duración (horas)', default=1.0, required=True)
    fecha_fin = fields.Datetime(string='Fin', compute='_compute_fecha_fin',
                                inverse='_inverse_fecha_fin', store=True)
    lugar = fields.Char(string='Lugar')
    notas = fields.Html(string='Notas')
    state = fields.Selection(ESTADOS, string='Estado', default='borrador', required=True,
                             tracking=True, copy=False, group_expand='_group_expand_states')
    color = fields.Integer(related='tipo_id.color')
    company_id = fields.Many2one('res.company', string='Compañía', required=True,
                                 default=lambda self: self.env.company)
    active = fields.Boolean(default=True)

    # --- Productos, servicios y precios -----------------------------------
    pricelist_id = fields.Many2one(
        'product.pricelist', string='Lista de precios', compute='_compute_pricelist_id',
        store=True, readonly=False, precompute=True, check_company=True, tracking=True,
        help='Si se cambia, se recalculan los precios de las líneas que aún no '
             'se han facturado.')
    currency_id = fields.Many2one('res.currency', string='Moneda',
                                  compute='_compute_currency_id', store=True)
    linea_ids = fields.One2many('sv.cita.linea', 'cita_id',
                                string='Productos y servicios', copy=True)
    monto_sin_impuesto = fields.Monetary(string='Subtotal', compute='_compute_montos',
                                         store=True)
    monto_impuesto = fields.Monetary(string='Impuestos', compute='_compute_montos',
                                     store=True)
    monto_total = fields.Monetary(string='Total', compute='_compute_montos', store=True,
                                  tracking=True)
    kit_id = fields.Many2one('sv.cita.kit', string='Kit', check_company=True,
                             help='Elija un kit y presione "Agregar kit" para cargar '
                                  'sus productos a la cita.')
    kit_cantidad = fields.Integer(string='Cantidad de kits', default=1)

    # --- Facturación --------------------------------------------------------
    politica_facturacion = fields.Selection(
        POLITICAS_FACTURACION, string='Política de facturación',
        compute='_compute_politica_facturacion')
    cortesia = fields.Boolean(
        string='Cortesía (sin cargo)', tracking=True, copy=False,
        help='La cita no se factura. Solo un administrador de citas puede marcarla.')
    cortesia_solicitada = fields.Boolean(string='Cortesía solicitada', copy=False,
                                         tracking=True)
    requiere_factura = fields.Boolean(compute='_compute_politica_facturacion')
    factura_ids = fields.Many2many('account.move', 'sv_cita_factura_rel', 'cita_id', 'move_id',
                                   string='Facturas', readonly=True, copy=False,
                                   groups='account.group_account_invoice')
    factura_count = fields.Integer(string='N.º de facturas', compute='_compute_factura_count')
    estado_pago = fields.Selection([
        ('sin_factura', 'Sin factura'),
        ('pendiente', 'Pendiente de pago'),
        ('parcial', 'Pago parcial'),
        ('pagada', 'Pagada'),
    ], string='Estado de pago', compute='_compute_estado_pago', store=True, tracking=True)
    mostrar_boton_factura = fields.Boolean(compute='_compute_mostrar_botones')
    mostrar_boton_cortesia = fields.Boolean(compute='_compute_mostrar_botones')

    # --- Inventario ---------------------------------------------------------
    stock_move_ids = fields.One2many('stock.move', 'sv_cita_id',
                                     string='Movimientos de inventario')
    stock_move_count = fields.Integer(string='N.º de movimientos',
                                      compute='_compute_stock_move_count')
    consumo_pendiente = fields.Boolean(
        string='Inventario pendiente de descontar', compute='_compute_consumo_pendiente')

    # --- Atención (tiempos reales) ------------------------------------------
    fecha_llegada = fields.Datetime(string='Llegada del cliente', copy=False, readonly=True)
    fecha_inicio_atencion = fields.Datetime(string='Inicio de atención', copy=False,
                                            readonly=True)
    fecha_fin_atencion = fields.Datetime(string='Fin de atención', copy=False, readonly=True)
    pausa_inicio = fields.Datetime(string='Pausa desde', copy=False, readonly=True)
    tiempo_espera = fields.Float(string='Tiempo de espera', copy=False, readonly=True,
                                 help='Horas entre la llegada del cliente y el inicio de la atención.')
    tiempo_pausa = fields.Float(string='Tiempo en pausa', copy=False, readonly=True)
    duracion_real = fields.Float(string='Duración real', copy=False, readonly=True,
                                 help='Horas de atención efectiva, sin contar pausas.')

    # --- Recordatorios y seguimiento ----------------------------------------
    fecha_recordatorio = fields.Datetime(string='Enviar recordatorio el',
                                         compute='_compute_fecha_recordatorio', store=True,
                                         readonly=False, copy=False)
    recordatorio_enviado = fields.Boolean(string='Recordatorio enviado', copy=False)
    fecha_seguimiento = fields.Date(string='Próxima visita sugerida', copy=False,
                                    tracking=True)
    cita_origen_id = fields.Many2one('sv.cita', string='Cita anterior', copy=False,
                                     index=True)
    cita_siguiente_ids = fields.One2many('sv.cita', 'cita_origen_id',
                                         string='Citas siguientes')

    # --- Cancelación ----------------------------------------------------------
    motivo_cancelacion_id = fields.Many2one('sv.cita.motivo.cancelacion',
                                            string='Motivo de cancelación', copy=False,
                                            tracking=True)
    detalle_cancelacion = fields.Text(string='Detalle de cancelación', copy=False)

    # --- Fotos ----------------------------------------------------------------
    foto_antes = fields.Image(string='Foto antes', max_width=1024, max_height=1024,
                              copy=False)
    foto_despues = fields.Image(string='Foto después', max_width=1024, max_height=1024,
                                copy=False)

    # ------------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------------
    @api.model
    def _group_expand_states(self, states, domain):
        return [k for k, _v in ESTADOS if k in ESTADOS_KANBAN or k in states]

    @api.depends('partner_id')
    def _compute_contacto(self):
        for rec in self:
            rec.telefono = rec.partner_id.phone
            rec.email = rec.partner_id.email

    @api.depends('tipo_id.name', 'tipo_extra_ids.name')
    def _compute_servicios(self):
        for rec in self:
            rec.servicios = ', '.join((rec.tipo_id | rec.tipo_extra_ids).mapped('name'))

    def _citas_visita(self):
        """Todas las citas de la misma visita, en orden, incluida esta."""
        self.ensure_one()
        if not self.visita:
            return self
        return self.search([
            '|', ('id', '=', self._origin.id),
            '&', '&', '&', ('active', '=', True), ('visita', '=', self.visita),
            ('company_id', '=', self.company_id.id),
            ('partner_id', '=', self.partner_id.id)], order='fecha_inicio, id')

    @api.depends('visita', 'partner_id', 'company_id')
    def _compute_visita_count(self):
        for rec in self:
            rec.visita_count = len(rec._citas_visita()) if rec.visita and rec._origin else 0

    def action_ver_visita(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_citas.action_sv_cita')
        action.update({
            'name': _('Visita %s', self.visita),
            'domain': [('id', 'in', self._citas_visita().ids)],
            'context': {},
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
        })
        return action

    @api.depends('fecha_inicio', 'duracion')
    def _compute_fecha_fin(self):
        for rec in self:
            if rec.fecha_inicio:
                rec.fecha_fin = rec.fecha_inicio + timedelta(hours=rec.duracion or 0.0)
            else:
                rec.fecha_fin = False

    def _inverse_fecha_fin(self):
        for rec in self:
            if rec.fecha_inicio and rec.fecha_fin:
                rec.duracion = _horas_entre(rec.fecha_inicio, rec.fecha_fin)

    @api.depends('partner_id', 'company_id')
    def _compute_pricelist_id(self):
        for rec in self:
            if rec.state not in ('borrador', 'confirmada') and rec.pricelist_id:
                continue
            rec.pricelist_id = rec.partner_id.with_company(rec.company_id).property_product_pricelist

    @api.depends('pricelist_id', 'company_id')
    def _compute_currency_id(self):
        for rec in self:
            rec.currency_id = rec.pricelist_id.currency_id or rec.company_id.currency_id

    @api.depends('linea_ids.price_subtotal', 'linea_ids.price_tax',
                 'linea_ids.price_total', 'linea_ids.facturable')
    def _compute_montos(self):
        for rec in self:
            lineas = rec.linea_ids.filtered('facturable')
            rec.monto_sin_impuesto = sum(lineas.mapped('price_subtotal'))
            rec.monto_impuesto = sum(lineas.mapped('price_tax'))
            rec.monto_total = sum(lineas.mapped('price_total'))

    @api.depends('tipo_id.politica_facturacion', 'company_id', 'cortesia')
    def _compute_politica_facturacion(self):
        for rec in self:
            politica = (rec.tipo_id.politica_facturacion
                        or rec.company_id.sv_cita_politica_facturacion or 'al_final')
            rec.politica_facturacion = politica
            rec.requiere_factura = not rec.cortesia and politica != 'sin_factura'

    def _compute_factura_count(self):
        for rec in self:
            rec.factura_count = len(rec.sudo().factura_ids)

    @api.depends('factura_ids.payment_state', 'factura_ids.state', 'factura_ids.move_type')
    def _compute_estado_pago(self):
        for rec in self:
            facturas = rec.sudo().factura_ids.filtered(
                lambda m: m.state != 'cancel' and m.move_type == 'out_invoice')
            if not facturas:
                rec.estado_pago = 'sin_factura'
            elif all(f.payment_state in ('paid', 'in_payment', 'reversed') for f in facturas):
                rec.estado_pago = 'pagada'
            elif any(f.payment_state in ('partial', 'paid', 'in_payment') for f in facturas):
                rec.estado_pago = 'parcial'
            else:
                rec.estado_pago = 'pendiente'

    def _lineas_por_facturar(self):
        return self.linea_ids.filtered(lambda l: l.facturable and not l.facturado)

    @api.depends('state', 'politica_facturacion', 'requiere_factura', 'cortesia',
                 'cortesia_solicitada', 'linea_ids.facturable', 'linea_ids.facturado')
    @api.depends_context('uid')
    def _compute_mostrar_botones(self):
        es_admin = self.env.user.has_group('sv_citas.group_sv_citas_admin')
        for rec in self:
            mostrar = False
            if rec.requiere_factura and rec.state not in ESTADOS_LIBRES:
                pendientes = bool(rec._lineas_por_facturar())
                if rec.state == 'por_facturar':
                    # Siempre visible: si aún no hay líneas, al presionarlo se
                    # le indica al usuario que las agregue.
                    mostrar = True
                elif rec.state == 'realizada' or rec.politica_facturacion != 'al_final':
                    mostrar = pendientes
            rec.mostrar_boton_factura = mostrar
            rec.mostrar_boton_cortesia = (
                not es_admin and not rec.cortesia and not rec.cortesia_solicitada
                and rec.state not in ESTADOS_LIBRES + ('realizada',))

    def _compute_stock_move_count(self):
        # sudo: el personal de citas no necesita permisos de inventario.
        for rec in self:
            rec.stock_move_count = len(rec.sudo().stock_move_ids)

    def _lineas_por_consumir(self):
        return self.linea_ids.filtered(
            lambda l: l.product_id.type == 'consu' and not l.sudo().move_ids)

    @api.depends('linea_ids.product_id', 'linea_ids.move_ids')
    def _compute_consumo_pendiente(self):
        for rec in self:
            rec.consumo_pendiente = bool(rec._lineas_por_consumir())

    @api.depends('fecha_inicio', 'company_id.sv_cita_horas_recordatorio')
    def _compute_fecha_recordatorio(self):
        for rec in self:
            horas = rec.company_id.sv_cita_horas_recordatorio
            if rec.fecha_inicio and horas > 0:
                rec.fecha_recordatorio = rec.fecha_inicio - timedelta(hours=horas)
            else:
                rec.fecha_recordatorio = False

    @api.depends('name', 'partner_id.name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.name, rec.partner_id.name) if rec.partner_id else rec.name

    # ------------------------------------------------------------------------
    # Onchanges y restricciones
    # ------------------------------------------------------------------------
    @api.onchange('tipo_id', 'tipo_extra_ids')
    def _onchange_tipo_id(self):
        if not self.tipo_id:
            return
        tipos = (self.tipo_id | self.tipo_extra_ids)._origin
        self.duracion = sum(tipos.mapped('duracion'))
        # Se reemplazan las líneas que puso el tipo anterior (si aún no se
        # descontaron ni se facturaron) por las del nuevo tipo.
        comandos = [Command.unlink(l.id) for l in self.linea_ids
                    if l.desde_tipo and not l.consumido and not l.facturado]
        for tipo in tipos:
            for vals in self._preparar_lineas_tipo(tipo):
                comandos.append(Command.create(vals))
        if comandos:
            self.linea_ids = comandos

    @api.model
    def _preparar_lineas_tipo(self, tipo):
        lineas = []
        if tipo.product_id:
            lineas.append({'product_id': tipo.product_id.id, 'cantidad': 1.0,
                           'facturable': True, 'desde_tipo': True})
        if tipo.kit_id:
            lineas += tipo.kit_id._preparar_lineas_cita(desde_tipo=True)
        return lineas

    @api.constrains('duracion')
    def _check_duracion(self):
        for rec in self:
            if rec.duracion <= 0:
                raise ValidationError(_('La duración de la cita debe ser mayor a cero.'))

    def _serializar_agenda(self):
        """Evita que dos transacciones simultáneas agenden al mismo responsable.

        Cada transacción solo ve lo que ya estaba guardado cuando empezó, así que
        la búsqueda de traslapes no encuentra una cita que se está guardando en
        paralelo. Al tocar la fila del responsable, la segunda transacción espera
        a la primera y falla por concurrencia; Odoo la reintenta y entonces sí
        ve la cita ya guardada.
        """
        users = self.filtered(lambda r: r.state not in ESTADOS_LIBRES).user_id
        if users:
            self.env.cr.execute(
                'UPDATE res_users SET write_date = write_date WHERE id IN %s',
                [tuple(users.ids)], log_exceptions=False)

    @api.constrains('fecha_inicio', 'duracion', 'user_id', 'cabina_id', 'state')
    def _check_traslape(self):
        self._serializar_agenda()
        for rec in self:
            if rec.state in ESTADOS_LIBRES or not rec.fecha_inicio:
                continue
            base = [
                ('id', '!=', rec.id),
                ('state', 'not in', ESTADOS_LIBRES),
                ('fecha_inicio', '<', rec.fecha_fin),
                ('fecha_fin', '>', rec.fecha_inicio),
            ]
            choque = self.search(base + [('user_id', '=', rec.user_id.id)], limit=1)
            if choque:
                raise ValidationError(_(
                    'El responsable %(user)s ya tiene la cita %(cita)s en ese horario.',
                    user=rec.user_id.name, cita=choque.name))
            if rec.cabina_id:
                choque = self.search(base + [('cabina_id', '=', rec.cabina_id.id)], limit=1)
                if choque:
                    raise ValidationError(_(
                        'La cabina/estación %(cabina)s ya está ocupada por la cita '
                        '%(cita)s en ese horario.',
                        cabina=rec.cabina_id.name, cita=choque.name))

    # ------------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = self.env['ir.sequence'].next_by_code('sv.cita') or 'Nuevo'
        self._verificar_permiso_cortesia(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._verificar_permiso_cortesia([vals])
        if 'fecha_inicio' in vals and 'recordatorio_enviado' not in vals:
            vals['recordatorio_enviado'] = False
        res = super().write(vals)
        if 'fecha_seguimiento' in vals:
            self._programar_actividad_seguimiento()
        if vals.get('cortesia'):
            # Una cortesía ya no tiene nada que cobrar.
            self.filtered(lambda r: r.state == 'por_facturar')._marcar_realizada()
        return res

    def _verificar_permiso_cortesia(self, vals_list):
        if self.env.su or self.env.user.has_group('sv_citas.group_sv_citas_admin'):
            return
        if any(vals.get('cortesia') for vals in vals_list):
            raise AccessError(_('Solo un administrador de citas puede marcar una cita '
                                'como cortesía. Use el botón "Solicitar cortesía".'))

    @api.ondelete(at_uninstall=False)
    def _unlink_solo_borrador_cancelada(self):
        for rec in self:
            if rec.state not in ('borrador', 'cancelada'):
                raise UserError(_('Solo se pueden eliminar citas en borrador o canceladas.'))

    # ------------------------------------------------------------------------
    # Flujo de la cita
    # ------------------------------------------------------------------------
    def action_confirmar(self):
        for rec in self:
            if rec.requiere_factura:
                facturas = rec.sudo().factura_ids.filtered(lambda m: m.state != 'cancel')
                if rec.politica_facturacion == 'anticipado' and not facturas:
                    raise UserError(_('La cita %s se factura por anticipado: cree la '
                                      'factura antes de confirmarla.', rec.name))
                if (rec.company_id.sv_cita_exigir_pago and facturas
                        and rec.estado_pago != 'pagada'):
                    raise UserError(_('La factura de la cita %s aún no está pagada.', rec.name))
            rec.state = 'confirmada'
            if rec.company_id.sv_cita_correo_confirmacion:
                rec._enviar_plantilla('sv_citas.mail_template_cita_confirmada')

    def action_llegada(self):
        self.write({'state': 'en_espera', 'fecha_llegada': fields.Datetime.now()})

    def action_iniciar(self):
        ahora = fields.Datetime.now()
        for rec in self:
            rec.write({
                'state': 'en_curso',
                'fecha_inicio_atencion': ahora,
                'fecha_fin_atencion': False,
                'tiempo_espera': _horas_entre(rec.fecha_llegada, ahora),
                'tiempo_pausa': 0.0,
            })

    def action_pausar(self):
        self.write({'state': 'pausada', 'pausa_inicio': fields.Datetime.now()})

    def _acumular_pausa(self, ahora):
        for rec in self.filtered('pausa_inicio'):
            rec.write({
                'tiempo_pausa': rec.tiempo_pausa + _horas_entre(rec.pausa_inicio, ahora),
                'pausa_inicio': False,
            })

    def action_reanudar(self):
        self._acumular_pausa(fields.Datetime.now())
        self.write({'state': 'en_curso'})

    def action_finalizar(self):
        ahora = fields.Datetime.now()
        self._acumular_pausa(ahora)
        for rec in self:
            rec.write({
                'fecha_fin_atencion': ahora,
                'duracion_real': max(_horas_entre(rec.fecha_inicio_atencion, ahora)
                                     - rec.tiempo_pausa, 0.0),
            })
            rec._consumir_inventario()
            if rec._pendiente_de_facturar():
                rec.state = 'por_facturar'
            else:
                rec._marcar_realizada()

    def _pendiente_de_facturar(self):
        """La cita queda "Por facturar" si se cobra y tiene líneas sin facturar,
        o si todavía no tiene ninguna factura."""
        self.ensure_one()
        if not self.requiere_factura:
            return False
        facturas = self.sudo().factura_ids.filtered(lambda m: m.state != 'cancel')
        return bool(self._lineas_por_facturar()) or not facturas

    def action_realizada(self):
        self._marcar_realizada()

    def _marcar_realizada(self):
        for rec in self:
            vals = {'state': 'realizada'}
            dias = rec.tipo_id.dias_seguimiento or rec.company_id.sv_cita_dias_seguimiento
            if dias > 0 and not rec.fecha_seguimiento:
                vals['fecha_seguimiento'] = (rec.fecha_inicio + timedelta(days=dias)).date()
            rec.write(vals)

    def action_reabrir(self):
        if not self.env.user.has_group('sv_citas.group_sv_citas_admin'):
            raise AccessError(_('Solo un administrador de citas puede reabrir una cita.'))
        self.write({'state': 'en_curso'})

    def action_no_asistio(self):
        self.write({'state': 'no_asistio'})

    def action_cancelar(self):
        """Abre el asistente para indicar el motivo de cancelación."""
        return {
            'name': _('Cancelar cita'),
            'type': 'ir.actions.act_window',
            'res_model': 'sv.cita.cancelar.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'active_model': 'sv.cita', 'active_ids': self.ids},
        }

    def _cancelar(self, motivo=False, detalle=False):
        for rec in self:
            rec.write({
                'state': 'cancelada',
                'motivo_cancelacion_id': motivo and motivo.id,
                'detalle_cancelacion': detalle,
            })
            # Las facturas en borrador ya no tienen sentido.
            for factura in rec.sudo().factura_ids.filtered(lambda m: m.state == 'draft'):
                otras = factura.sv_cita_ids - rec
                if not otras:
                    factura.unlink()
                    continue
                # La factura también cobra otras citas de la visita: solo se
                # quita lo de esta.
                lineas = factura.invoice_line_ids.filtered(
                    lambda l: l.sv_cita_linea_id.cita_id == rec)
                factura.write({
                    'sv_cita_id': otras[0].id,
                    'invoice_origin': ', '.join(otras.mapped('name')),
                    'invoice_line_ids': [Command.delete(linea.id) for linea in lineas],
                })

    def action_borrador(self):
        self.write({
            'state': 'borrador',
            'motivo_cancelacion_id': False,
            'detalle_cancelacion': False,
            'fecha_llegada': False,
            'fecha_inicio_atencion': False,
            'fecha_fin_atencion': False,
            'pausa_inicio': False,
            'tiempo_espera': 0.0,
            'tiempo_pausa': 0.0,
            'duracion_real': 0.0,
        })

    def reprogramar(self, horas=0.0, user=False):
        """Mueve las citas `horas` horas (puede ser negativo) y opcionalmente
        las asigna a otro responsable."""
        for rec in self:
            vals = {}
            if horas:
                vals['fecha_inicio'] = rec.fecha_inicio + timedelta(hours=horas)
            if user:
                vals['user_id'] = user.id
            if vals:
                rec.write(vals)

    # ------------------------------------------------------------------------
    # Productos y kits
    # ------------------------------------------------------------------------
    def action_crear_kit(self):
        self.ensure_one()
        return {
            'name': _('Crear kit'),
            'type': 'ir.actions.act_window',
            'res_model': 'sv.cita.kit',
            'view_mode': 'form',
            'views': [(self.env.ref('sv_citas.view_sv_cita_kit_form_cita').id, 'form')],
            'target': 'new',
            'context': {'sv_kit_tipo_id': self.tipo_id.id, 'sv_cita_id': self.id},
        }

    def action_cargar_kit(self):
        for rec in self:
            if not rec.kit_id:
                raise UserError(_('Seleccione primero un kit.'))
            if rec.kit_cantidad <= 0:
                raise UserError(_('La cantidad de kits debe ser mayor a cero.'))
            rec.write({
                'linea_ids': [Command.create(v) for v in
                              rec.kit_id._preparar_lineas_cita(rec.kit_cantidad)],
                'kit_id': False,
                'kit_cantidad': 1,
            })

    # ------------------------------------------------------------------------
    # Inventario
    # ------------------------------------------------------------------------
    def _ubicaciones_consumo(self):
        """Devuelve (origen, destino de lo cobrado, destino del consumo interno)."""
        self.ensure_one()
        company = self.company_id.sudo()
        origen = company.sv_cita_ubicacion_origen_id
        if not origen:
            almacen = self.env['stock.warehouse'].sudo().search(
                [('company_id', '=', company.id)], limit=1)
            origen = almacen.lot_stock_id
        if not origen:
            raise UserError(_('Configure la ubicación de inventario de la que se toman '
                              'los productos de las citas (Citas > Configuración > Ajustes).'))
        venta = company.sv_cita_ubicacion_venta_id or self.env.ref('stock.stock_location_customers')
        consumo = (company.sv_cita_ubicacion_consumo_id
                   or self.env.ref('sv_citas.stock_location_consumo_citas', raise_if_not_found=False)
                   or venta)
        return origen, venta, consumo

    def _consumir_inventario(self):
        """Descuenta del inventario los productos físicos de la cita que aún no
        se han descontado. Lo cobrado al cliente sale hacia la ubicación de
        clientes y el consumo interno hacia la ubicación de consumo."""
        Move = self.env['stock.move'].sudo()
        MoveLine = self.env['stock.move.line'].sudo()
        for rec in self:
            lineas = rec._lineas_por_consumir()
            if not lineas:
                continue
            lineas._validar_lote()
            origen, venta, consumo = rec._ubicaciones_consumo()
            for linea in lineas:
                move = Move.create({
                    'name': '%s: %s' % (rec.name, linea.product_id.display_name),
                    'product_id': linea.product_id.id,
                    'product_uom': linea.product_uom_id.id,
                    'product_uom_qty': linea.cantidad,
                    'location_id': origen.id,
                    'location_dest_id': (venta if linea.facturable else consumo).id,
                    'origin': rec.name,
                    'partner_id': rec.partner_id.id,
                    'company_id': rec.company_id.id,
                    'sv_cita_id': rec.id,
                    'sv_cita_linea_id': linea.id,
                })
                # _action_confirm puede devolver otros movimientos (p. ej. si el
                # producto es un kit de fabricación que se descompone).
                moves = move._action_confirm(merge=False)
                moves.write({'sv_cita_id': rec.id, 'sv_cita_linea_id': linea.id})
                for m in moves:
                    if linea.lot_id and m.product_id == linea.product_id:
                        m.move_line_ids.unlink()
                        MoveLine.create(dict(m._prepare_move_line_vals(),
                                             quantity=m.product_uom_qty,
                                             product_uom_id=m.product_uom.id,
                                             lot_id=linea.lot_id.id))
                    else:
                        m._action_assign()
                        # Si no alcanza la existencia se fuerza la salida: la
                        # cita ya se realizó y el inventario debe reflejarlo.
                        m.quantity = m.product_uom_qty
                moves.picked = True
                moves._action_done()
            rec._message_log(body=_('Se descontaron del inventario: %s.',
                                    ', '.join(lineas.mapped('name'))))

    def action_consumir_inventario(self):
        self._consumir_inventario()

    def action_ver_movimientos(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('stock.stock_move_action')
        action['domain'] = [('sv_cita_id', '=', self.id)]
        action['context'] = {'create': False}
        return action

    # ------------------------------------------------------------------------
    # Facturación
    # ------------------------------------------------------------------------
    def _preparar_factura(self, lineas):
        self.ensure_one()
        return {
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'currency_id': self.currency_id.id,
            'invoice_origin': ', '.join((lineas.cita_id or self).sorted('fecha_inicio').mapped('name')),
            'invoice_user_id': self.user_id.id,
            'sv_cita_id': self.id,
            'invoice_line_ids': [Command.create(l._preparar_linea_factura()) for l in lineas],
        }

    def _citas_a_facturar(self):
        """Citas que se cobran junto con esta: las de la misma visita con la misma
        política de facturación."""
        self.ensure_one()
        citas = self._citas_visita().filtered(
            lambda c: c == self or (c.requiere_factura and c.state not in ESTADOS_LIBRES
                                    and c.politica_facturacion == self.politica_facturacion))
        if self.politica_facturacion == 'al_final':
            sin_terminar = (citas - self).filtered(
                lambda c: c.state not in ('por_facturar', 'realizada')
                and c._lineas_por_facturar())
            if sin_terminar:
                raise UserError(_(
                    'La visita se cobra en una sola factura y todavía falta terminar:\n'
                    '%s\n\nFinalice esas citas o, si el cliente no las tomó, cancélelas '
                    'o márquelas como "No asistió".',
                    '\n'.join('- %s: %s (%s)' % (c.name, c.servicios or c.asunto or '',
                                                 c.user_id.name) for c in sin_terminar)))
        return citas

    def action_crear_factura(self):
        self.ensure_one()
        if not self.requiere_factura:
            raise UserError(_('Esta cita no se factura (cortesía o política "No facturar").'))
        # Lo que se agregó después de terminar la cita también se entrega:
        # se descuenta del inventario antes de facturarlo.
        citas = self._citas_a_facturar()
        citas.filtered(lambda c: c.state in ('por_facturar', 'realizada'))._consumir_inventario()
        lineas = citas._lineas_por_facturar()
        if not lineas:
            raise UserError(_(
                'No hay productos o servicios pendientes de facturar. Agréguelos en la '
                'pestaña "Productos y servicios" (o asigne un servicio al tipo de cita '
                'para que se agregue automáticamente).'))
        factura = self.env['account.move'].with_company(self.company_id).create(
            self._preparar_factura(lineas))
        for cita in lineas.cita_id:
            cita._message_log(body=_('Factura creada: %s', factura._get_html_link()))
            if cita.state == 'por_facturar' and not cita._pendiente_de_facturar():
                cita._marcar_realizada()
            elif (cita.state == 'borrador' and cita.politica_facturacion == 'anticipado'
                  and not cita.company_id.sv_cita_exigir_pago):
                cita.action_confirmar()
        return self._accion_ver_facturas(factura)

    def _accion_ver_facturas(self, facturas):
        action = self.env['ir.actions.act_window']._for_xml_id('account.action_move_out_invoice_type')
        if len(facturas) == 1:
            action['views'] = [(self.env.ref('account.view_move_form').id, 'form')]
            action['res_id'] = facturas.id
        else:
            action['domain'] = [('id', 'in', facturas.ids)]
        action['context'] = {'default_move_type': 'out_invoice',
                             'default_partner_id': self.partner_id.id,
                             'default_sv_cita_id': self.id}
        return action

    def action_ver_facturas(self):
        self.ensure_one()
        return self._accion_ver_facturas(self.factura_ids)

    # ------------------------------------------------------------------------
    # Cortesías
    # ------------------------------------------------------------------------
    def action_solicitar_cortesia(self):
        admins = self.env.ref('sv_citas.group_sv_citas_admin').sudo().users.filtered(
            lambda u: not u.share and u.active)
        for rec in self:
            rec.cortesia_solicitada = True
            rec._message_log(body=_('%s solicitó que la cita sea una cortesía (sin cargo).',
                                    self.env.user.name))
            for admin in admins[:1]:
                rec.with_context(mail_activity_quick_update=True).activity_schedule(
                    'mail.mail_activity_data_todo', user_id=admin.id,
                    summary=_('Aprobar cortesía'))

    def _verificar_admin(self):
        if not (self.env.su or self.env.user.has_group('sv_citas.group_sv_citas_admin')):
            raise AccessError(_('Solo un administrador de citas puede hacer esta operación.'))

    def _cerrar_actividad_cortesia(self, feedback):
        self.activity_ids.filtered(
            lambda a: a.summary == _('Aprobar cortesía')).action_feedback(feedback=feedback)

    def action_aprobar_cortesia(self):
        self._verificar_admin()
        self.write({'cortesia': True, 'cortesia_solicitada': False})
        self._message_log(body=_('Cortesía aprobada.'))
        self._cerrar_actividad_cortesia(_('Aprobada'))

    def action_rechazar_cortesia(self):
        self._verificar_admin()
        self.write({'cortesia_solicitada': False})
        self._message_log(body=_('Cortesía rechazada.'))
        self._cerrar_actividad_cortesia(_('Rechazada'))

    # ------------------------------------------------------------------------
    # Correo, impresión y seguimiento
    # ------------------------------------------------------------------------
    def _enviar_plantilla(self, plantilla):
        """Envía la plantilla (registro o xmlid) a los clientes que tienen correo
        y deja el mensaje en el historial de la cita."""
        if isinstance(plantilla, str):
            plantilla = self.env.ref(plantilla, raise_if_not_found=False)
        if not plantilla:
            return
        for rec in self.filtered(lambda r: r.partner_id.email):
            # Odoo no notifica al autor de un mensaje; si quien agenda o cancela es
            # el propio cliente (desde el sitio web), igual debe recibir el correo.
            es_cliente = self.env.user.partner_id == rec.partner_id
            try:
                rec.with_context(mail_notify_author=es_cliente).message_post_with_source(
                    plantilla, message_type='comment', subtype_xmlid='mail.mt_comment')
            except UserError as error:
                # Un correo mal configurado no debe impedir confirmar o cancelar.
                rec._message_log(body=_('No se pudo enviar el correo "%(plantilla)s": %(error)s',
                                        plantilla=plantilla.name, error=error))

    def action_enviar_correo(self):
        self.ensure_one()
        plantilla = self.env.ref('sv_citas.mail_template_cita_confirmada', raise_if_not_found=False)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_model': 'sv.cita',
                'default_res_ids': self.ids,
                'default_template_id': plantilla.id if plantilla else False,
                'default_composition_mode': 'comment',
                'force_email': True,
            },
        }

    def action_imprimir(self):
        return self.env.ref('sv_citas.action_report_cita').report_action(self)

    def action_agendar_siguiente(self):
        self.ensure_one()
        if self.fecha_seguimiento:
            hora = fields.Datetime.context_timestamp(self, self.fecha_inicio).time()
            inicio_local = datetime.combine(self.fecha_seguimiento, hora)
            # Se pasa a UTC respetando la zona horaria del usuario.
            desfase = fields.Datetime.context_timestamp(self, self.fecha_inicio).utcoffset()
            inicio = inicio_local - desfase
        else:
            inicio = self.fecha_inicio + timedelta(days=7)
        return {
            'name': _('Agendar siguiente cita'),
            'type': 'ir.actions.act_window',
            'res_model': 'sv.cita',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {
                'default_partner_id': self.partner_id.id,
                'default_tipo_id': self.tipo_id.id,
                'default_tipo_extra_ids': self.tipo_extra_ids.ids,
                'default_user_id': self.user_id.id,
                'default_cabina_id': self.cabina_id.id,
                'default_duracion': self.duracion,
                'default_fecha_inicio': fields.Datetime.to_string(inicio),
                'default_cita_origen_id': self.id,
            },
        }

    def _programar_actividad_seguimiento(self):
        tipo_defecto = self.env.ref('mail.mail_activity_data_call', raise_if_not_found=False)
        for rec in self:
            if not rec.fecha_seguimiento:
                continue
            tipo = rec.company_id.sudo().sv_cita_tipo_actividad_id or tipo_defecto
            if not tipo:
                continue
            limite = rec.fecha_seguimiento - timedelta(days=1)
            existente = rec.activity_ids.filtered(
                lambda a: a.activity_type_id == tipo and a.user_id == rec.user_id)
            if existente:
                existente.date_deadline = limite
            else:
                rec.with_context(mail_activity_quick_update=True).activity_schedule(
                    activity_type_id=tipo.id, date_deadline=limite, user_id=rec.user_id.id,
                    summary=_('Contactar al cliente para su próxima visita'))

    # ------------------------------------------------------------------------
    # Tareas programadas
    # ------------------------------------------------------------------------
    @api.model
    def _cron_enviar_recordatorios(self):
        ahora = fields.Datetime.now()
        citas = self.search([
            ('recordatorio_enviado', '=', False),
            ('state', 'in', ('borrador', 'confirmada')),
            ('fecha_inicio', '>', ahora),
            ('fecha_recordatorio', '!=', False),
            ('fecha_recordatorio', '<=', ahora),
        ])
        citas._enviar_plantilla('sv_citas.mail_template_cita_recordatorio')
        citas.write({'recordatorio_enviado': True})
        return citas

    @api.model
    def _cron_cerrar_vencidas(self):
        """Las citas de días anteriores que nunca se confirmaron se cancelan y
        las confirmadas a las que el cliente no llegó se marcan "No asistió"."""
        hoy = datetime.combine(fields.Date.context_today(self), time.min)
        base = [('fecha_inicio', '<', hoy), ('company_id.sv_cita_cerrar_vencidas', '=', True)]
        self.search(base + [('state', '=', 'borrador')])._cancelar(
            detalle=_('Cancelada automáticamente: la cita venció sin confirmarse.'))
        self.search(base + [('state', '=', 'confirmada')]).action_no_asistio()
