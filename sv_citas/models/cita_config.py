# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class SvCitaCabina(models.Model):
    _name = 'sv.cita.cabina'
    _description = 'Cabina o estación de atención'
    _order = 'sequence, name'

    name = fields.Char(string='Nombre', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)


class SvCitaMotivoCancelacion(models.Model):
    _name = 'sv.cita.motivo.cancelacion'
    _description = 'Motivo de cancelación de cita'
    _order = 'sequence, name'

    name = fields.Char(string='Motivo', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)


class SvCitaKit(models.Model):
    _name = 'sv.cita.kit'
    _description = 'Kit de productos para citas'
    _order = 'sequence, name'

    name = fields.Char(string='Nombre', required=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)
    descripcion = fields.Text(string='Descripción')
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)
    linea_ids = fields.One2many('sv.cita.kit.linea', 'kit_id', string='Productos',
                                copy=True)
    # Es la otra cara de sv.cita.tipo.kit_id. No es One2many porque al quitar una
    # etiqueta el cliente web borraría el tipo de cita en vez de desvincularlo.
    tipo_ids = fields.Many2many(
        'sv.cita.tipo', string='Servicios que lo usan', compute='_compute_tipo_ids',
        inverse='_inverse_tipo_ids', readonly=False,
        default=lambda self: self._default_tipo_ids(),
        help='Al agendar cualquiera de estos servicios, los productos del kit se '
             'cargan solos a la cita. Cada servicio puede tener un solo kit.')

    def _default_tipo_ids(self):
        """Servicio desde el que se crea el kit, si todavía no tiene uno."""
        tipo = self.env['sv.cita.tipo'].browse(self.env.context.get('sv_kit_tipo_id') or [])
        return tipo.exists().filtered(lambda t: not t.kit_id)

    def _compute_tipo_ids(self):
        tipos = self.env['sv.cita.tipo'].search([('kit_id', 'in', self.ids)])
        for kit in self:
            kit.tipo_ids = tipos.filtered(lambda t: t.kit_id == kit._origin)

    def _inverse_tipo_ids(self):
        for kit in self:
            elegidos = kit.tipo_ids
            actuales = self.env['sv.cita.tipo'].search([('kit_id', '=', kit.id)])
            (actuales - elegidos).kit_id = False
            (elegidos - actuales).kit_id = kit

    @api.onchange('tipo_ids')
    def _onchange_tipo_ids(self):
        ocupados = self.tipo_ids._origin.filtered(
            lambda t: t.kit_id and t.kit_id != self._origin)
        if ocupados:
            return {'warning': {
                'title': _('El servicio ya tiene un kit'),
                'message': _('Al guardar, este kit reemplazará al que usan ahora: %s.',
                             ', '.join('%s (%s)' % (t.name, t.kit_id.name) for t in ocupados)),
            }}

    def action_usar_en_cita(self):
        """Deja el kit recién creado elegido en la cita desde la que se abrió."""
        self.ensure_one()
        self.env['sv.cita'].browse(self.env.context.get('sv_cita_id')).exists().kit_id = self
        return {'type': 'ir.actions.act_window_close'}

    def _preparar_lineas_cita(self, multiplicador=1.0, desde_tipo=False):
        """Valores de sv.cita.linea para cargar este kit en una cita."""
        self.ensure_one()
        return [{
            'product_id': linea.product_id.id,
            'product_uom_id': linea.product_uom_id.id,
            'cantidad': linea.cantidad * multiplicador,
            'facturable': linea.facturable,
            'desde_tipo': desde_tipo,
        } for linea in self.linea_ids]


class SvCitaKitLinea(models.Model):
    _name = 'sv.cita.kit.linea'
    _description = 'Producto de kit'
    _order = 'sequence, id'

    kit_id = fields.Many2one('sv.cita.kit', string='Kit', required=True,
                             ondelete='cascade', index=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    product_id = fields.Many2one('product.product', string='Producto', required=True)
    product_uom_category_id = fields.Many2one(related='product_id.uom_id.category_id')
    product_uom_id = fields.Many2one(
        'uom.uom', string='Unidad', compute='_compute_product_uom_id',
        store=True, readonly=False, precompute=True,
        domain="[('category_id', '=', product_uom_category_id)]")
    cantidad = fields.Float(string='Cantidad', default=1.0,
                            digits='Product Unit of Measure', required=True)
    facturable = fields.Boolean(
        string='Cobrar al cliente', default=False,
        help='Si no se marca, el producto se descuenta del inventario como '
             'consumo interno pero no se incluye en la factura.')

    @api.depends('product_id')
    def _compute_product_uom_id(self):
        for linea in self:
            linea.product_uom_id = linea.product_id.uom_id
