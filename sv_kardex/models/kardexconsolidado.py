# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################
import base64
import json
import requests
import logging
import time
from datetime import datetime
from collections import OrderedDict
from odoo import api, fields, models,_
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval
_logger = logging.getLogger(__name__)



class kardexconsolidado(models.Model):
    _inherit='sv.kardex'
    
    def get_valoresdetalle_consolidado(self, product_id):
        """
        Obtiene los valores consolidados del kardex agrupados por tipo de movimiento
        En lugar de mostrar cada línea, agrupa por tipo_mov y suma cantidades/valores
        """
        self.ensure_one()
        
        # Construir filtro de ubicaciones dinámicamente (igual que en kardex normal)
        location_filter = ""
        params = [product_id, self.fecha1, self.fecha2]
        
        if not self.todas_ubicaciones and self.ubicacion_ids:
            location_ids = tuple(self.ubicacion_ids.ids)
            if len(location_ids) == 1:
                location_filter = "and (sm.location_id = %s or sm.location_dest_id = %s)"
                params.extend([location_ids[0], location_ids[0]])
            else:
                location_filter = "and (sm.location_id in %s or sm.location_dest_id in %s)"
                params.extend([location_ids, location_ids])
        
        query = f"""
WITH StockMoves AS (
    select  svl.create_date,
        case when svl.quantity > 0 then slt."name" 
             when svl.quantity < 0 then sls."name" 
             else rc."name"  end as bodega_sucursal,
        sm.product_id,
        COALESCE(uom.name->>'es_ES', uom.name->>'en_US') as uom_name,
        coalesce (sp."name",coalesce(slc."name",sm."name")) as transaccion,
        COALESCE(svl.quantity, 0) as quantity,
        COALESCE(svl.value, 0) as value
    from stock_move sm
    inner join stock_location sls on sm.location_id=sls.id 
    inner join stock_location slt on sm.location_dest_id=slt.id
    inner join stock_valuation_layer svl  on svl.stock_move_id =sm.id 
    inner join res_company rc on svl.company_id =rc.id
    inner join product_product pp on sm.product_id = pp.id
    inner join product_template pt on pp.product_tmpl_id = pt.id
    inner join uom_uom uom on pt.uom_id = uom.id
    left join account_move am on svl.account_move_id=am.id 
    left join stock_picking sp ON sm.picking_id =sp.id 
    left join stock_landed_cost slc on svl.stock_landed_cost_id =slc.id 
    where sm.product_id = %s and svl.create_date >= %s and svl.create_date <= %s
    {location_filter}
)
-- Consolidar en una sola linea
select 
    MAX(uom_name) as uom_name,
    SUM(CASE WHEN quantity > 0 THEN quantity ELSE 0 END) as total_entrada_qty,
    SUM(CASE WHEN quantity > 0 THEN value ELSE 0 END) as total_entrada_val,
    SUM(CASE WHEN quantity < 0 THEN quantity ELSE 0 END) as total_salida_qty,
    SUM(CASE WHEN quantity < 0 THEN value ELSE 0 END) as total_salida_val
from StockMoves
        """
        
        self._cr.execute(query, tuple(params))
        # Retorna una lista con una sola tupla (o vacia)
        return self._cr.fetchall()
    
    def get_consolidado_page_data(self, rows_per_page=40):
        """
        Pre-computa todas las filas del consolidado en 1 sola query SQL.
        Sin iteración ORM. Devuelve chunks con subtotales y total general.

        Modo "todas las bodegas": usa SVL directo — cuadra exacto con PDF de referencia.
        Modo "por bodega": usa stock_move para qty (captura transferencias internas que
        SVL no registra) + AVCO global de SVL para val. Suma por bodega = total global.
        """
        self.ensure_one()
        product_ids = list(self.product_ids.ids)
        if self.categ_ids:
            categ_products = self.env['product.product'].search([
                ('categ_id', 'in', self.categ_ids.ids),
                ('is_storable', '=', True),
                ('active', '=', True),
            ]).ids
            product_ids = list(set(product_ids + list(categ_products)))
        if not product_ids:
            # fallback: todos los almacenables activos de la compañía
            product_ids = list(self.env['product.product'].search([
                ('is_storable', '=', True),
                ('active', '=', True),
                ('company_id', 'in', [self.company_id.id, False]),
            ]).ids)
        if not product_ids:
            return []

        por_bodega = not self.todas_ubicaciones and bool(self.ubicacion_ids)
        location_ids = []
        if por_bodega:
            # Expandir a ubicaciones hijas para capturar movimientos en sub-ubicaciones
            child_locs = self.env['stock.location'].search(
                [('id', 'child_of', self.ubicacion_ids.ids)]
            )
            location_ids = list(child_locs.ids)

        if por_bodega:
            rows = self._query_consolidado_por_bodega(product_ids, location_ids)
        else:
            rows = self._query_consolidado_todas(product_ids)

        all_rows = []
        for row in rows:
            all_rows.append(row)

        def _sum(lst, key):
            return sum(r[key] for r in lst)

        keys = ('cant_ini', 'val_ini', 'ent_qty', 'ent_val',
                'sal_qty', 'sal_val', 'saldo_qty', 'saldo_val')
        grand_total = {k: _sum(all_rows, k) for k in keys}

        chunks = []
        for i in range(0, max(len(all_rows), 1), rows_per_page):
            chunk_rows = all_rows[i:i + rows_per_page]
            chunks.append({'rows': chunk_rows,
                           'subtotal': {k: _sum(chunk_rows, k) for k in keys}})

        total_pages = len(chunks)
        for idx, c in enumerate(chunks):
            c['page_num']    = idx + 1
            c['total_pages'] = total_pages
            c['is_last']     = idx == total_pages - 1
            if c['is_last']:
                c['grand_total'] = grand_total

        return chunks

    def _build_row(self, ref, pname, uom_name, cant_ini, val_ini,
                   ent_qty, ent_val, sal_qty, sal_val):
        saldo_qty = cant_ini + ent_qty - sal_qty
        saldo_val = val_ini  + ent_val  - sal_val
        return {
            'default_code': ref or '',
            'product_name': pname,
            'uom_name':     uom_name,
            'cant_ini':  float(cant_ini),
            'val_ini':   float(val_ini),
            'costo_ini': float(val_ini / cant_ini) if cant_ini else 0.0,
            'ent_qty':   float(ent_qty),
            'ent_val':   float(ent_val),
            'costo_ent': float(ent_val / ent_qty) if ent_qty else 0.0,
            'sal_qty':   float(sal_qty),
            'sal_val':   float(sal_val),
            'costo_sal': float(sal_val / sal_qty) if sal_qty else 0.0,
            'saldo_qty': float(saldo_qty),
            'saldo_val': float(saldo_val),
            'costo_fin': float(saldo_val / saldo_qty) if saldo_qty else 0.0,
        }

    def _query_consolidado_todas(self, product_ids):
        """SVL directo — correcto para todas las bodegas (transferencias internas se cancelan)."""
        self._cr.execute("""
            SELECT
                pp.id,
                pp.default_code,
                COALESCE(pt.name->>'es_ES', pt.name->>'en_US', '')   AS product_name,
                COALESCE(uom.name->>'es_ES', uom.name->>'en_US', '') AS uom_name,
                COALESCE(ini.cant, 0)                                  AS cant_ini,
                COALESCE(ini.val,  0)                                  AS val_ini,
                COALESCE(mov.ent_qty, 0)                               AS ent_qty,
                COALESCE(mov.ent_val, 0)                               AS ent_val,
                COALESCE(-mov.sal_qty, 0)                              AS sal_qty,
                COALESCE(-mov.sal_val, 0)                              AS sal_val
            FROM product_product pp
            JOIN product_template pt ON pp.product_tmpl_id = pt.id
            JOIN uom_uom uom         ON pt.uom_id = uom.id
            LEFT JOIN (
                SELECT product_id,
                       SUM(quantity) AS cant,
                       SUM(value)    AS val
                FROM stock_valuation_layer
                WHERE product_id = ANY(%s)
                  AND create_date < %s
                GROUP BY product_id
            ) ini ON ini.product_id = pp.id
            LEFT JOIN (
                SELECT sm.product_id,
                       SUM(CASE WHEN svl.quantity > 0 THEN svl.quantity ELSE 0 END) AS ent_qty,
                       SUM(CASE WHEN svl.quantity > 0 THEN svl.value    ELSE 0 END) AS ent_val,
                       SUM(CASE WHEN svl.quantity < 0 THEN svl.quantity ELSE 0 END) AS sal_qty,
                       SUM(CASE WHEN svl.quantity < 0 THEN svl.value    ELSE 0 END) AS sal_val
                FROM stock_move sm
                JOIN stock_valuation_layer svl ON svl.stock_move_id = sm.id
                WHERE sm.product_id = ANY(%s)
                  AND svl.create_date >= %s
                  AND svl.create_date <= %s
                GROUP BY sm.product_id
            ) mov ON mov.product_id = pp.id
            WHERE pp.id = ANY(%s)
            ORDER BY pp.default_code NULLS LAST,
                     COALESCE(pt.name->>'es_ES', pt.name->>'en_US')
        """, [
            product_ids, self.fecha1,
            product_ids, self.fecha1, self.fecha2,
            product_ids,
        ])

        rows = []
        for (__, ref, pname, uom_name,
             cant_ini, val_ini,
             ent_qty, ent_val,
             sal_qty, sal_val) in self._cr.fetchall():
            rows.append(self._build_row(
                ref, pname, uom_name,
                cant_ini, val_ini,
                ent_qty, ent_val,
                sal_qty, sal_val,
            ))
        return rows

    def _query_consolidado_por_bodega(self, product_ids, location_ids):
        """
        Por bodega: stock_move para qty (captura transferencias internas) +
        AVCO global de SVL para val. El costo es el mismo para ini/ent/sal/saldo.
        """
        if len(location_ids) == 1:
            loc_param   = location_ids[0]
            dest_filter = "AND sm.location_dest_id = %s"
            src_filter  = "AND sm.location_id = %s"
        else:
            loc_param   = location_ids
            dest_filter = "AND sm.location_dest_id = ANY(%s)"
            src_filter  = "AND sm.location_id = ANY(%s)"

        self._cr.execute(f"""
            WITH avco AS (
                -- AVCO global por producto al inicio del periodo (SVL directo, incluye huérfanos)
                SELECT product_id,
                       CASE WHEN SUM(quantity) != 0
                            THEN SUM(value) / SUM(quantity)
                            ELSE 0 END AS unit_cost
                FROM stock_valuation_layer
                WHERE product_id = ANY(%s)
                  AND create_date < %s
                GROUP BY product_id
            ),
            ini AS (
                -- qty neta por bodega antes del periodo via stock_move
                SELECT product_id, SUM(qty) AS cant
                FROM (
                    SELECT sm.product_id, SUM(sm.quantity) AS qty
                    FROM stock_move sm
                    WHERE sm.state = 'done'
                      AND sm.product_id = ANY(%s)
                      AND sm.date::date < %s
                      {dest_filter}
                    GROUP BY sm.product_id
                    UNION ALL
                    SELECT sm.product_id, -SUM(sm.quantity)
                    FROM stock_move sm
                    WHERE sm.state = 'done'
                      AND sm.product_id = ANY(%s)
                      AND sm.date::date < %s
                      {src_filter}
                    GROUP BY sm.product_id
                ) t
                GROUP BY product_id
            ),
            mov AS (
                -- entradas y salidas en el periodo via stock_move
                SELECT product_id, SUM(ent) AS ent_qty, SUM(sal) AS sal_qty
                FROM (
                    SELECT sm.product_id, SUM(sm.quantity) AS ent, 0::numeric AS sal
                    FROM stock_move sm
                    WHERE sm.state = 'done'
                      AND sm.product_id = ANY(%s)
                      AND sm.date::date >= %s
                      AND sm.date::date <= %s
                      {dest_filter}
                    GROUP BY sm.product_id
                    UNION ALL
                    SELECT sm.product_id, 0::numeric, SUM(sm.quantity)
                    FROM stock_move sm
                    WHERE sm.state = 'done'
                      AND sm.product_id = ANY(%s)
                      AND sm.date::date >= %s
                      AND sm.date::date <= %s
                      {src_filter}
                    GROUP BY sm.product_id
                ) t
                GROUP BY product_id
            )
            SELECT
                pp.id,
                pp.default_code,
                COALESCE(pt.name->>'es_ES', pt.name->>'en_US', '')   AS product_name,
                COALESCE(uom.name->>'es_ES', uom.name->>'en_US', '') AS uom_name,
                COALESCE(ini.cant, 0)                                  AS cant_ini,
                COALESCE(avco.unit_cost, 0)                            AS unit_cost,
                COALESCE(mov.ent_qty, 0)                               AS ent_qty,
                COALESCE(mov.sal_qty, 0)                               AS sal_qty
            FROM product_product pp
            JOIN product_template pt ON pp.product_tmpl_id = pt.id
            JOIN uom_uom uom         ON pt.uom_id = uom.id
            LEFT JOIN avco ON avco.product_id = pp.id
            LEFT JOIN ini  ON ini.product_id  = pp.id
            LEFT JOIN mov  ON mov.product_id  = pp.id
            WHERE pp.id = ANY(%s)
              AND (ini.cant IS NOT NULL OR mov.ent_qty IS NOT NULL OR mov.sal_qty IS NOT NULL)
            ORDER BY pp.default_code NULLS LAST,
                     COALESCE(pt.name->>'es_ES', pt.name->>'en_US')
        """, [
            product_ids, self.fecha1,                          # avco
            product_ids, self.fecha1, loc_param,               # ini dest
            product_ids, self.fecha1, loc_param,               # ini src
            product_ids, self.fecha1, self.fecha2, loc_param,  # mov dest
            product_ids, self.fecha1, self.fecha2, loc_param,  # mov src
            product_ids,                                       # WHERE
        ])

        rows = []
        for (__, ref, pname, uom_name,
             cant_ini, unit_cost,
             ent_qty, sal_qty) in self._cr.fetchall():
            unit_cost = float(unit_cost)
            cant_ini  = float(cant_ini)
            ent_qty   = float(ent_qty)
            sal_qty   = float(sal_qty)
            val_ini   = cant_ini * unit_cost
            ent_val   = ent_qty  * unit_cost
            sal_val   = sal_qty  * unit_cost
            rows.append(self._build_row(
                ref, pname, uom_name,
                cant_ini, val_ini,
                ent_qty, ent_val,
                sal_qty, sal_val,
            ))
        return rows

    def print_kardex_consolidado(self):
        """Imprime el reporte de kardex consolidado"""
        self.ensure_one()
        return self.env.ref('sv_kardex.action_report_kardex_consolidado').report_action(self)
