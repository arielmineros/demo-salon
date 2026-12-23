# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

SCREEN_TAGS = {
    'dispatch': 'sv_pos_kitchen_display',
    'station': 'sv_pos_kitchen_display',
    'order_board': 'sv_pos_order_board',
}
BOOTSTRAP_PARAM = 'sv_point_of_sale.pos_screens_bootstrapped'
# Etapas por las que pasa una comanda (pos.kitchen.ticket.state). Son fijas:
# las pantallas las muestran tal cual.
STAGES = [
    ('pending', 'Pendiente'),
    ('ready', 'Listo'),
    ('done', 'Despachado'),
]


# Teclas del bump bar, configurables por pantalla. Cada campo guarda hasta tres
# teclas separadas por coma, con el nombre del evento del navegador (KeyboardEvent.code).
# Los valores por defecto son las teclas de siempre.
KEY_FIELDS = {
    'key_order_prev': ('Orden anterior', 'Numpad4,ArrowLeft'),
    'key_order_next': ('Orden siguiente', 'Numpad6,ArrowRight'),
    'key_order_first': ('Primera orden', 'Numpad7'),
    'key_order_last': ('Última orden', 'Numpad1'),
    'key_down': ('Abajo (entrar a los items / item siguiente)', 'Numpad2,ArrowDown'),
    'key_up': ('Arriba (item anterior)', 'Numpad8,ArrowUp'),
    'key_confirm': ('Confirmar (despachar la orden / marcar el item)', 'NumpadEnter,Enter'),
    'key_mark': ('Marcar listo', 'NumpadAdd'),
    'key_unmark': ('Desmarcar', 'NumpadSubtract'),
    'key_unmark_all': ('Desmarcar todos los items de la orden', 'NumpadMultiply'),
    'key_exit': ('Salir al modo orden', 'Numpad0,Escape'),
    'key_clear_all': ('Borrar todo', 'Delete'),
}


def _station_from_name(name):
    """'Área Hamburguesas' -> 'Hamburguesas', como las áreas originales."""
    name = (name or '').strip()
    return name[5:].strip() if name.lower().startswith(('área ', 'area ')) else name


