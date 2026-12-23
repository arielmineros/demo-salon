# -*- coding: utf-8 -*-
# pyrefly: ignore [missing-import]
from odoo import api, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.model
    def _load_pos_data_fields(self, config_id):
        """Incluir campos de stock en los datos cargados al POS."""
        loaded_fields = super()._load_pos_data_fields(config_id)
        for field in ('qty_available', 'virtual_available', 'type'):
            if field not in loaded_fields:
                loaded_fields.append(field)
        return loaded_fields

    @api.model
    def get_pos_bom_data(self, product_ids, location_id=None):
        """
        RPC llamado desde el JS del POS al iniciar la sesión.
        Retorna un diccionario { product_id: [lista de ingredientes con stock] }
        para todos los productos que tengan Lista de Materiales (mrp.bom).

        Si se provee location_id, el stock de cada ingrediente se consulta
        específicamente para esa ubicación de almacén (la del punto de venta).
        Esto permite que Bar Americano, Bar Piscina y Cafe La Terraza
        validen contra su propio stock independientemente.
        """
        result = {}
        if 'mrp.bom' not in self.env:
            return result

        # Lo llama el cajero del POS: no tiene acceso a Fabricación ni a las reglas
        # de reabastecimiento, y sin sudo la consulta falla y el POS queda sin recetas.
        self = self.sudo()
        products = self.browse(product_ids)
        try:
            boms_by_product = self.env['mrp.bom']._bom_find(products)
        except Exception:
            boms_by_product = {}

        for product in products:
            bom = boms_by_product.get(product)
            if not bom:
                bom = self.env['mrp.bom'].search([
                    '|',
                    ('product_id', '=', product.id),
                    '&',
                    ('product_id', '=', False),
                    ('product_tmpl_id', '=', product.product_tmpl_id.id),
                    ('active', '=', True),
                ], limit=1)

            if not bom or not bom.bom_line_ids:
                continue

            bom_qty = bom.product_qty or 1.0
            lines = []
            for line in bom.bom_line_ids:
                ing = line.product_id
                if not ing:
                    continue
                # Empaques que solo van para llevar / para comer aquí (domo, bolsa...):
                # no son ingredientes que el cliente pueda quitar, y que se acaben no
                # debe dejar el producto como agotado en el POS.
                if line.sv_uso_pedido != 'siempre':
                    continue

                # Si se envía la ubicación del POS, calcular stock específico de esa ubicación
                if location_id:
                    try:
                        ing_with_location = ing.with_context(location=location_id)
                        qty_avail = ing_with_location.qty_available
                        virtual_avail = ing_with_location.virtual_available
                    except Exception:
                        qty_avail = ing.qty_available
                        virtual_avail = ing.virtual_available
                else:
                    qty_avail = ing.qty_available
                    virtual_avail = ing.virtual_available

                lines.append({
                    'ingredient_id': ing.id,
                    'ingredient_name': ing.display_name or ing.name,
                    'qty_per_unit': line.product_qty / bom_qty,
                    'type': ing.type,
                    'qty_available': qty_avail,
                    'virtual_available': virtual_avail,
                    'min_qty': 0.0,
                })

            if lines:
                result[product.id] = lines

        # Stock mínimo configurado (Reglas de Reabastecimiento) por
        # ingrediente, para poder avisar en el POS cuando conviene
        # reabastecer aunque todavía alcance para preparar el producto.
        all_ingredient_ids = {l['ingredient_id'] for lines in result.values() for l in lines}
        if all_ingredient_ids:
            min_qty_by_ingredient = {}
            orderpoints = self.env['stock.warehouse.orderpoint'].search([
                ('product_id', 'in', list(all_ingredient_ids)),
            ])
            for op in orderpoints:
                current = min_qty_by_ingredient.get(op.product_id.id)
                if current is None or op.product_min_qty < current:
                    min_qty_by_ingredient[op.product_id.id] = op.product_min_qty
            for lines in result.values():
                for l in lines:
                    l['min_qty'] = min_qty_by_ingredient.get(l['ingredient_id'], 0.0)

        return result
