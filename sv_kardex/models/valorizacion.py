# -*- coding: utf-8 -*-
"""
Wizard de Valorización de Inventario por Bodega.

Calcula, a la fecha indicada, el saldo en cantidad y valor de cada producto
en cada ubicación interna, usando stock.valuation.layer + stock.move.
"""
import logging
from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class SvValorizacion(models.TransientModel):
    _name = 'sv.valorizacion'
    _description = 'Valorización de Inventario por Bodega'

    fecha = fields.Date(
        string='Fecha de corte',
        required=True,
        default=fields.Date.today,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Compañía',
        default=lambda self: self.env.company,
        required=True,
    )
    location_ids = fields.Many2many(
        'stock.location',
        string='Bodegas',
        domain=[('usage', '=', 'internal')],
        help='Dejar vacío para incluir todas las bodegas internas.',
    )
    todas_ubicaciones = fields.Boolean(
        string='Todas las bodegas',
        default=True,
    )
    solo_con_stock = fields.Boolean(
        string='Solo productos con saldo ≠ 0',
        default=True,
    )

    # ─────────────────────────────────────────────
    # Acción principal
    # ─────────────────────────────────────────────

    def action_print_pdf(self):
        self.ensure_one()
        return self.env.ref('sv_kardex.action_report_valorizacion').report_action(self)

    # ─────────────────────────────────────────────
    # Datos para el reporte (1 sola query SQL)
    # ─────────────────────────────────────────────

    def get_valorizacion_data(self):
        """
        Retorna lista de dicts con la valorización por producto × bodega
        a la fecha de corte, ordenada por bodega y referencia de producto.

        Estructura por fila:
          bodega, ref, product_name, uom_name, qty, unit_cost, total_val

        Qty por bodega: stock.move (historial real de movimientos).
        Costo unitario: SVL global (AVCO total_val / total_qty por producto).
        Las transferencias internal→internal no generan SVL en Odoo 18,
        por eso no se puede usar SVL para qty por bodega.
        """
        self.ensure_one()

        location_filter = ""
        base_params = [
            self.company_id.id, self.fecha,   # move_qty entradas
            self.company_id.id, self.fecha,   # move_qty salidas
            self.company_id.id, self.fecha,   # product_cost SVL
        ]
        loc_params = []

        if not self.todas_ubicaciones and self.location_ids:
            child_locs = self.env['stock.location'].search(
                [('id', 'child_of', self.location_ids.ids)]
            )
            loc_ids = list(child_locs.ids)
            if len(loc_ids) == 1:
                location_filter = "AND sl.id = %s"
                loc_params.append(loc_ids[0])
            else:
                location_filter = "AND sl.id = ANY(%s)"
                loc_params.append(loc_ids)

        having_clause = "HAVING ABS(SUM(mq.qty)) > 0.000001" \
            if self.solo_con_stock else ""

        self._cr.execute(f"""
            WITH move_qty AS (
                -- Entradas a ubicación interna (historial stock.move)
                SELECT
                    sm.location_dest_id  AS location_id,
                    sm.product_id,
                    SUM(sm.quantity) AS qty
                FROM stock_move sm
                JOIN stock_location sl ON sm.location_dest_id = sl.id
                WHERE sm.state = 'done'
                  AND sm.company_id = %s
                  AND sm.date::date <= %s
                  AND sl.usage = 'internal'
                GROUP BY sm.location_dest_id, sm.product_id

                UNION ALL

                -- Salidas de ubicación interna
                SELECT
                    sm.location_id       AS location_id,
                    sm.product_id,
                    -SUM(sm.quantity) AS qty
                FROM stock_move sm
                JOIN stock_location sl ON sm.location_id = sl.id
                WHERE sm.state = 'done'
                  AND sm.company_id = %s
                  AND sm.date::date <= %s
                  AND sl.usage = 'internal'
                GROUP BY sm.location_id, sm.product_id
            ),
            product_cost AS (
                -- Costo unitario AVCO global por producto (SVL)
                SELECT
                    svl.product_id,
                    CASE WHEN SUM(svl.quantity) != 0
                         THEN SUM(svl.value) / SUM(svl.quantity)
                         ELSE 0 END AS unit_cost
                FROM stock_valuation_layer svl
                WHERE svl.company_id = %s
                  AND svl.create_date::date <= %s
                GROUP BY svl.product_id
            )
            SELECT
                COALESCE(sl.complete_name, sl.name)                          AS bodega,
                pp.default_code                                               AS ref,
                COALESCE(pt.name->>'es_ES', pt.name->>'en_US', '')           AS product_name,
                COALESCE(uom.name->>'es_ES', uom.name->>'en_US', '')         AS uom_name,
                ROUND(SUM(mq.qty)::numeric, 4)                               AS qty,
                ROUND(pc.unit_cost::numeric, 4)                              AS unit_cost,
                ROUND((SUM(mq.qty) * pc.unit_cost)::numeric, 2)              AS total_val
            FROM move_qty mq
            JOIN product_cost pc  ON mq.product_id   = pc.product_id
            JOIN stock_location sl ON mq.location_id  = sl.id
            JOIN product_product pp ON mq.product_id  = pp.id
            JOIN product_template pt ON pp.product_tmpl_id = pt.id
            JOIN uom_uom uom         ON pt.uom_id = uom.id
            WHERE sl.usage = 'internal'
              AND (sl.company_id = %s OR sl.company_id IS NULL)
              {location_filter}
            GROUP BY sl.id, sl.complete_name, sl.name,
                     pp.id, pp.default_code, pt.name, uom.name,
                     pc.unit_cost
            {having_clause}
            ORDER BY COALESCE(sl.complete_name, sl.name),
                     pp.default_code NULLS LAST,
                     COALESCE(pt.name->>'es_ES', pt.name->>'en_US')
        """, base_params + [self.company_id.id] + loc_params)

        rows = []
        for bodega, ref, pname, uom, qty, unit_cost, total_val in self._cr.fetchall():
            rows.append({
                'bodega':       bodega or '',
                'ref':          ref or '',
                'product_name': pname or '',
                'uom_name':     uom or '',
                'qty':          float(qty or 0),
                'unit_cost':    float(unit_cost or 0),
                'total_val':    float(total_val or 0),
            })
        return rows

    def get_valorizacion_grouped(self):
        """
        Retorna lista de grupos para el reporte:
          [{'bodega': str, 'rows': [...], 'subtotal_qty': float, 'subtotal_val': float}, ...]
        + grand_total dict
        """
        rows = self.get_valorizacion_data()

        groups = []
        current_bodega = None
        current_group = None

        for row in rows:
            if row['bodega'] != current_bodega:
                current_bodega = row['bodega']
                current_group = {
                    'bodega': current_bodega,
                    'rows': [],
                    'subtotal_qty': 0.0,
                    'subtotal_val': 0.0,
                }
                groups.append(current_group)
            current_group['rows'].append(row)
            current_group['subtotal_qty'] += row['qty']
            current_group['subtotal_val'] += row['total_val']

        positive_val = sum(g['subtotal_val'] for g in groups if g['subtotal_val'] > 0)
        grand_total = {
            'qty': sum(g['subtotal_qty'] for g in groups),
            'val': sum(g['subtotal_val'] for g in groups),
            'val_base': positive_val if positive_val > 0 else 1,
        }
        return groups, grand_total
