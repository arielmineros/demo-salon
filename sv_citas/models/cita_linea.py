# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Campos que ya no se pueden cambiar una vez que la línea se descontó del
# inventario o se facturó.
CAMPOS_BLOQUEO_CONSUMO = {'product_id', 'cantidad', 'product_uom_id', 'lot_id'}
CAMPOS_BLOQUEO_FACTURA = {'product_id', 'cantidad', 'product_uom_id', 'price_unit',
                          'descuento', 'tax_ids', 'facturable'}


class SvCitaLinea(models.Model):
    _name = 'sv.cita.linea'
    _description = 'Producto o servicio de una cita'
    _order = 'cita_id, sequence, id'

    cita_id = fields.Many2one('sv.cita', string='Cita', required=True,
                              ondelete='cascade', index=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    company_id = fields.Many2one(related='cita_id.company_id', store=True, index=True,
                                 precompute=True)
    currency_id = fields.Many2one(related='cita_id.currency_id')
    product_id = fields.Many2one('product.product', string='Producto/Servicio',
                                 required=True, check_company=True)
    product_type = fields.Selection(related='product_id.type')
    tracking = fields.Selection(related='product_id.tracking')
    name = fields.Char(string='Descripción', compute='_compute_name',
                       store=True, readonly=False, precompute=True)
    cantidad = fields.Float(string='Cantidad', default=1.0, required=True,
                            digits='Product Unit of Measure')
    product_uom_category_id = fields.Many2one(related='product_id.uom_id.category_id')
    product_uom_id = fields.Many2one(
        'uom.uom', string='Unidad', compute='_compute_product_uom_id',
        store=True, readonly=False, precompute=True,
        domain="[('category_id', '=', product_uom_category_id)]")
    price_unit = fields.Float(string='Precio', digits='Product Price',
                              compute='_compute_price_unit', store=True,
                              readonly=False, precompute=True)
    descuento = fields.Float(string='Desc. (%)', digits='Discount')
    tax_ids = fields.Many2many('account.tax', string='Impuestos',
                               compute='_compute_tax_ids', store=True,
                               readonly=False, precompute=True,
                               domain="[('type_tax_use', '=', 'sale')]",
                               check_company=True)
    price_subtotal = fields.Monetary(string='Subtotal', compute='_compute_montos',
                                     store=True)
    price_tax = fields.Monetary(string='Monto de impuestos', compute='_compute_montos',
                                store=True)
    price_total = fields.Monetary(string='Total', compute='_compute_montos', store=True)
    facturable = fields.Boolean(
        string='Cobrar', default=True,
        help='Desmarque para registrar un consumo interno (por ejemplo, insumos '
             'usados en el servicio): se descuenta del inventario pero no se factura.')
    desde_tipo = fields.Boolean(
        string='Agregada por el tipo de cita', readonly=True, copy=False,
        help='Técnico: la línea se agregó automáticamente al elegir el tipo de '
             'cita y se reemplaza si se cambia el tipo.')
    lot_id = fields.Many2one(
        'stock.lot', string='Lote/Serie', check_company=True,
        domain="[('product_id', '=', product_id)]")
    move_ids = fields.One2many('stock.move', 'sv_cita_linea_id',
                               string='Movimientos de inventario', readonly=True)
    consumido = fields.Boolean(string='Descontado del inventario',
                               compute='_compute_consumido', store=True)
    factura_linea_ids = fields.One2many('account.move.line', 'sv_cita_linea_id',
                                        string='Líneas de factura', readonly=True,
                                        groups='account.group_account_invoice')
    facturado = fields.Boolean(string='Facturado', compute='_compute_facturado',
                               store=True)

    @api.depends('product_id')
    def _compute_name(self):
        for linea in self:
            if linea.product_id:
                linea.name = linea.product_id.display_name

    @api.depends('product_id')
    def _compute_product_uom_id(self):
        for linea in self:
            if not linea.product_uom_id or linea.product_uom_id.category_id != linea.product_id.uom_id.category_id:
                linea.product_uom_id = linea.product_id.uom_id

    @api.depends('product_id', 'product_uom_id', 'cantidad', 'cita_id.pricelist_id')
    def _compute_price_unit(self):
        for linea in self:
            # No recalcular el precio de lo que ya se facturó.
            if linea.facturado:
                continue
            if not linea.product_id:
                linea.price_unit = 0.0
                continue
            cita = linea.cita_id
            uom = linea.product_uom_id or linea.product_id.uom_id
            if cita.pricelist_id:
                linea.price_unit = cita.pricelist_id._get_product_price(
                    linea.product_id, linea.cantidad or 1.0, uom=uom,
                    date=cita.fecha_inicio or fields.Datetime.now())
            else:
                linea.price_unit = linea.product_id.uom_id._compute_price(
                    linea.product_id.lst_price, uom)

    @api.depends('product_id', 'cita_id.partner_id', 'company_id')
    def _compute_tax_ids(self):
        FiscalPosition = self.env['account.fiscal.position']
        for linea in self:
            if linea.facturado:
                continue
            company = linea.company_id or linea.cita_id.company_id or self.env.company
            taxes = linea.product_id.taxes_id._filter_taxes_by_company(company)
            partner = linea.cita_id.partner_id
            if partner and taxes:
                fpos = FiscalPosition.with_company(company)._get_fiscal_position(partner)
                taxes = fpos.map_tax(taxes)
            linea.tax_ids = taxes

    @api.depends('cantidad', 'price_unit', 'descuento', 'tax_ids', 'currency_id')
    def _compute_montos(self):
        for linea in self:
            precio = linea.price_unit * (1.0 - (linea.descuento or 0.0) / 100.0)
            res = linea.tax_ids.compute_all(
                precio, currency=linea.currency_id or None, quantity=linea.cantidad,
                product=linea.product_id, partner=linea.cita_id.partner_id)
            linea.price_subtotal = res['total_excluded']
            linea.price_total = res['total_included']
            linea.price_tax = res['total_included'] - res['total_excluded']

    @api.depends('move_ids.state')
    def _compute_consumido(self):
        for linea in self:
            linea.consumido = any(m.state == 'done' for m in linea.sudo().move_ids)

    @api.depends('factura_linea_ids.parent_state')
    def _compute_facturado(self):
        for linea in self:
            linea.facturado = any(
                l.parent_state != 'cancel' for l in linea.sudo().factura_linea_ids)

    @api.onchange('product_id')
    def _onchange_product_id_lote(self):
        if self.lot_id and self.lot_id.product_id != self.product_id:
            self.lot_id = False

    def _validar_lote(self):
        for linea in self:
            if linea.tracking in ('lot', 'serial') and not linea.lot_id:
                raise UserError(_(
                    'El producto "%(producto)s" de la cita %(cita)s se controla por '
                    'lote/serie: indique el lote antes de descontarlo del inventario.',
                    producto=linea.product_id.display_name, cita=linea.cita_id.name))
            if linea.tracking == 'serial' and linea.cantidad != 1:
                raise UserError(_(
                    'El producto "%s" se controla por número de serie: registre una '
                    'línea por cada unidad.', linea.product_id.display_name))

    def write(self, vals):
        if not self.env.su:
            campos = set(vals)
            for linea in self:
                if linea.consumido and campos & CAMPOS_BLOQUEO_CONSUMO:
                    raise UserError(_(
                        'La línea "%s" ya se descontó del inventario y no se puede '
                        'modificar.', linea.name))
                if linea.facturado and campos & CAMPOS_BLOQUEO_FACTURA:
                    raise UserError(_(
                        'La línea "%s" ya se facturó y no se puede modificar.', linea.name))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_excepto_consumido_facturado(self):
        for linea in self:
            if linea.consumido or linea.facturado:
                raise UserError(_(
                    'No se puede eliminar la línea "%s" porque ya se descontó del '
                    'inventario o se facturó.', linea.name))

    def _preparar_linea_factura(self):
        self.ensure_one()
        return {
            'product_id': self.product_id.id,
            'name': self.name,
            'quantity': self.cantidad,
            'product_uom_id': self.product_uom_id.id,
            'price_unit': self.price_unit,
            'discount': self.descuento,
            'tax_ids': [fields.Command.set(self.tax_ids.ids)],
            'sv_cita_linea_id': self.id,
        }
