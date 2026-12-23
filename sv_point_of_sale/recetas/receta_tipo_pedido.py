# -*- coding: utf-8 -*-
# Ingredientes de la receta que solo se descuentan según el tipo de pedido del POS:
# p. ej. el domo, los cubiertos o la bolsa solo "para llevar"; si es para comer aquí se
# sirve en un depósito reutilizable y no se descuenta del inventario.
# pyrefly: ignore [missing-import]
from odoo import api, fields, models

USO_PEDIDO = [
    ('siempre', 'Siempre'),
    ('llevar', 'Solo para llevar'),
    ('aqui', 'Solo para comer aquí'),
]

# Tipo de pedido del POS (pos.order.sv_order_type) -> uso de la línea de receta.
# Delivery se entrega empacado igual que para llevar.
USO_POR_TIPO_PEDIDO = {
    'dine_in': 'aqui',
    'takeout': 'llevar',
    'delivery': 'llevar',
}


class MrpBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    sv_uso_pedido = fields.Selection(
        USO_PEDIDO, string='Usar en', default='siempre', required=True,
        help='Cuándo se descuenta este componente al vender el producto en el POS:\n'
             '- Siempre: en todos los pedidos.\n'
             '- Solo para llevar: pedidos para llevar y delivery (domo, cubiertos, bolsa...).\n'
             '- Solo para comer aquí: pedidos para comer en el restaurante.\n'
             'Solo aplica a las ventas del POS; en fabricación se usan todas las líneas.')

    def _skip_bom_line(self, product, never_attribute_values=False):
        uso = self.env.context.get('sv_uso_pedido')
        if uso and self.sv_uso_pedido not in ('siempre', uso):
            return True
        return super()._skip_bom_line(product, never_attribute_values)


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.model
    def get_pos_bom_empaques(self, product_ids):
        """Componentes de la receta que dependen del tipo de pedido (domo, bolsa...).

        El POS los muestra bloqueados en el selector de ingredientes según el pedido
        sea para llevar o para comer aquí. Van aparte de get_pos_bom_data para no
        tocar la validación de stock ni la lista de ingredientes que se pueden quitar.
        Retorna {product_id: [{id, name, uso}]}.
        """
        # El cajero no tiene acceso a Fabricación (igual que get_pos_bom_data).
        products = self.sudo().browse(product_ids)
        try:
            boms_by_product = self.env['mrp.bom'].sudo()._bom_find(products, bom_type='phantom')
        except Exception:
            return {}
        result = {}
        for product in products:
            bom = boms_by_product.get(product)
            if not bom:
                continue
            lines = [
                {'id': line.product_id.id,
                 'name': line.product_id.display_name,
                 'uso': line.sv_uso_pedido}
                for line in bom.bom_line_ids
                if line.product_id and line.sv_uso_pedido != 'siempre'
            ]
            if lines:
                result[product.id] = lines
        return result


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _create_move_from_pos_order_lines(self, lines):
        # Las recetas (kits) se abren al confirmar los movimientos: se avisa de qué tipo
        # es el pedido para que se salten las líneas que no aplican.
        orders = lines.order_id
        # Una devolución regresa lo mismo que se descontó en la venta original.
        tipo = (orders.refunded_order_id[:1] or orders[:1]).sv_order_type or 'dine_in'
        uso = USO_POR_TIPO_PEDIDO.get(tipo)
        if uso:
            self = self.with_context(sv_uso_pedido=uso)
        return super()._create_move_from_pos_order_lines(lines)