class PosScreen(models.Model):
    """Pantalla de cocina, despacho o pedidos que aparece en el menú "Pantallas".

    Cada registro mantiene su propia acción (ir.actions.client) y su entrada de
    menú, así que agregar, renombrar o quitar un área de cocina se hace desde
    Configuración sin tocar código. Las pantallas en sí (kitchen_display_action
    y order_board_action) no cambian: solo reciben la estación por parámetro, y
    las comandas llegan con esa estación (ver pos.kitchen.ticket.create_from_pos).
    """
    _name = 'sv.pos.screen'
    _description = 'Pantalla de preparación'
    _order = 'sequence, id'

    name = fields.Char(string='Nombre', required=True, translate=True)
    screen_type = fields.Selection([
        ('dispatch', 'Despacho'),
        ('station', 'Área de cocina'),
        ('order_board', 'Pedidos (pantalla clientes)'),
    ], string='Tipo', required=True, default='station')
    config_ids = fields.Many2many(
        'pos.config', 'sv_pos_screen_pos_config_rel', 'screen_id', 'config_id',
        string='Punto de venta',
        help='Puntos de venta cuyos pedidos llegan a esta pantalla. Vacío: todos.')
    category_ids = fields.Many2many(
        'pos.category', 'sv_pos_screen_pos_category_rel', 'screen_id', 'category_id',
        string='Categorías de producto',
        help='Los productos de estas categorías del POS se preparan en esta área. '
             'Sin categorías, el área recibe los productos cuya categoría se llama igual que la estación.')
    auto_clear = fields.Boolean(
        string='Borrar automáticamente',
        help='Cuando todas las áreas marcan listo un pedido, se despacha solo y sale de la '
             'pantalla de Despacho sin tener que presionar "Despachar pedido".')
    station = fields.Char(
        string='Estación',
        help='Nombre del área que muestra la pantalla en su título (p. ej. "Pantalla de Hamburguesas"). '
             'Sin categorías asignadas, el área recibe los productos cuya categoría del POS se llama así.')
    stage_ids = fields.One2many('sv.pos.screen.stage', 'screen_id', string='Etapas')

    # Cómo se ve la pantalla. Los valores por defecto dejan las pantallas
    # exactamente como estaban antes de ser configurables.
    display_title = fields.Char(
        string='Título', translate=True,
        help='Vacío: "Pantalla de <estación>", "Pantalla de Despacho" o "Estado de tu pedido".')
    display_subtitle = fields.Char(
        string='Subtítulo', translate=True,
        help='Vacío: el subtítulo de siempre. No aplica a la pantalla de clientes.')
    done_button_label = fields.Char(
        string='Texto del botón', translate=True,
        help='Vacío: "Marcar orden completa" en las áreas y "Despachar pedido" en Despacho.')
    show_customer = fields.Boolean(string='Mostrar cliente', default=True)
    show_order_type = fields.Boolean(string='Mostrar tipo de pedido', default=True,
                                     help='Aquí / Llevar / Delivery.')
    show_full_ref = fields.Boolean(string='Mostrar referencia completa', default=True,
                                   help='La referencia larga de la orden debajo del número.')
    show_notes = fields.Boolean(string='Mostrar notas', default=True)
    show_combo_details = fields.Boolean(string='Mostrar detalle del combo', default=True)
    show_bump_legend = fields.Boolean(string='Mostrar leyenda del bump bar', default=True)
    show_stock_alerts = fields.Boolean(
        string='Mostrar alertas de stock de ingredientes', default=False,
        help='Franja roja con los ingredientes agotados o por agotarse. Los avisos a los encargados siguen llegando igual.')
    sound_new_order = fields.Boolean(string='Sonido de pedido nuevo', default=True)
    sound_late = fields.Boolean(string='Sonido de pedido atrasado', default=True)
    recover_window_minutes = fields.Integer(
        string='Minutos para "Recuperar"', default=30,
        help='Los pedidos marcados hace menos de estos minutos se pueden recuperar.')
    ready_keep_minutes = fields.Integer(
        string='Minutos visible como "Listo"', default=10,
        help='Tiempo que un pedido listo sigue en la pantalla de clientes antes de desaparecer.')
    key_order_prev = fields.Char(string=KEY_FIELDS['key_order_prev'][0], default=KEY_FIELDS['key_order_prev'][1])
    key_order_next = fields.Char(string=KEY_FIELDS['key_order_next'][0], default=KEY_FIELDS['key_order_next'][1])
    key_order_first = fields.Char(string=KEY_FIELDS['key_order_first'][0], default=KEY_FIELDS['key_order_first'][1])
    key_order_last = fields.Char(string=KEY_FIELDS['key_order_last'][0], default=KEY_FIELDS['key_order_last'][1])
    key_down = fields.Char(string=KEY_FIELDS['key_down'][0], default=KEY_FIELDS['key_down'][1])
    key_up = fields.Char(string=KEY_FIELDS['key_up'][0], default=KEY_FIELDS['key_up'][1])
    key_confirm = fields.Char(string=KEY_FIELDS['key_confirm'][0], default=KEY_FIELDS['key_confirm'][1])
    key_mark = fields.Char(string=KEY_FIELDS['key_mark'][0], default=KEY_FIELDS['key_mark'][1])
    key_unmark = fields.Char(string=KEY_FIELDS['key_unmark'][0], default=KEY_FIELDS['key_unmark'][1])
    key_unmark_all = fields.Char(string=KEY_FIELDS['key_unmark_all'][0], default=KEY_FIELDS['key_unmark_all'][1])
    key_exit = fields.Char(string=KEY_FIELDS['key_exit'][0], default=KEY_FIELDS['key_exit'][1])
    key_clear_all = fields.Char(
        string=KEY_FIELDS['key_clear_all'][0], default=KEY_FIELDS['key_clear_all'][1],
        help='Quita de golpe todos los pedidos de la pantalla. Se recuperan con "Recuperar".')
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(default=True)
    group_ids = fields.Many2many(
        'res.groups', string='Grupos con acceso',
        default=lambda self: self._default_group_ids())
    action_id = fields.Many2one('ir.actions.client', string='Acción', readonly=True, copy=False, ondelete='set null')
    menu_id = fields.Many2one('ir.ui.menu', string='Menú', readonly=True, copy=False, ondelete='set null')

    def _default_group_ids(self):
        groups = self.env.ref('point_of_sale.group_pos_user', raise_if_not_found=False)
        groups |= self.env.ref('point_of_sale.group_pos_manager', raise_if_not_found=False) or self.env['res.groups']
        return groups

    @api.constrains('screen_type', 'station')
    def _check_station(self):
        for screen in self:
            if screen.screen_type == 'station' and not (screen.station or '').strip():
                raise ValidationError(_('Indique la estación del área "%s".', screen.name))

    @api.onchange('name', 'category_ids')
    def _onchange_station(self):
        """Sugiere la estación: la primera categoría, o el nombre sin "Área "
        (así "Área Hamburguesas" queda con estación "Hamburguesas")."""
        if self.screen_type != 'station' or (self.station or '').strip():
            return
        if self.category_ids:
            self.station = self.category_ids[:1].name
        elif self.name:
            self.station = _station_from_name(self.name)

    @api.constrains('category_ids', 'config_ids', 'screen_type', 'active')
    def _check_unique_category(self):
        """Una categoría va a una sola estación en cada punto de venta. Dos áreas con la
        misma estación son pantallas gemelas: reciben las mismas comandas."""
        stations = self.search([('screen_type', '=', 'station')])
        for i, screen in enumerate(stations):
            for other in stations[i + 1:]:
                if (screen.station or '').strip().lower() == (other.station or '').strip().lower():
                    continue
                shared = screen.category_ids & other.category_ids
                same_pos = (not screen.config_ids or not other.config_ids
                            or screen.config_ids & other.config_ids)
                if shared and same_pos:
                    raise ValidationError(_(
                        'La categoría "%(categ)s" está en las áreas "%(a)s" y "%(b)s" para el mismo '
                        'punto de venta. Cada categoría solo puede ir a un área.',
                        categ=shared[0].name, a=screen.name, b=other.name))

    # ── Enrutamiento de comandas ────────────────────────────────────────────

    @api.model
    def _station_by_category_name(self, config_id):
        """{nombre de categoría del POS: estación} de las áreas activas de este punto de venta."""
        mapping = {}
        screens = self.sudo().search([('screen_type', '=', 'station')])
        for screen in screens.filtered(lambda s: not s.config_ids or config_id in s.config_ids.ids):
            for categ in screen.category_ids:
                mapping[categ.name] = screen.station.strip()
        return mapping

    @api.model
    def _auto_clear_ready_orders(self, tickets):
        """Despacha los pedidos que ya no tienen nada pendiente, en los puntos de
        venta cuya pantalla de Despacho tiene "Borrar automáticamente"."""
        dispatch = self.sudo().search([('screen_type', '=', 'dispatch'), ('auto_clear', '=', True)])
        if not dispatch or not tickets:
            return
        all_configs = any(not s.config_ids for s in dispatch)
        Ticket = self.env['pos.kitchen.ticket'].sudo()
        for config in tickets.config_id:
            if not all_configs and config not in dispatch.config_ids:
                continue
            refs = tickets.filtered(lambda t: t.config_id == config).mapped('order_ref')
            open_tickets = Ticket.search([
                ('config_id', '=', config.id), ('order_ref', 'in', refs), ('state', '!=', 'done'),
            ])
            for ref in set(refs):
                order = open_tickets.filtered(lambda t: t.order_ref == ref)
                if order and all(t.state == 'ready' for t in order):
                    order.write({'state': 'done'})

    # ── Etapas ──────────────────────────────────────────────────────────────

    def _ensure_stages(self):
        """Crea las etapas que falten (una por estado de la comanda)."""
        for screen in self:
            existing = set(screen.stage_ids.mapped('state'))
            vals_list = []
            for seq, (state, _label) in enumerate(STAGES):
                if state in existing:
                    continue
                vals_list.append({'screen_id': screen.id, 'state': state, 'sequence': seq})
            if vals_list:
                self.env['sv.pos.screen.stage'].sudo().create(vals_list)

    @api.model
    def _ensure_all_stages(self):
        """Al actualizar el módulo: etapas completas y acciones iguales a las originales."""
        screens = self.sudo().with_context(active_test=False).search([])
        screens._ensure_stages()
        screens.filtered('action_id')._sync_action()

    @api.constrains('recover_window_minutes', 'ready_keep_minutes')
    def _check_display_minutes(self):
        if any(s.recover_window_minutes < 1 or s.ready_keep_minutes < 0 for s in self):
            raise ValidationError(_('Los minutos de "Recuperar" y de "Listo" deben ser positivos.'))

    @api.constrains(*KEY_FIELDS)
    def _check_keys(self):
        """Una misma tecla no puede hacer dos cosas distintas en la misma pantalla."""
        for screen in self:
            used = {}
            for name, (label, _default) in KEY_FIELDS.items():
                for code in (screen[name] or '').split(','):
                    code = code.strip()
                    if not code:
                        continue
                    if code in used:
                        raise ValidationError(_(
                            'La tecla "%(key)s" está asignada a "%(a)s" y a "%(b)s". Cada tecla solo puede hacer una cosa.',
                            key=code, a=used[code], b=label))
                    used[code] = label

    # ── Lo que lee la pantalla al abrirse ───────────────────────────────────

    def get_display_settings(self):
        """Configuración que aplica la pantalla (kitchen_display_action.js y
        order_board_action.js). Una pantalla archivada o borrada devuelve {} y
        se ve con sus valores por defecto."""
        screen = self.exists()[:1]
        if not screen:
            return {}
        stages = {stage.state: stage for stage in screen.stage_ids}
        pending = stages.get('pending')
        return {
            'config_ids': screen.config_ids.ids,
            'title': screen.display_title or '',
            'subtitle': screen.display_subtitle or '',
            'done_button_label': screen.done_button_label or '',
            'show_customer': screen.show_customer,
            'show_order_type': screen.show_order_type,
            'show_full_ref': screen.show_full_ref,
            'show_notes': screen.show_notes,
            'show_combo_details': screen.show_combo_details,
            'show_bump_legend': screen.show_bump_legend,
            'show_stock_alerts': screen.show_stock_alerts,
            'sound_new_order': screen.sound_new_order,
            'sound_late': screen.sound_late,
            'recover_window_minutes': screen.recover_window_minutes,
            'ready_keep_minutes': screen.ready_keep_minutes,
            'warn_minutes': pending.warn_minutes if pending else 0,
            'late_minutes': pending.late_minutes if pending else 0,
            'labels': {state: stage.label or '' for state, stage in stages.items()},
            'keys': {name: screen[name] or '' for name in KEY_FIELDS},
        }

    # ── Sincronización con la acción y el menú ──────────────────────────────

    def _action_params(self):
        self.ensure_one()
        params = {'screen_id': self.id}
        if self.screen_type == 'station':
            params['station'] = self.station.strip()
        return params

    def _action_name(self):
        """Mismo nombre que tenían las acciones originales del módulo."""
        self.ensure_one()
        if self.screen_type == 'station':
            return _('Pantalla %s', self.station.strip())
        if self.screen_type == 'order_board':
            return _('Pantalla de Pedidos (Clientes)')
        return _('Pantalla de Despacho')

    def _action_vals(self):
        self.ensure_one()
        return {
            'name': self._action_name(),
            'tag': SCREEN_TAGS[self.screen_type],
            'target': 'fullscreen',
            'params': self._action_params(),
        }

    def _sync_action(self):
        """Actualiza la acción, con su nombre en todos los idiomas instalados."""
        langs = [code for code, _name in self.env['res.lang'].get_installed()]
        for screen in self:
            action = screen.action_id.sudo()
            action.write(screen._action_vals())
            action.update_field_translations('name', {
                lang: screen.with_context(lang=lang)._action_name() for lang in langs})

    def _menu_vals(self):
        self.ensure_one()
        return {
            'name': self.name,
            'sequence': self.sequence,
            'active': self.active,
            'groups_id': [(6, 0, self.group_ids.ids)],
        }

    def _create_action_and_menu(self):
        parent = self.env.ref('sv_point_of_sale.menu_pos_screens')
        for screen in self:
            action = screen.action_id.sudo()
            if not action:
                action = self.env['ir.actions.client'].sudo().create(screen._action_vals())
            if not screen.menu_id:
                menu = self.env['ir.ui.menu'].sudo().create(dict(
                    screen._menu_vals(), parent_id=parent.id, action=f'ir.actions.client,{action.id}'))
                screen.sudo().write({'action_id': action.id, 'menu_id': menu.id})
            elif not screen.action_id:
                screen.menu_id.sudo().action = f'ir.actions.client,{action.id}'
                screen.sudo().action_id = action.id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('screen_type', 'station') == 'station' and not (vals.get('station') or '').strip():
                vals['station'] = _station_from_name(vals.get('name'))
        screens = super().create(vals_list)
        screens._create_action_and_menu()
        screens._ensure_stages()
        return screens

    def write(self, vals):
        res = super().write(vals)
        if set(vals) <= {'action_id', 'menu_id'}:
            return res
        for screen in self.filtered(lambda s: s.screen_type == 'station' and not (s.station or '').strip()):
            screen.station = _station_from_name(screen.name)
        self._create_action_and_menu()
        for screen in self:
            if {'screen_type', 'station'} & set(vals):
                screen._sync_action()
            if {'name', 'sequence', 'active', 'group_ids'} & set(vals):
                screen.menu_id.sudo().write(screen._menu_vals())
        return res

    def unlink(self):
        menus = self.menu_id.sudo()
        actions = self.action_id.sudo()
        res = super().unlink()
        menus.unlink()
        actions.unlink()
        return res

    # ── Pantallas existentes ────────────────────────────────────────────────

    @api.model
    def _bootstrap_existing_screens(self):
        """Registra una sola vez las pantallas que ya estaban en el menú "Pantallas"
        (Despacho, las áreas de cocina y Pedidos), reutilizando sus mismas acciones
        y menús, para que se puedan editar desde Configuración. Si luego se borra
        alguna, no se vuelve a crear al actualizar el módulo."""
        params = self.env['ir.config_parameter'].sudo()
        if params.get_param(BOOTSTRAP_PARAM):
            return
        parent = self.env.ref('sv_point_of_sale.menu_pos_screens', raise_if_not_found=False)
        if parent:
            menus = self.env['ir.ui.menu'].sudo().with_context(active_test=False).search(
                [('parent_id', '=', parent.id)], order='sequence, id')
            vals_list = []
            for menu in menus:
                action = menu.action
                if not action or action._name != 'ir.actions.client' or action.tag not in SCREEN_TAGS.values():
                    continue
                station = (action.params or {}).get('station')
                if action.tag == 'sv_pos_order_board':
                    screen_type = 'order_board'
                else:
                    screen_type = 'station' if station else 'dispatch'
                categories = self.env['pos.category'].search([('name', '=', station)]) if station else False
                vals_list.append({
                    'name': menu.name,
                    'screen_type': screen_type,
                    'station': station or False,
                    'category_ids': [(6, 0, categories.ids)] if categories else False,
                    'sequence': menu.sequence,
                    'active': menu.active,
                    'group_ids': [(6, 0, menu.groups_id.ids)],
                    'action_id': action.id,
                    'menu_id': menu.id,
                })
            self.sudo().create(vals_list)
        params.set_param(BOOTSTRAP_PARAM, '1')


