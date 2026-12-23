# -*- coding: utf-8 -*-
"""Diagnóstico de la configuración de los puntos de venta (solo lectura).

Uso, desde el servidor:
    sudo docker exec -i demo odoo shell -d demo < /home/odoo/demo-ipcom/odoo/addons/sv_point_of_sale/tools/diagnostico_pos.py

No modifica nada: imprime la configuración de cada punto de venta y marca con
"REVISAR" lo que suele causar que los datos no salgan bien.
"""
# Solo los puntos de venta activos. Cambia a True para incluir los archivados.
INCLUIR_ARCHIVADOS = False
configs = env['pos.config'].with_context(active_test=not INCLUIR_ARCHIVADOS).search([])
Product = env['product.product']


def line(text=''):
    print(text)


def flag(ok, text):
    line(('   OK       ' if ok else '   REVISAR  ') + text)


line('=' * 78)
line('PUNTOS DE VENTA: %d' % len(configs))
line('=' * 78)

locations = {}
for cfg in configs:
    picking = cfg.picking_type_id
    loc = picking.default_location_src_id
    locations[cfg.id] = loc.id
    line('')
    line('>> %s (id %s)%s' % (cfg.name, cfg.id, '' if cfg.active else '  [ARCHIVADO]'))
    line('   Empresa: %s | Moneda: %s' % (cfg.company_id.name, cfg.currency_id.name))
    line('   Modo autoservicio: %s | Estado: %s' % (cfg.self_ordering_mode, getattr(cfg, 'status', '?')))
    line('   Tipo de operación: %s' % (picking.display_name or '— vacío —'))
    line('   Ubicación de origen (de donde descuenta stock): %s' % (loc.complete_name or '— vacía —'))
    line('   Métodos de pago: %s' % (', '.join(cfg.payment_method_ids.mapped('name')) or '— ninguno —'))
    line('   Lista de precios: %s | Fiscal: %s' % (cfg.pricelist_id.name or 'la del cliente/ninguna', cfg.default_fiscal_position_id.name or '—'))
    line('   Categorías limitadas: %s (%s)' % (cfg.limit_categories, ', '.join(cfg.iface_available_categ_ids.mapped('name')) or 'todas'))
    line('   Restringir sin stock: %s | Tipo de stock: %s' % (cfg.is_restrict_product, cfg.stock_type))
    line('   Categorías permitidas para cocina: %s' % (', '.join(cfg.categorias_permitidas_ids.mapped('name')) or '— ninguna —'))
    line('   Cargo por llevar: %s | Avisos de stock a: %s' % (
        cfg.sv_takeout_fee_product_id.display_name or '—',
        ', '.join(cfg.stock_alert_user_ids.mapped('name')) or '—'))
    line('   Tiempos de cocina: amarillo %s min, rojo %s min' % (cfg.kitchen_warn_minutes, cfg.kitchen_late_minutes))
    if cfg.self_ordering_mode != 'nothing':
        line('   Autoservicio -> usuario por defecto: %s | pagar: %s | idiomas: %s' % (
            cfg.self_ordering_default_user_id.name,
            cfg.self_ordering_pay_after,
            ', '.join(cfg.self_ordering_available_language_ids.mapped('name')) or '—'))

    flag(bool(picking), 'Tiene tipo de operación')
    flag(bool(loc), 'El tipo de operación tiene ubicación de origen (sin ella no se valida el stock)')
    flag(bool(cfg.payment_method_ids), 'Tiene métodos de pago')
    if cfg.self_ordering_mode != 'nothing':
        flag(bool(cfg.self_ordering_default_user_id), 'Autoservicio con usuario por defecto')
        flag(bool(cfg.has_active_session), 'Tiene una sesión abierta (el autoservicio la necesita)')
    flag(not (cfg.limit_categories and not cfg.iface_available_categ_ids),
         'Si limita categorías, eligió cuáles')

# Comparación de ubicaciones entre puntos de venta
line('')
line('-' * 78)
distinct = set(locations.values())
line('UBICACIONES DE STOCK: %d distintas para %d puntos de venta' % (len(distinct), len(configs)))
if len(distinct) < len(configs):
    line('   Varios puntos de venta descuentan de la MISMA ubicación:')
    for loc_id in distinct:
        names = [c.name for c in configs if locations[c.id] == loc_id]
        if len(names) > 1:
            line('     %s -> %s' % (env['stock.location'].browse(loc_id).complete_name, ', '.join(names)))
    line('   (Puede ser correcto si comparten cocina; si cada uno tiene su bodega, REVISAR.)')

