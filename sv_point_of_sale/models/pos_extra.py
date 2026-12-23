# -*- coding: utf-8 -*-
import json
import logging
from collections import defaultdict

from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class SvExtraCatalog(models.Model):
    """Catálogo de extras: cada extra se configura una sola vez (precio e
    ingrediente) y se asigna a los productos que lo ofrecen. Al cambiar el
    precio aquí se actualiza en todos los productos."""
    _name = 'sv.extra.catalog'
    _description = 'Catálogo de extras del POS'
    _order = 'sequence, name'

    name = fields.Char(string='Extra', required=True, translate=True)
    sequence = fields.Integer(default=10)
    price = fields.Float(string='Precio adicional', digits='Product Price', default=0.0,
                         help='Lo que se cobra de más por este extra, en todos los productos que lo ofrecen.')
    ingredient_id = fields.Many2one(
        'product.product', string='Ingrediente', domain=[('type', '=', 'consu')],
        help='Ingrediente que se descuenta del inventario cada vez que se vende este extra.')
    qty = fields.Float(string='Cantidad', default=1.0, help='Cantidad del ingrediente que consume cada extra.')
    active = fields.Boolean(default=True)
    product_tmpl_ids = fields.Many2many(
        'product.template', 'sv_extra_catalog_product_rel', 'catalog_id', 'tmpl_id',
        string='Se ofrece en', help='Productos a los que se les puede agregar este extra.')
    product_count = fields.Integer(string='Productos', compute='_compute_product_count')
    extra_ids = fields.One2many('sv.product.extra', 'catalog_id', string='Extras por producto')

    @api.depends('product_tmpl_ids')
    def _compute_product_count(self):
        for catalog in self:
            catalog.product_count = len(catalog.product_tmpl_ids)

    product_domain = fields.Char(compute='_compute_product_domain')

    @api.depends('ingredient_id')
    def _compute_product_domain(self):
        for catalog in self:
            catalog.product_domain = json.dumps(catalog._product_domain())

    def _product_domain(self):
        """Productos donde se puede ofrecer: los que llevan el ingrediente en su
        receta (o los marcados como 'cualquier ingrediente')."""
        self.ensure_one()
        if not self.ingredient_id:
            return [('available_in_pos', '=', True)]
        return [
            ('available_in_pos', '=', True),
            '|', ('sv_extras_any_ingredient', '=', True),
            ('bom_ids.bom_line_ids.product_id', '=', self.ingredient_id.id),
        ]

    @api.onchange('ingredient_id')
    def _onchange_ingredient_id(self):
        for catalog in self:
            if catalog.ingredient_id and not catalog.name:
                catalog.name = 'Extra %s' % (catalog.ingredient_id.name or '').strip()
            if catalog.ingredient_id:
                allowed = self.env['product.template'].search(catalog._product_domain())
                catalog.product_tmpl_ids = catalog.product_tmpl_ids & allowed

    @api.constrains('ingredient_id', 'product_tmpl_ids')
    def _check_products_use_ingredient(self):
        if self.env.context.get('sv_skip_ingredient_check'):
            return
        for catalog in self:
            if not catalog.ingredient_id:
                continue
            allowed = self.env['product.template'].search(catalog._product_domain())
            invalid = catalog.product_tmpl_ids - allowed
            if invalid:
                raise ValidationError(
                    'El ingrediente "%s" no está en la receta de: %s.'
                    % (catalog.ingredient_id.display_name, ', '.join(invalid.mapped('name'))))

    # ── Sincronización con los extras de cada producto (lo que lee el POS) ──

    def _sync_products(self):
        """Deja un extra por producto asignado (y quita los de productos que ya no lo tienen)."""
        Extra = self.env['sv.product.extra'].with_context(active_test=False)
        for catalog in self:
            existing = Extra.search([('catalog_id', '=', catalog.id)])
            wanted = catalog.product_tmpl_ids
            vals = catalog._extra_values()
            by_tmpl = {e.product_tmpl_id.id: e for e in existing}
            for tmpl in wanted:
                if tmpl.id in by_tmpl:
                    by_tmpl[tmpl.id].write(vals)
                else:
                    Extra.create({**vals, 'product_tmpl_id': tmpl.id, 'catalog_id': catalog.id})
            (existing.filtered(lambda e: e.product_tmpl_id not in wanted)).unlink()

    def _extra_values(self):
        self.ensure_one()
        return {
            'name': self.name,
            'price': self.price,
            'ingredient_id': self.ingredient_id.id,
            'qty': self.qty,
            'sequence': self.sequence,
            'active': self.active,
        }

    @api.model_create_multi
    def create(self, vals_list):
        catalogs = super().create(vals_list)
        catalogs._sync_products()
        return catalogs

    def write(self, vals):
        result = super().write(vals)
        if set(vals) & {'name', 'price', 'ingredient_id', 'qty', 'sequence', 'active', 'product_tmpl_ids'}:
            self._sync_products()
        return result

    @api.model
    def import_from_products(self):
        """Convierte los extras que ya estaban configurados producto por producto
        en extras del catálogo (los iguales en nombre, precio, ingrediente y
        cantidad se juntan en uno). Los extras con otro precio quedan aparte."""
        Extra = self.env['sv.product.extra']
        loose = Extra.search([('catalog_id', '=', False)])
        groups = defaultdict(lambda: self.env['sv.product.extra'])
        for extra in loose:
            key = (extra.name, round(extra.price, 4), extra.ingredient_id.id, round(extra.qty, 4))
            groups[key] |= extra
        created = 0
        for (name, price, ingredient_id, qty), extras in groups.items():
            catalog = self.with_context(sv_skip_ingredient_check=True).create({
                'name': name,
                'price': price,
                'ingredient_id': ingredient_id,
                'qty': qty,
                'product_tmpl_ids': [Command.set(extras.mapped('product_tmpl_id').ids)],
            })
            # create() ya dejó un extra por producto; los sueltos de antes sobran
            extras.exists().unlink()
            created += 1
        return {
            'type': 'ir.actions.act_window',
            'name': 'Extras',
            'res_model': 'sv.extra.catalog',
            'view_mode': 'list,form',
            'target': 'current',
        }


