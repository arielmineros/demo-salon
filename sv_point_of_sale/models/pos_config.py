from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.osv.expression import OR

class PosConfig(models.Model):
    _inherit = 'pos.config'

    sv_fpos_por_documento = fields.Json(
        compute='_compute_sv_fpos_por_documento',
        help='Posición fiscal de cada tipo de documento del POS por código MH '
             '({"01": id, "03": id}); el POS la aplica al elegir Factura o CCF.')

    @api.depends('facturas_pos.fe_tipo_doc_id', 'facturas_pos.fe_tipo_posicion_fiscal_id')
    def _compute_sv_fpos_por_documento(self):
        # Mismo criterio que pos.order._prepare_invoice_vals: el primer
        # documento de facturas_pos con ese código.
        for config in self:
            mapa = {}
            for doc in config.facturas_pos:
                codigo = doc.fe_tipo_doc_id.codigo
                if codigo and codigo not in mapa:
                    mapa[codigo] = doc.fe_tipo_posicion_fiscal_id.id or False
            config.sv_fpos_por_documento = mapa

    is_display_stock = fields.Boolean(string="Display Stock in POS",
                                      help="Enable if you want to show "
                                           "quantity of products")
    is_restrict_product = fields.Boolean(
        string="Restrict Product Out-of Stock in POS",
        help="Enable if you want restrict of stock product from pos")
    stock_type = fields.Selection([('qty_on_hand', 'Qty on Hand'),
                                   ('virtual_qty', 'Virtual Qty'),
                                   ('both', 'Both')], required=True,
                                  default='qty_on_hand', string="Stock Type",
                                  help="In which quantity type you"
                                       " have to restrict and display")

    stock_alert_user_ids = fields.Many2many(
        'res.users', 'pos_config_stock_alert_user_rel', 'config_id', 'user_id',
        string='Avisar de ingredientes agotados a',
        help='Usuarios que reciben un aviso cuando un ingrediente de las '
             'recetas se agota o llega a su stock mínimo en este punto de venta.')

    kitchen_warn_minutes = fields.Integer(
        string='Cocina: pedido en amarillo después de (min)', default=5,
        help='Minutos de espera a partir de los cuales un pedido pasa de verde a amarillo en las pantallas de cocina.')
    kitchen_late_minutes = fields.Integer(
        string='Cocina: pedido en rojo después de (min)', default=10,
        help='Minutos de espera a partir de los cuales un pedido pasa a rojo (atrasado) en las pantallas de cocina.')

    @api.constrains('kitchen_warn_minutes', 'kitchen_late_minutes')
    def _check_kitchen_minutes(self):
        for config in self:
            if config.kitchen_warn_minutes < 1 or config.kitchen_late_minutes <= config.kitchen_warn_minutes:
                raise ValidationError(
                    'Los tiempos de cocina deben ser enteros positivos y el de "rojo" '
                    'mayor que el de "amarillo".'
                )

    sv_takeout_fee_product_id = fields.Many2one(
        'product.product', string='Cargo por pedido para llevar',
        domain=[('type', '=', 'service'), ('available_in_pos', '=', True)],
        help='Producto (servicio disponible en el POS) que se agrega a la orden al elegir "Para llevar", '
             'por ejemplo el empaque. Déjalo vacío si no hay cargo.')

    def get_limited_products_loading(self, fields):
        """Carga de productos del POS con el stock de ESTA sucursal.

        Odoo carga los productos con este método (no con _load_product_with_domain),
        así que qty_available / virtual_available llegaban sumando todas las
        bodegas de la compañía. Con varias sucursales cada punto de venta debe ver
        solo la existencia de su propia ubicación de salida.
        """
        location = self.picking_type_id.default_location_src_id
        config = self.with_context(location=location.id) if location else self
        return super(PosConfig, config).get_limited_products_loading(fields)

    def _sv_hide_fee_from_self_order(self):
        """El cargo de empaque se agrega solo a la orden: no debe ofrecerse como
        producto en el kiosko de autoservicio."""
        fee_products = self.mapped('sv_takeout_fee_product_id')
        if fee_products and 'self_order_available' in fee_products._fields:
            fee_products.sudo().write({'self_order_available': False})

    @api.model_create_multi
    def create(self, vals_list):
        configs = super().create(vals_list)
        configs._sv_hide_fee_from_self_order()
        return configs

    def write(self, vals):
        result = super().write(vals)
        if 'sv_takeout_fee_product_id' in vals:
            self._sv_hide_fee_from_self_order()
        return result



class AccountFiscalPosition(models.Model):
    _inherit = 'account.fiscal.position'

    @api.model
    def _load_pos_data_domain(self, data):
        """Carga también las posiciones fiscales de los tipos de documento del
        POS, aunque no estén en las posiciones fiscales de la caja."""
        domain = super()._load_pos_data_domain(data)
        mapa = data['pos.config']['data'][0].get('sv_fpos_por_documento') or {}
        ids = [fpos_id for fpos_id in mapa.values() if fpos_id]
        return OR([domain, [('id', 'in', ids)]]) if ids else domain
