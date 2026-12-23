from odoo import api, fields, models


class PosKitchenTicket(models.Model):
    _name = 'pos.kitchen.ticket'
    _description = 'Item de comanda enviado a la pantalla de cocina'
    _order = 'create_date asc'

    config_id = fields.Many2one('pos.config', string='Punto de Venta', required=True, index=True, ondelete='cascade')
    order_ref = fields.Char(string='Referencia de Orden')
    partner_name = fields.Char(string='Cliente')
    order_type = fields.Selection(
        [('dine_in', 'Para comer aquí'), ('takeout', 'Para llevar'), ('delivery', 'Delivery')],
        string='Tipo de pedido', default='dine_in')
    product_name = fields.Char(string='Producto', required=True)
    quantity = fields.Float(string='Cantidad', default=1.0)
    category_name = fields.Char(string='Categoría')
    notes = fields.Char(string='Notas')
    combo_details = fields.Text(string='Detalles de Combo')
    # Un combo se guarda como ticket "padre" con un ticket hijo por cada
    # componente (hamburguesa, papas, bebida). Cada hijo se marca listo por
    # separado y el padre se cierra solo cuando todos sus hijos lo estan.
    parent_id = fields.Many2one('pos.kitchen.ticket', string='Combo', ondelete='cascade', index=True)
    child_ids = fields.One2many('pos.kitchen.ticket', 'parent_id', string='Componentes del combo')
    state = fields.Selection(
        [('pending', 'Pendiente'), ('ready', 'Listo'), ('done', 'Despachado')],
        string='Estado', default='pending', required=True, index=True,
    )
    ready_date = fields.Datetime(string='Marcado listo el')
    # Pantallas gemelas (misma estación) reciben el mismo ticket y lo borran cada una por su lado:
    # el ticket pasa a "listo" solo cuando todas las pantallas de su estación lo marcaron.
    ready_screen_ids = fields.Many2many(
        'sv.pos.screen', 'pos_kitchen_ticket_screen_rel', 'ticket_id', 'screen_id',
        string='Pantallas que lo marcaron listo')
    last_mark_date = fields.Datetime(string='Última marca de una pantalla')

    def _kitchen_channel(self, config_id):
        return f'pos_kitchen_display_{config_id}'

    @api.model
    def create_from_pos(self, config_id, order_ref, items, partner_name=None, order_type=None):
        """Crea los items de comanda y notifica en tiempo real a la pantalla de cocina.

        items: lista de dicts {product_name, quantity, category_name, notes, combo_details}
        """
        # La categoria del producto se traduce a la estacion del area que la
        # tiene asignada para este punto de venta (Configuracion > Pantallas);
        # si ninguna la tiene, se conserva el nombre de la categoria como antes.
        stations = self.env['sv.pos.screen']._station_by_category_name(config_id)
        for item in items:
            item['category_name'] = stations.get(item.get('category_name'), item.get('category_name'))
            for component in item.get('combo_components') or []:
                component['category_name'] = stations.get(
                    component.get('category_name'), component.get('category_name'))
        vals_list = [{
            'config_id': config_id,
            'order_ref': order_ref,
            'partner_name': partner_name,
            'order_type': order_type or 'dine_in',
            'product_name': item.get('product_name'),
            'quantity': item.get('quantity', 1.0),
            'category_name': item.get('category_name'),
            'notes': item.get('notes'),
            'combo_details': item.get('combo_details'),
        } for item in items]
        tickets = self.create(vals_list)
        children_vals = []
        for ticket, item in zip(tickets, items):
            # Cada componente va a la estacion de su propia categoria; si el
            # cliente no la envia se usa la del combo.
            components = item.get('combo_components') or [
                {'name': c.strip(), 'category_name': ticket.category_name}
                for c in (ticket.combo_details or '').split('\n') if c.strip()
            ]
            for component in components:
                children_vals.append({
                    'config_id': config_id,
                    'order_ref': order_ref,
                    'partner_name': partner_name,
                    'order_type': order_type or 'dine_in',
                    'product_name': component['name'],
                    'quantity': ticket.quantity,
                    'category_name': component.get('category_name') or ticket.category_name,
                    'parent_id': ticket.id,
                })
        if children_vals:
            self.create(children_vals)
        self.env['bus.bus']._sendone(
            self._kitchen_channel(config_id), 'kitchen_ticket_created', {'config_id': config_id},
        )
        return tickets.ids

    def _twin_screen_ids(self):
        """{id del ticket: ids de las pantallas de estación que lo reciben}."""
        screens = self.env['sv.pos.screen'].sudo().search([('screen_type', '=', 'station')])
        result = {}
        for ticket in self:
            station = (ticket.category_name or '').strip().lower()
            result[ticket.id] = screens.filtered(
                lambda s: (s.station or '').strip().lower() == station
                and (not s.config_ids or ticket.config_id in s.config_ids)).ids
        return result

    def action_mark_ready(self, screen_id=None):
        """Con screen_id (pantalla de estación) solo se marca lo de esa pantalla; el ticket pasa a
        "listo" cuando todas las pantallas gemelas de su estación lo marcaron. Sin screen_id (Despacho,
        llamadas antiguas) pasa a "listo" de una vez."""
        configs = self.mapped('config_id')
        now = fields.Datetime.now()
        if screen_id:
            self.sudo().write({'ready_screen_ids': [(4, screen_id)], 'last_mark_date': now})
            twins = self._twin_screen_ids()
            to_mark = self.filtered(
                lambda t: t.state == 'pending'
                and set(twins[t.id]) <= set(t.sudo().ready_screen_ids.ids))
        else:
            # Marcar un combo completo marca tambien sus componentes pendientes.
            to_mark = self | self.child_ids.filtered(lambda t: t.state == 'pending')
        to_mark.write({'state': 'ready', 'ready_date': now})
        # Cuando todos los componentes estan listos, el combo se marca solo.
        for combo in self.parent_id:
            if combo.state == 'pending' and all(c.state != 'pending' for c in combo.child_ids):
                combo.write({'state': 'ready', 'ready_date': now})
        # Si la pantalla de Despacho lo tiene activo, un pedido cuyas areas
        # terminaron todo se despacha solo (Configuracion > Pantallas).
        self.env['sv.pos.screen']._auto_clear_ready_orders(to_mark)
        for config in configs:
            self.env['bus.bus']._sendone(
                self._kitchen_channel(config.id), 'kitchen_ticket_updated', {'config_id': config.id},
            )

    def action_mark_dispatched(self):
        """Usado por la Pantalla de Despacho: cierra el pedido por completo
        (sin importar si algún item seguía pendiente) cuando se entrega al
        cliente. A diferencia de action_mark_ready, este paso es el que hace
        que el pedido desaparezca de la pantalla de despacho."""
        configs = self.mapped('config_id')
        self.write({'state': 'done', 'ready_date': fields.Datetime.now()})
        for config in configs:
            self.env['bus.bus']._sendone(
                self._kitchen_channel(config.id), 'kitchen_ticket_updated', {'config_id': config.id},
            )

    @api.model
    def get_order_board(self, config_id, keep_ready_minutes=10):
        # config_id puede ser una caja o una lista de cajas (la pantalla las junta todas).
        """Estado agregado por orden, para la pantalla de pedidos visible a clientes.

        Una orden queda "En preparación" mientras tenga al menos un item pendiente,
        y pasa a "Listo" cuando todos sus items fueron marcados listos; se sigue
        mostrando como lista un rato (keep_ready_minutes) para que el cliente
        alcance a verla antes de que desaparezca del tablero.
        """
        cutoff = fields.Datetime.subtract(fields.Datetime.now(), minutes=keep_ready_minutes)
        tickets = self.search([
            ('config_id', 'in', config_id if isinstance(config_id, (list, tuple)) else [config_id]),
            '|',
            ('state', '=', 'pending'),
            '&', ('state', '!=', 'pending'), ('ready_date', '>=', cutoff),
        ], order='create_date asc')

        orders = {}
        for t in tickets:
            o = orders.setdefault(t.order_ref, {
                'order_ref': t.order_ref,
                'create_date': t.create_date,
                'pending': 0,
                'total': 0,
                'ready_date': t.ready_date,
            })
            o['total'] += 1
            if t.state == 'pending':
                o['pending'] += 1
            if t.ready_date and (not o['ready_date'] or t.ready_date > o['ready_date']):
                o['ready_date'] = t.ready_date

        result = []
        for o in orders.values():
            o['status'] = 'preparing' if o['pending'] > 0 else 'ready'
            o['create_date'] = fields.Datetime.to_string(o['create_date'])
            o['ready_date'] = fields.Datetime.to_string(o['ready_date']) if o['ready_date'] else False
            result.append(o)
        result.sort(key=lambda o: o['create_date'])
        return result

    def action_mark_pending(self, screen_id=None):
        """Revierte un item de 'listo' de vuelta a 'pendiente'.

        Util cuando el cocinero marco un item por error con el bump bar.
        Solo actua sobre tickets en estado 'ready' para no reabrir
        pedidos que ya fueron despachados ('done').
        """
        # Desde una pantalla de estación solo se quita su propia marca; sin pantalla, todas.
        self.sudo().write({'ready_screen_ids': [(3, screen_id)] if screen_id else [(5,)]})
        selected = self.filtered(lambda t: t.state == 'ready')
        # Reabrir un combo reabre sus componentes; reabrir un componente
        # reabre el combo (deja de estar completo).
        revertible = (
            selected
            | selected.child_ids.filtered(lambda t: t.state == 'ready')
            | selected.parent_id.filtered(lambda t: t.state == 'ready')
        )
        if not revertible:
            self._notify_updated(self.mapped('config_id'))
            return
        configs = revertible.mapped('config_id') | self.mapped('config_id')
        revertible.write({'state': 'pending', 'ready_date': False})
        for config in configs:
            self.env['bus.bus']._sendone(
                self._kitchen_channel(config.id), 'kitchen_ticket_updated', {'config_id': config.id},
            )

    def action_recover(self, screen_id=None):
        """Devuelve a pendiente tickets marcados listos o despachados por error.

        Un combo y sus componentes se recuperan juntos. Es lo que usa el botón
        "Recuperar" de las pantallas de cocina y de despacho.
        """
        # Desde una pantalla de estación solo se quita su propia marca; sin pantalla, todas.
        self.sudo().write({'ready_screen_ids': [(3, screen_id)] if screen_id else [(5,)]})
        recoverable = self.filtered(lambda t: t.state in ('ready', 'done'))
        recoverable |= recoverable.child_ids.filtered(lambda t: t.state in ('ready', 'done'))
        recoverable |= recoverable.parent_id.filtered(lambda t: t.state in ('ready', 'done'))
        configs = recoverable.mapped('config_id') | self.mapped('config_id')
        recoverable.write({'state': 'pending', 'ready_date': False})
        for config in configs:
            self.env['bus.bus']._sendone(
                self._kitchen_channel(config.id), 'kitchen_ticket_updated', {'config_id': config.id},
            )

    def _notify_updated(self, configs):
        for config in configs:
            self.env['bus.bus']._sendone(
                self._kitchen_channel(config.id), 'kitchen_ticket_updated', {'config_id': config.id},
            )