class SvProductExtra(models.Model):
    """Extra que el cliente puede agregar a un producto en el POS (extra queso,
    tocino...). Tiene un precio adicional y, opcionalmente, el ingrediente que
    consume del inventario."""
    _name = 'sv.product.extra'
    _description = 'Extra de producto para el POS'
    _inherit = ['pos.load.mixin']
    _order = 'product_tmpl_id, sequence, id'

    product_tmpl_id = fields.Many2one('product.template', string='Producto', required=True, ondelete='cascade', index=True)
    # Id de la plantilla como entero: en algunas versiones de Odoo 18 el POS no
    # carga product.template y no resuelve relaciones hacia él.
    tmpl_id = fields.Integer(string='Id de plantilla', compute='_compute_tmpl_id', store=True)
    catalog_id = fields.Many2one(
        'sv.extra.catalog', string='Del catálogo', ondelete='cascade', index=True, copy=False,
        help='Si viene del catálogo de extras, nombre, precio e ingrediente se cambian allá.')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Extra', required=True, translate=True)
    price = fields.Float(string='Precio adicional', digits='Product Price', default=0.0,
                         help='Se suma al precio de la línea (con los impuestos del producto).')
    ingredient_id = fields.Many2one(
        'product.product', string='Ingrediente',
        help='Ingrediente que se descuenta del inventario al vender este extra.')
    qty = fields.Float(string='Cantidad', default=1.0,
                       help='Cantidad del ingrediente que consume cada extra.')
    active = fields.Boolean(default=True)

    @api.onchange('ingredient_id')
    def _onchange_ingredient_id(self):
        """Al elegir el ingrediente se propone el nombre del extra."""
        for extra in self:
            if extra.ingredient_id and not extra.name:
                extra.name = 'Extra %s' % (extra.ingredient_id.name or '').strip()

    @api.depends('product_tmpl_id')
    def _compute_tmpl_id(self):
        for extra in self:
            extra.tmpl_id = extra.product_tmpl_id.id

    # ── Carga en el POS ──────────────────────────────────────────────────────

    @api.model
    def _load_pos_data_fields(self, config_id):
        return ['id', 'name', 'price', 'tmpl_id', 'ingredient_id', 'qty', 'sequence']

    @api.model
    def _load_pos_data_domain(self, data):
        tmpl_ids = list({p['product_tmpl_id'] for p in data['product.product']['data']})
        return [('tmpl_id', 'in', tmpl_ids)]

    # ── Stock de los ingredientes de los extras (para validar en el POS) ──────

    @api.model
    def get_pos_extras_stock(self, config_id=None):
        """{extra_id: {ingredient_id, ingredient_name, qty, qty_available, virtual_available}}
        con el stock de la ubicación del punto de venta."""
        config = self.env['pos.config'].browse(config_id) if config_id else self.env['pos.config']
        location = config.picking_type_id.default_location_src_id if config else False
        extras = self.search([('ingredient_id', '!=', False)])
        result = {}
        for extra in extras:
            ingredient = extra.ingredient_id
            if location:
                ingredient = ingredient.with_context(location=location.id)
            result[extra.id] = {
                'ingredient_id': extra.ingredient_id.id,
                'ingredient_name': extra.ingredient_id.display_name,
                'qty': extra.qty,
                'qty_available': ingredient.qty_available,
                'virtual_available': ingredient.virtual_available,
            }
        return result


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    sv_extra_ids = fields.One2many('sv.product.extra', 'product_tmpl_id', string='Extras del POS')
    sv_extra_catalog_ids = fields.Many2many(
        'sv.extra.catalog', 'sv_extra_catalog_product_rel', 'tmpl_id', 'catalog_id',
        string='Extras disponibles', help='Extras del catálogo que se pueden agregar a este producto.')
    sv_recipe_ingredient_ids = fields.Many2many(
        'product.product', compute='_compute_sv_recipe_ingredient_ids', string='Ingredientes de la receta')
    sv_extras_any_ingredient = fields.Boolean(
        string='Ingredientes fuera de la receta',
        help='Al crear un extra solo se ofrecen los ingredientes de la receta del producto. '
             'Márcalo para poder elegir cualquier producto (por ejemplo, un extra que la receta no lleva).')


    @api.model_create_multi
    def create(self, vals_list):
        templates = super().create(vals_list)
        if any('sv_extra_catalog_ids' in vals for vals in vals_list):
            templates.sv_extra_catalog_ids._sync_products()
        return templates

    def write(self, vals):
        before = self.sv_extra_catalog_ids if 'sv_extra_catalog_ids' in vals else self.env['sv.extra.catalog']
        result = super().write(vals)
        if 'sv_extra_catalog_ids' in vals:
            (before | self.sv_extra_catalog_ids)._sync_products()
        return result

    @api.depends('sv_extras_any_ingredient', 'bom_ids.bom_line_ids.product_id')
    def _compute_sv_recipe_ingredient_ids(self):
        """Ingredientes que se ofrecen al crear un extra: los componentes de las
        recetas del producto (sin servicios). Si el producto permite ingredientes
        fuera de la receta, cualquier producto consumible."""
        anything = None
        for tmpl in self:
            if tmpl.sv_extras_any_ingredient:
                if anything is None:
                    anything = self.env['product.product'].search([('type', '=', 'consu')])
                tmpl.sv_recipe_ingredient_ids = anything
                continue
            ingredients = tmpl.bom_ids.bom_line_ids.mapped('product_id')
            tmpl.sv_recipe_ingredient_ids = ingredients.filtered(lambda p: p.type != 'service')


