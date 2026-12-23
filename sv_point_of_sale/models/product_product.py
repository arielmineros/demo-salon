from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    pos_step_picker = fields.Boolean(
        string='Selector por pasos en el POS',
        help='Al elegir este producto en el POS (solo o dentro de un combo), '
             'las opciones se piden una por una, en el orden de sus atributos '
             '(p. ej. Tamaño y después Sabor), en lugar del popup estándar.',
    )
    sv_restringido = fields.Boolean(
        string='Producto restringido',
        help='Si está marcado, solo lo ven los usuarios del grupo '
             '"Ve productos restringidos" (p. ej. arrendamientos). '
             'El resto de usuarios no lo ve en ningún lado, ni en el POS.',
    )


class ProductProduct(models.Model):
    _inherit = 'product.product'

    pos_step_picker = fields.Boolean(related='product_tmpl_id.pos_step_picker')

    @api.model
    def _load_pos_data_fields(self, config_id):
        """Cargar las cantidades de stock en el POS para poder restringir/
        mostrar el stock disponible de cada producto."""
        fields = super()._load_pos_data_fields(config_id)
        for field in ('qty_available', 'virtual_available', 'pos_step_picker'):
            if field not in fields:
                fields.append(field)
        return fields

    def _load_product_with_domain(self, domain, config_id, load_archived=False):
        """Calcular qty_available/virtual_available según la bodega propia
        de cada punto de venta (picking_type_id.default_location_src_id),
        en vez del stock global de la compañía.

        Sin esto, Bar Americano, Bar Piscina y Cafe La Terraza siempre ven
        stock disponible porque el calculo por defecto suma todas las
        bodegas de la compañia (incluida la bodega central), en lugar de
        limitarse a la bodega propia de cada POS.
        """
        fields = self._load_pos_data_fields(config_id)
        context = {**self.env.context, 'display_default_code': False, 'active_test': not load_archived, 'bin_size': True}

        config = self.env['pos.config'].browse(config_id)
        location_id = config.picking_type_id.default_location_src_id.id if config.picking_type_id else False
        if location_id:
            context['location'] = location_id

        return self.with_context(context).search_read(
            domain,
            fields,
            order='sequence,default_code,name',
            load=False)