class PosScreenStage(models.Model):
    """Etapa de una pantalla: una por estado de la comanda. "Pendiente" tiene los
    tiempos de amarillo y rojo; si se dejan vacíos, se usan los del punto de venta."""
    _name = 'sv.pos.screen.stage'
    _description = 'Etapa de pantalla de preparación'
    _order = 'sequence, id'

    screen_id = fields.Many2one('sv.pos.screen', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    state = fields.Selection(STAGES, string='Nombre', required=True, readonly=True)
    label = fields.Char(
        string='Título en pantalla', translate=True,
        help='Título de la columna de esta etapa. Vacío: "Pedidos Pendientes" / "Pedidos Listos", '
             'o "En preparación" / "Listo para retirar" en la pantalla de clientes.')
    warn_minutes = fields.Integer(
        string='Alerta amarilla (min)',
        help='Minutos de espera a partir de los cuales el pedido se pone amarillo. '
             'Vacío: el del punto de venta.')
    late_minutes = fields.Integer(
        string='Alerta roja (min)',
        help='Minutos de espera a partir de los cuales el pedido se pone rojo (atrasado) y suena el aviso. '
             'Vacío: el del punto de venta.')

    _sql_constraints = [
        ('screen_state_uniq', 'unique(screen_id, state)', 'Cada etapa aparece una sola vez por pantalla.'),
    ]

    @api.constrains('state', 'warn_minutes', 'late_minutes')
    def _check_minutes(self):
        for stage in self.filtered(lambda s: s.state == 'pending' and (s.warn_minutes or s.late_minutes)):
            if stage.warn_minutes < 1 or stage.late_minutes <= stage.warn_minutes:
                raise ValidationError(_(
                    'En "Pendiente", la alerta amarilla debe ser de al menos 1 minuto '
                    'y la roja mayor que la amarilla.'))