class PosSession(models.Model):
    _inherit = 'pos.session'

    @api.model
    def _load_pos_data_models(self, config_id):
        models_list = super()._load_pos_data_models(config_id)
        if 'sv.product.extra' not in models_list:
            models_list.append('sv.product.extra')
        return models_list


class PosOrderLine(models.Model):
    _inherit = 'pos.order.line'

    sv_extras = fields.Text(
        string='Extras', copy=False,
        help='Extras elegidos en el POS para esta línea (JSON: id, nombre, precio, ingrediente, cantidad).')

    @api.model
    def _load_pos_data_fields(self, config_id):
        fields_list = super()._load_pos_data_fields(config_id)
        if 'sv_extras' not in fields_list:
            fields_list.append('sv_extras')
        return fields_list

    def _sv_authoritative_extras(self):
        """Extras de la línea validados contra la base: existen y son del producto."""
        self.ensure_one()
        ids = [e.get('id') for e in self._sv_extras_list() if e.get('id')]
        if not ids:
            return self.env['sv.product.extra']
        tmpl_id = self.product_id.product_tmpl_id.id
        return self.env['sv.product.extra'].sudo().browse(ids).exists().filtered(lambda e: e.tmpl_id == tmpl_id)

    def _sv_extras_list(self):
        self.ensure_one()
        try:
            data = json.loads(self.sv_extras or '[]')
        except ValueError:
            return []
        return data if isinstance(data, list) else []