# Diferencias entre los puntos de venta activos
line('')
line('-' * 78)
line('DIFERENCIAS entre puntos de venta activos')
comparar = [
    ('payment_method_ids', 'Métodos de pago'), ('picking_type_id', 'Tipo de operación'),
    ('pricelist_id', 'Lista de precios'), ('default_fiscal_position_id', 'Posición fiscal'),
    ('limit_categories', 'Limita categorías'), ('iface_available_categ_ids', 'Categorías del POS'),
    ('is_restrict_product', 'Restringir sin stock'), ('stock_type', 'Tipo de stock'),
    ('categorias_permitidas_ids', 'Categorías para cocina'), ('self_ordering_mode', 'Modo autoservicio'),
    ('self_ordering_default_user_id', 'Usuario del autoservicio'),
    ('self_ordering_available_language_ids', 'Idiomas del autoservicio'),
]
if len(configs) > 1:
    for fname, label in comparar:
        values = {}
        for cfg in configs:
            value = cfg[fname]
            text = ', '.join(value.mapped('display_name')) if hasattr(value, 'mapped') else str(value)
            values.setdefault(text or '— vacío —', []).append(cfg.name)
        if len(values) > 1:
            line('   %s:' % label)
            for text, names in values.items():
                line('      %-45s <- %s' % (text, ', '.join(names)))
else:
    line('   (solo hay un punto de venta activo)')

# Productos
line('')
line('-' * 78)
pos_products = Product.search([('available_in_pos', '=', True)])
line('PRODUCTOS disponibles en el POS: %d' % len(pos_products))
if 'self_order_available' in Product._fields:
    line('   También disponibles en autoservicio: %d' % len(pos_products.filtered('self_order_available')))
if 'self_order_available' in Product._fields:
    fuera = pos_products.filtered(lambda p: not p.self_order_available)
    if fuera:
        line('   NO disponibles en autoservicio (el kiosko no los muestra): %s' % ', '.join(fuera.mapped('display_name')))
no_categ = pos_products.filtered(lambda p: not p.pos_categ_ids)
flag(not no_categ, 'Todos tienen categoría de POS (sin categoría salen en "Sin categoría")')
for p in no_categ[:15]:
    line('      - %s' % p.display_name)
no_price = pos_products.filtered(lambda p: p.type != 'combo' and not p.lst_price)
flag(not no_price, 'Todos tienen precio de venta')
for p in no_price[:15]:
    line('      - %s' % p.display_name)
services = pos_products.filtered(lambda p: p.type == 'service')
if services:
    line('   Servicios disponibles en el POS (pueden aparecer como producto): %s' % ', '.join(services.mapped('name')))

# Combos
line('')
line('-' * 78)
# Solo combos usados por productos de tipo combo activos (los del demo de Odoo se ignoran)
used = env['product.template'].search([('type', '=', 'combo'), ('available_in_pos', '=', True)]).mapped('combo_ids')
combos = used
line('COMBOS en uso (grupos de opciones): %d' % len(combos))
for combo in combos:
    items = combo.combo_item_ids
    archived = items.filtered(lambda i: not i.product_id.active)
    not_pos = items.filtered(lambda i: i.product_id.active and not i.product_id.available_in_pos)
    if archived or not_pos or not items:
        line('   REVISAR  "%s": %s%s%s' % (
            combo.name,
            'sin opciones ' if not items else '',
            ('opciones archivadas: %s ' % ', '.join(archived.mapped('product_id.display_name'))) if archived else '',
            ('opciones no disponibles en POS: %s' % ', '.join(not_pos.mapped('product_id.display_name'))) if not_pos else ''))

# Recetas
line('')
line('-' * 78)
boms = env['mrp.bom'].search([('type', '=', 'phantom')])
line('RECETAS (kits): %d' % len(boms))
recipe_templates = boms.mapped('product_tmpl_id')
for tmpl in recipe_templates:
    variants = tmpl.product_variant_ids
    if len(variants) > 1:
        covered = boms.filtered(lambda b: b.product_tmpl_id == tmpl).mapped('product_id')
        general = boms.filtered(lambda b: b.product_tmpl_id == tmpl and not b.product_id)
        missing = variants - covered if not general else env['product.product']
        if missing:
            line('   REVISAR  %s: variantes sin receta: %s' % (tmpl.name, ', '.join(missing.mapped('display_name'))))
# Productos de cocina sin receta
kitchen = pos_products.filtered(lambda p: p.type == 'consu' and p.is_storable is False and p.id not in boms.mapped('product_tmpl_id.product_variant_ids').ids)
line('   Productos vendibles sin control de inventario ni receta (no descuentan stock): %d' % len(kitchen))
line('')
line('Fin del diagnóstico.')
