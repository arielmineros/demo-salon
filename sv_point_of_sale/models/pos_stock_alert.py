# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class PosStockAlert(models.Model):
    """Ingrediente agotado o por debajo de su stock mínimo en un punto de venta.

    Se crea al vender (ver pos.order._process_saved_order), se cierra sola
    cuando el stock se recupera, y avisa a los usuarios configurados en el
    punto de venta y a la pantalla de cocina.
    """
    _name = 'pos.stock.alert'
    _description = 'Alerta de stock de ingredientes'
    _order = 'level desc, write_date desc'

    config_id = fields.Many2one('pos.config', string='Punto de Venta', required=True, index=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Ingrediente', required=True, ondelete='cascade')
    level = fields.Selection([('low', 'Stock bajo'), ('zero', 'Agotado')], string='Nivel', required=True)
    qty_available = fields.Float(string='Disponible')
    min_qty = fields.Float(string='Stock mínimo')
    resolved = fields.Boolean(string='Resuelta', default=False, index=True)
    resolved_date = fields.Datetime(string='Resuelta el')

    # ── Cálculo ──────────────────────────────────────────────────────────────

    @api.model
    def _stock_levels(self, config, ingredient_ids):
        """{ingrediente_id: (disponible en la ubicación del POS, stock mínimo)}."""
        ingredients = self.env['product.product'].sudo().browse(ingredient_ids)
        location = config.picking_type_id.default_location_src_id
        if location:
            ingredients = ingredients.with_context(location=location.id)
        min_by_ingredient = {}
        if ingredient_ids:
            orderpoints = self.env['stock.warehouse.orderpoint'].sudo().search([
                ('product_id', 'in', ingredient_ids),
            ])
            for op in orderpoints:
                current = min_by_ingredient.get(op.product_id.id)
                if current is None or op.product_min_qty < current:
                    min_by_ingredient[op.product_id.id] = op.product_min_qty
        return {
            ing.id: (ing.qty_available, min_by_ingredient.get(ing.id, 0.0))
            for ing in ingredients
        }

    @api.model
    def _level_for(self, qty, min_qty):
        if qty <= 0:
            return 'zero'
        if min_qty and qty <= min_qty:
            return 'low'
        return False

    @api.model
    def _order_ingredient_ids(self, order):
        """Ingredientes (no servicios) de los productos de la orden."""
        products = order.lines.mapped('product_id')
        data = self.env['product.product'].sudo().get_pos_bom_data(products.ids)
        return list({
            line['ingredient_id']
            for lines in data.values()
            for line in lines
            if line.get('type') != 'service'
        })

    # ── Evaluación ───────────────────────────────────────────────────────────

    @api.model
    def evaluate_order(self, order):
        """Revisa los ingredientes de una orden ya pagada y abre o cierra alertas."""
        config = order.config_id
        ingredient_ids = self._order_ingredient_ids(order)
        if ingredient_ids:
            self._evaluate(config, ingredient_ids)

    @api.model
    def _evaluate(self, config, ingredient_ids):
        Alert = self.sudo()
        levels = self._stock_levels(config, ingredient_ids)
        changed = False
        to_notify = []
        for ing_id, (qty, min_qty) in levels.items():
            level = self._level_for(qty, min_qty)
            current = Alert.search([
                ('config_id', '=', config.id),
                ('product_id', '=', ing_id),
                ('resolved', '=', False),
            ], limit=1)
            if not level:
                if current:
                    current.write({'resolved': True, 'resolved_date': fields.Datetime.now()})
                    changed = True
                continue
            vals = {'level': level, 'qty_available': qty, 'min_qty': min_qty}
            if not current:
                current = Alert.create({**vals, 'config_id': config.id, 'product_id': ing_id})
                to_notify.append(current)
                changed = True
            elif current.level != level:
                current.write(vals)
                changed = True
                if level == 'zero':  # empeoró: vuelve a avisar
                    to_notify.append(current)
            else:
                current.write({'qty_available': qty, 'min_qty': min_qty})
        for alert in to_notify:
            alert._notify_users()
        if changed:
            self.env['bus.bus']._sendone(
                f'pos_kitchen_display_{config.id}', 'kitchen_stock_alert', {'config_id': config.id},
            )

    def _notify_users(self):
        self.ensure_one()
        users = self.config_id.stock_alert_user_ids
        if not users:
            return
        ingredient = self.product_id.display_name
        label = 'Agotado' if self.level == 'zero' else 'Stock bajo'
        subject = f'{label}: {ingredient} ({self.config_id.name})'
        body = (
            f'<p><b>{label}</b>: {ingredient}</p>'
            f'<p>Disponible en {self.config_id.name}: {self.qty_available:g}'
            + (f' (mínimo {self.min_qty:g})' if self.min_qty else '') + '</p>'
        )
        for user in users:
            try:
                user.partner_id.message_notify(
                    partner_ids=user.partner_id.ids,
                    subject=subject,
                    body=body,
                )
                self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', {
                    'type': 'danger' if self.level == 'zero' else 'warning',
                    'title': subject,
                    'message': f'Disponible: {self.qty_available:g}',
                    'sticky': self.level == 'zero',
                })
            except Exception:
                _logger.exception('No se pudo avisar a %s del stock de %s', user.name, ingredient)

    # ── Para la pantalla de cocina ───────────────────────────────────────────

    @api.model
    def get_active_alerts(self, config_id):
        """Alertas vigentes del POS, recalculadas con el stock de este momento."""
        config = self.env['pos.config'].browse(config_id)
        active = self.sudo().search([('config_id', '=', config_id), ('resolved', '=', False)])
        if active:
            self._evaluate(config, active.mapped('product_id').ids)
            active = self.sudo().search([('config_id', '=', config_id), ('resolved', '=', False)])
        return [{
            'id': alert.id,
            'name': alert.product_id.display_name,
            'level': alert.level,
            'qty': alert.qty_available,
        } for alert in active]