class PosOrder(models.Model):
    _inherit = 'pos.order'

    def _sv_create_extras_picking(self):
        """Descuenta del inventario los ingredientes de los extras vendidos.

        El picking normal de la orden solo conoce el producto de cada línea (y
        su receta); los extras se descuentan acá con un picking propio."""
        self.ensure_one()
        totals = defaultdict(float)
        for line in self.lines:
            # Ingrediente y cantidad salen de la base, no de lo que mande el cliente
            for extra in line._sv_authoritative_extras():
                if extra.ingredient_id:
                    totals[extra.ingredient_id.id] += (extra.qty or 1.0) * line.qty
        totals = {pid: qty for pid, qty in totals.items() if qty}
        if not totals:
            return
        picking_type = self.config_id.picking_type_id
        src = picking_type.default_location_src_id
        dest = self.env.ref('stock.stock_location_customers')
        products = self.env['product.product'].browse(list(totals))
        moves_vals = []
        for product in products:
            if product.type != 'consu':
                continue
            moves_vals.append(Command.create({
                'name': f'{self.name}: extras',
                'product_id': product.id,
                'product_uom': product.uom_id.id,
                'product_uom_qty': totals[product.id],
                'location_id': src.id,
                'location_dest_id': dest.id,
            }))
        if not moves_vals:
            return
        picking = self.env['stock.picking'].sudo().create({
            'picking_type_id': picking_type.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'origin': f'{self.name} (extras)',
            'company_id': self.company_id.id,
            'move_ids': moves_vals,
        })
        picking.action_confirm()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking._action_done()
        return picking

    def _compute_line_price(self, line):
        """Kiosko (Odoo reciente): al recalcular los precios de la orden se
        descarta el precio extra enviado por el cliente. Se vuelve a sumar el de
        los extras, tomado de la base (no de lo que mande el kiosko)."""
        parent = getattr(super(), '_compute_line_price', None)
        if parent:
            parent(line)
        extras = line._sv_authoritative_extras()
        if extras:
            line.price_unit += sum(extras.mapped('price'))
            # El total de la orden se arma con los subtotales de las líneas
            currency = line.order_id.currency_id or line.order_id.company_id.currency_id
            price = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            totals = line.tax_ids.compute_all(price, currency, line.qty, product=line.product_id)
            line.price_subtotal = totals['total_excluded']
            line.price_subtotal_incl = totals['total_included']

    @api.model
    def _check_pos_order_lines(self, pos_config, order, line, fiscal_position_id):
        """Kiosko (Odoo reciente): solo deja pasar una lista fija de campos de
        cada línea. Se agregan la nota ("Sin: Cebolla; + Extra queso") y los
        extras elegidos en el selector del kiosko."""
        parent = getattr(super(), '_check_pos_order_lines', None)
        result = parent(pos_config, order, line, fiscal_position_id) if parent else []
        if (
            result
            and result[0] in (Command.CREATE, Command.UPDATE)
            and len(result) > 2
            and isinstance(result[2], dict)
            and len(line) > 2
            and isinstance(line[2], dict)
        ):
            for key in ('note', 'sv_extras'):
                if line[2].get(key):
                    result[2][key] = line[2][key]
        return result

