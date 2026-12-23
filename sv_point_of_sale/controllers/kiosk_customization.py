# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request
from werkzeug.exceptions import Unauthorized

# Categoría de POS a la que se le ofrece quitar ingredientes (igual que en el
# POS: ingredient_picker.js). Los productos con extras configurados se ofrecen
# personalizar sin importar la categoría.
CUSTOMIZABLE_CATEGORY = 'Hamburguesas'


class KioskCustomization(http.Controller):

    @http.route('/sv/kiosk/customization', type='json', auth='public', website=True)
    def kiosk_customization(self, access_token):
        """Ingredientes y extras por producto para el selector del kiosko.

        Devuelve {tmpl_id: {ingredients: [{id, name}], extras: [{id, name, price}]}}
        solo para los productos que se pueden personalizar."""
        config = request.env['pos.config'].sudo().search([('access_token', '=', access_token)], limit=1)
        if not config or config.self_ordering_mode not in ('kiosk', 'mobile'):
            raise Unauthorized('Invalid access token')

        env = request.env
        result = {}

        extras = env['sv.product.extra'].sudo().search([])
        for extra in extras:
            entry = result.setdefault(extra.tmpl_id, {'ingredients': [], 'extras': []})
            entry['extras'].append({
                'id': extra.id,
                'name': extra.name,
                'price': extra.price,
            })

        # Ingredientes de la receta de las hamburguesas (sin servicios)
        categ = env['pos.category'].sudo().search([('name', '=', CUSTOMIZABLE_CATEGORY)])
        templates = env['product.template'].sudo().search([
            ('available_in_pos', '=', True), ('pos_categ_ids', 'in', categ.ids),
        ]) if categ else env['product.template']
        for tmpl in templates:
            variant = tmpl.product_variant_ids[:1]
            if not variant:
                continue
            ingredients = self._recipe_ingredients(variant)
            if ingredients:
                result.setdefault(tmpl.id, {'ingredients': [], 'extras': []})['ingredients'] = ingredients
        # Productos con extras: también se ofrecen los ingredientes de su receta
        for tmpl_id, entry in result.items():
            if not entry['ingredients']:
                tmpl = env['product.template'].sudo().browse(tmpl_id)
                variant = tmpl.product_variant_ids[:1]
                if variant:
                    entry['ingredients'] = self._recipe_ingredients(variant)
        return {str(tmpl_id): entry for tmpl_id, entry in result.items()}

    def _recipe_ingredients(self, variant):
        data = request.env['product.product'].sudo().get_pos_bom_data(variant.ids)
        lines = data.get(variant.id) or []
        return [
            {'id': line['ingredient_id'], 'name': line['ingredient_name']}
            for line in lines if line.get('type') != 'service'
        ]
