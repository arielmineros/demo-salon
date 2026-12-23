# -*- coding: utf-8 -*-
"""
Queries SQL del kardex.

Contiene:
  - get_valores          → saldo inicial (cantidad + valor) antes del período
  - get_valoresdetalle   → movimientos de 1 producto (query individual)
  - get_valoresdetalle_batch → movimientos de N productos en 1 sola query (optimizado)
"""
from odoo import models


class KardexQueries(models.Model):
    _inherit = 'sv.kardex'

    # ─────────────────────────────────────────────
    # Saldo inicial
    # ─────────────────────────────────────────────

    def get_valores(self, product_id):
        """Retorna (cantidad, valor) acumulados ANTES de fecha1 (saldo inicial).

        - Todas las bodegas: SVL directo (transferencias internas se cancelan).
        - Por bodega: stock_move neto × AVCO global (igual que consolidado).
          SVL no sirve para per-bodega porque transferencias internas no generan SVL.
        """
        self.ensure_one()

        if not self.todas_ubicaciones and self.ubicacion_ids:
            # Expandir a sub-ubicaciones hijas
            child_locs = self.env['stock.location'].search(
                [('id', 'child_of', self.ubicacion_ids.ids)]
            )
            location_ids = list(child_locs.ids)

            if len(location_ids) == 1:
                loc_param  = location_ids[0]
                dest_sql   = "AND location_dest_id = %s"
                src_sql    = "AND location_id = %s"
            else:
                loc_param  = location_ids
                dest_sql   = "AND location_dest_id = ANY(%s)"
                src_sql    = "AND location_id = ANY(%s)"

            # AVCO global antes de fecha1 (SVL directo, incluye huérfanos)
            self._cr.execute("""
                SELECT CASE WHEN SUM(quantity) != 0
                            THEN SUM(value) / SUM(quantity)
                            ELSE 0 END
                FROM stock_valuation_layer
                WHERE product_id = %s AND create_date < %s
            """, (product_id, self.fecha1))
            avco = float(self._cr.fetchone()[0] or 0.0)

            # qty neta en la bodega antes de fecha1
            self._cr.execute(f"""
                SELECT COALESCE(SUM(qty), 0)
                FROM (
                    SELECT SUM(quantity) AS qty
                    FROM stock_move
                    WHERE state = 'done' AND product_id = %s
                      AND date::date < %s
                      {dest_sql}
                    UNION ALL
                    SELECT -SUM(quantity)
                    FROM stock_move
                    WHERE state = 'done' AND product_id = %s
                      AND date::date < %s
                      {src_sql}
                ) t
            """, (product_id, self.fecha1, loc_param,
                  product_id, self.fecha1, loc_param))
            cant = float(self._cr.fetchone()[0] or 0.0)
            return (cant, cant * avco)

        # Todas las bodegas: SVL directo
        self._cr.execute(
            'SELECT COALESCE(SUM(svl.quantity), 0), COALESCE(SUM(svl.value), 0) '
            'FROM stock_valuation_layer svl '
            'WHERE svl.product_id = %s AND svl.create_date < %s',
            (product_id, self.fecha1),
        )
        row = self._cr.fetchone()
        return (row[0], row[1])

    # ─────────────────────────────────────────────
    # Movimientos detallados — 1 producto
    # ─────────────────────────────────────────────

    def get_valoresdetalle(self, product_id):
        """
        Movimientos del período para un solo producto.
        Incluye traslados internos aunque no tengan stock_valuation_layer
        (productos con precio estándar).
        Retorna lista de tuplas con 18 columnas (mismo formato que get_valoresdetalle_batch).
        """
        self.ensure_one()

        location_filter = ""
        partner_filter = ""
        # Fechas duplicadas: 1ª para SVL, 2ª para traslados internos sin SVL
        params = [product_id, self.fecha1, self.fecha2, self.fecha1, self.fecha2]

        if not self.todas_ubicaciones and self.ubicacion_ids:
            location_ids = tuple(self.ubicacion_ids.ids)
            if len(location_ids) == 1:
                location_filter = "AND (sm.location_id = %s OR sm.location_dest_id = %s)"
                params.extend([location_ids[0], location_ids[0]])
            else:
                location_filter = "AND (sm.location_id IN %s OR sm.location_dest_id IN %s)"
                params.extend([location_ids, location_ids])

        if self.partner_id:
            partner_filter = "AND (sp.partner_id = %s OR pos_pf.partner_id = %s)"
            params.extend([self.partner_id.id, self.partner_id.id])

        query = f"""
WITH StockMoves AS (
    SELECT
        COALESCE(svl.create_date, sm.date)                  AS create_date,
        CASE WHEN sls.usage = 'internal' AND slt.usage = 'internal'
                  THEN sls."name" || ' → ' || slt."name"
             WHEN COALESCE(svl.quantity, sm.product_qty) > 0 THEN slt."name"
             WHEN COALESCE(svl.quantity, sm.product_qty) < 0 THEN sls."name"
             ELSE rc."name" END                              AS bodega_sucursal,
        sm.product_id,
        COALESCE(uom.name->>'es_ES', uom.name->>'en_US')    AS uom_name,
        COALESCE(sp."name", COALESCE(slc."name", sm."name")) AS transaccion,
        CASE WHEN sls.usage = 'internal' AND slt.usage = 'internal'        THEN 'TRASLADO INTERNO'
             WHEN COALESCE(svl.quantity, 0) > 0 AND sm.purchase_line_id IS NOT NULL THEN 'COMPRA'
             WHEN COALESCE(svl.quantity, 0) > 0 AND sp.id IS NOT NULL      THEN 'INGRESO'
             WHEN COALESCE(svl.quantity, 0) > 0 AND sp.id IS NULL          THEN 'AJUSTE +'
             WHEN COALESCE(svl.quantity, 0) = 0 AND svl.stock_landed_cost_id IS NOT NULL THEN 'IMPORTACION'
             WHEN COALESCE(svl.quantity, 0) = 0 AND svl.stock_landed_cost_id IS NULL     THEN 'REVALORIZACION'
             WHEN COALESCE(svl.quantity, 0) < 0 AND sm.sale_line_id IS NOT NULL THEN 'VENTA'
             WHEN COALESCE(svl.quantity, 0) < 0 AND sp.id IS NOT NULL      THEN 'SALIDA'
             WHEN COALESCE(svl.quantity, 0) < 0 AND sp.id IS NULL          THEN 'AJUSTE -'
             ELSE '-' END                                    AS tipo_mov,
        COALESCE(svl.quantity, sm.product_qty)               AS quantity,
        sp."name"                                            AS picking,
        sm.purchase_line_id                                  AS po,
        sm.sale_line_id                                      AS so,
        slc.declaracion,
        am."name"                                            AS partida,
        COALESCE(svl.value, 0)                               AS value,
        sp.pos_order_id                                      AS pos_order,
        sm.location_dest_id                                  AS loc_dest_id,
        svl.unit_cost                                        AS unit_cost
    FROM stock_move sm
    INNER JOIN stock_location          sls ON sls.id = sm.location_id
    INNER JOIN stock_location          slt ON slt.id = sm.location_dest_id
    LEFT  JOIN stock_valuation_layer   svl ON svl.stock_move_id = sm.id
    INNER JOIN res_company              rc ON rc.id = COALESCE(svl.company_id, sm.company_id)
    INNER JOIN product_product          pp ON pp.id = sm.product_id
    INNER JOIN product_template         pt ON pt.id = pp.product_tmpl_id
    INNER JOIN uom_uom                 uom ON uom.id = pt.uom_id
    LEFT  JOIN account_move             am ON am.id = svl.account_move_id
    LEFT  JOIN stock_picking            sp ON sp.id = sm.picking_id
    LEFT  JOIN stock_landed_cost       slc ON slc.id = svl.stock_landed_cost_id
    LEFT  JOIN pos_order           pos_pf ON pos_pf.id = sp.pos_order_id
    WHERE sm.product_id = %s
      AND sm.state = 'done'
      AND (
          (svl.id IS NOT NULL AND svl.create_date >= %s AND svl.create_date <= %s)
          OR
          (sls.usage = 'internal' AND slt.usage = 'internal'
           AND svl.id IS NULL AND sm.date >= %s AND sm.date <= %s)
      )
    {location_filter}
    {partner_filter}
),
PurchaseDocs AS (
    SELECT
        aml.purchase_line_id,
        string_agg(DISTINCT td.name,       ',') AS po_tipo_doc,
        string_agg(DISTINCT am.doc_numero, ',') AS po_no_doc,
        string_agg(DISTINCT rp.name,       ',') AS proveedor_name,
        string_agg(DISTINCT rp.nit,        ',') AS proveedor_nit
    FROM account_move_line                 aml
    INNER JOIN account_move                 am ON am.id = aml.move_id
    INNER JOIN odoosv_fiscal_document       td ON td.id = am.tipo_documento_id
    LEFT  JOIN res_partner                  rp ON rp.id = am.partner_id
    WHERE aml.purchase_line_id IS NOT NULL
    GROUP BY aml.purchase_line_id
),
POSDocs AS (
    SELECT
        po.id                                                   AS pos_order_id,
        string_agg(DISTINCT td.name,                     ',')  AS pos_tipo_doc,
        string_agg(DISTINCT COALESCE(am.control, am.name), ',') AS pos_no_doc,
        string_agg(DISTINCT rp.name,                     ',')  AS cliente_name,
        string_agg(DISTINCT rp.nit,                      ',')  AS cliente_nit
    FROM pos_order                           po
    LEFT  JOIN account_move                  am ON am.id = po.account_move
    LEFT  JOIN odoosv_fiscal_document        td ON td.id = am.tipo_documento_id
    LEFT  JOIN res_partner                   rp ON rp.id = po.partner_id
    WHERE po.account_move IS NOT NULL
    GROUP BY po.id
)
SELECT
    S.*,
    COALESCE(PD.proveedor_name, POSD.cliente_name, '') AS partner_name,
    COALESCE(PD.proveedor_nit,  POSD.cliente_nit,  '') AS partner_nrc,
    CASE S.tipo_mov
        WHEN 'TRASLADO INTERNO' THEN 'TRASLADO'
        WHEN 'COMPRA'           THEN PD.po_tipo_doc
        WHEN 'VENTA'            THEN COALESCE(POSD.pos_tipo_doc, 'PARTIDA')
        WHEN 'INGRESO'          THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_tipo_doc ELSE 'REQUISICION' END
        WHEN 'SALIDA'           THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_tipo_doc ELSE 'REQUISICION' END
        WHEN 'AJUSTE +'         THEN 'PARTIDA'
        WHEN 'AJUSTE -'         THEN 'PARTIDA'
        WHEN 'IMPORTACION'      THEN 'DECLARACION'
        WHEN 'REVALORIZACION'   THEN 'PARTIDA'
        ELSE 'PARTIDA'
    END AS TipoDoc,
    CASE S.tipo_mov
        WHEN 'TRASLADO INTERNO' THEN S.picking
        WHEN 'COMPRA'           THEN PD.po_no_doc
        WHEN 'VENTA'            THEN COALESCE(POSD.pos_no_doc, S.partida)
        WHEN 'INGRESO'          THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_no_doc ELSE S.picking END
        WHEN 'SALIDA'           THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_no_doc ELSE S.picking END
        WHEN 'AJUSTE +'         THEN S.partida
        WHEN 'AJUSTE -'         THEN S.partida
        WHEN 'IMPORTACION'      THEN S.declaracion
        WHEN 'REVALORIZACION'   THEN S.partida
        ELSE S.partida
    END AS NoDoc
FROM StockMoves S
LEFT JOIN PurchaseDocs PD   ON PD.purchase_line_id = S.po
LEFT JOIN POSDocs      POSD ON POSD.pos_order_id   = S.pos_order
ORDER BY S.create_date ASC
        """
        self._cr.execute(query, tuple(params))
        return self._cr.fetchall()

    # ─────────────────────────────────────────────
    # Movimientos detallados — N productos (batch)
    # ─────────────────────────────────────────────

    def get_valoresdetalle_batch(self, product_ids):
        """
        Versión optimizada: 1 sola query para todos los productos.
        Elimina el problema N+1 (antes: 1 query por producto = 800 queries).
        Incluye traslados internos sin stock_valuation_layer (precio estándar).

        Retorna dict { product_id: [tuplas] } con el mismo formato de columnas
        que get_valoresdetalle.
        """
        self.ensure_one()
        if not product_ids:
            return {}

        location_filter = ""
        partner_filter = ""
        # Fechas duplicadas: 1ª para SVL, 2ª para traslados internos sin SVL
        params = [product_ids, self.fecha1, self.fecha2, self.fecha1, self.fecha2]

        if not self.todas_ubicaciones and self.ubicacion_ids:
            location_ids = tuple(self.ubicacion_ids.ids)
            if len(location_ids) == 1:
                location_filter = "AND (sm.location_id = %s OR sm.location_dest_id = %s)"
                params.extend([location_ids[0], location_ids[0]])
            else:
                location_filter = "AND (sm.location_id IN %s OR sm.location_dest_id IN %s)"
                params.extend([location_ids, location_ids])

        if self.partner_id:
            partner_filter = "WHERE (sp.partner_id = %s OR pos_pf.partner_id = %s)"
            params.extend([self.partner_id.id, self.partner_id.id])

        query = f"""
WITH RelevantMoves AS (
    -- Pre-filtrar movimientos del período para los productos del kardex.
    -- LEFT JOIN para incluir traslados internos sin stock_valuation_layer (precio estándar).
    SELECT
        sm.id                                               AS move_id,
        sm.product_id,
        sm.purchase_line_id,
        sm.sale_line_id,
        sm.picking_id,
        sm.name                                             AS sm_name,
        COALESCE(svl.create_date, sm.date)                  AS create_date,
        COALESCE(svl.quantity, sm.product_qty)              AS quantity,
        COALESCE(svl.value, 0)                              AS value,
        svl.unit_cost,
        svl.stock_landed_cost_id,
        svl.account_move_id,
        COALESCE(svl.company_id, sm.company_id)             AS company_id
    FROM stock_move             sm
    INNER JOIN stock_location   sls_rm ON sls_rm.id = sm.location_id
    INNER JOIN stock_location   slt_rm ON slt_rm.id = sm.location_dest_id
    LEFT  JOIN stock_valuation_layer svl ON svl.stock_move_id = sm.id
    WHERE sm.product_id = ANY(%s::int[])
      AND sm.state = 'done'
      AND (
          (svl.id IS NOT NULL AND svl.create_date >= %s AND svl.create_date <= %s)
          OR
          (sls_rm.usage = 'internal' AND slt_rm.usage = 'internal'
           AND svl.id IS NULL AND sm.date >= %s AND sm.date <= %s)
      )
      {location_filter}
),
StockMoves AS (
    SELECT
        RM.create_date,
        CASE WHEN sls.usage = 'internal' AND slt.usage = 'internal'
                  THEN sls."name" || ' → ' || slt."name"
             WHEN RM.quantity > 0 THEN slt."name"
             WHEN RM.quantity < 0 THEN sls."name"
             ELSE rc."name" END                                      AS bodega_sucursal,
        RM.product_id,
        COALESCE(uom.name->>'es_ES', uom.name->>'en_US')             AS uom_name,
        COALESCE(sp."name", COALESCE(slc."name", RM.sm_name))        AS transaccion,
        CASE WHEN sls.usage = 'internal' AND slt.usage = 'internal'      THEN 'TRASLADO INTERNO'
             WHEN RM.quantity > 0 AND RM.purchase_line_id IS NOT NULL THEN 'COMPRA'
             WHEN RM.quantity > 0 AND sp.id IS NOT NULL               THEN 'INGRESO'
             WHEN RM.quantity > 0 AND sp.id IS NULL                   THEN 'AJUSTE +'
             WHEN RM.quantity = 0 AND RM.stock_landed_cost_id IS NOT NULL THEN 'IMPORTACION'
             WHEN RM.quantity = 0 AND RM.stock_landed_cost_id IS NULL     THEN 'REVALORIZACION'
             WHEN RM.quantity < 0 AND sm.sale_line_id IS NOT NULL     THEN 'VENTA'
             WHEN RM.quantity < 0 AND sp.id IS NOT NULL               THEN 'SALIDA'
             WHEN RM.quantity < 0 AND sp.id IS NULL                   THEN 'AJUSTE -'
             ELSE '-' END                                            AS tipo_mov,
        COALESCE(RM.quantity, 0)                                     AS quantity,
        sp."name"                                                    AS picking,
        RM.purchase_line_id                                          AS po,
        sm.sale_line_id                                              AS so,
        slc.declaracion,
        am."name"                                                    AS partida,
        COALESCE(RM.value, 0)                                        AS value,
        sp.pos_order_id                                              AS pos_order,
        sm.location_dest_id                                          AS loc_dest_id,
        RM.unit_cost                                                 AS unit_cost
    FROM RelevantMoves            RM
    INNER JOIN stock_move         sm  ON sm.id  = RM.move_id
    INNER JOIN stock_location     sls ON sls.id = sm.location_id
    INNER JOIN stock_location     slt ON slt.id = sm.location_dest_id
    INNER JOIN res_company         rc ON rc.id  = RM.company_id
    INNER JOIN product_product     pp ON pp.id  = RM.product_id
    INNER JOIN product_template    pt ON pt.id  = pp.product_tmpl_id
    INNER JOIN uom_uom            uom ON uom.id = pt.uom_id
    LEFT  JOIN account_move        am ON am.id  = RM.account_move_id
    LEFT  JOIN stock_picking       sp ON sp.id  = RM.picking_id
    LEFT  JOIN stock_landed_cost  slc ON slc.id = RM.stock_landed_cost_id
    LEFT  JOIN pos_order          pos_pf ON pos_pf.id = sp.pos_order_id
    {partner_filter}
),
PurchaseDocs AS (
    -- Solo los purchase_line_id que aparecen en los movimientos filtrados
    SELECT
        aml.purchase_line_id,
        string_agg(DISTINCT td.name,       ',') AS po_tipo_doc,
        string_agg(DISTINCT am.doc_numero, ',') AS po_no_doc,
        string_agg(DISTINCT rp.name,       ',') AS proveedor_name,
        string_agg(DISTINCT rp.nit,        ',') AS proveedor_nit
    FROM account_move_line                  aml
    INNER JOIN account_move                  am ON am.id = aml.move_id
    INNER JOIN odoosv_fiscal_document        td ON td.id = am.tipo_documento_id
    LEFT  JOIN res_partner                   rp ON rp.id = am.partner_id
    WHERE aml.purchase_line_id IN (
        SELECT DISTINCT purchase_line_id FROM RelevantMoves WHERE purchase_line_id IS NOT NULL
    )
    GROUP BY aml.purchase_line_id
),
POSDocs AS (
    -- Solo las pos_order que aparecen en los movimientos filtrados
    SELECT
        po.id                                                    AS pos_order_id,
        string_agg(DISTINCT td.name,                      ',')  AS pos_tipo_doc,
        string_agg(DISTINCT COALESCE(am.control, am.name), ',') AS pos_no_doc,
        string_agg(DISTINCT rp.name,                      ',')  AS cliente_name,
        string_agg(DISTINCT rp.nit,                       ',')  AS cliente_nit
    FROM pos_order                            po
    LEFT  JOIN account_move                   am ON am.id = po.account_move
    LEFT  JOIN odoosv_fiscal_document         td ON td.id = am.tipo_documento_id
    LEFT  JOIN res_partner                    rp ON rp.id = po.partner_id
    WHERE po.id IN (
        SELECT DISTINCT pos_order FROM StockMoves WHERE pos_order IS NOT NULL
    )
    GROUP BY po.id
)
SELECT
    S.*,
    COALESCE(PD.proveedor_name, POSD.cliente_name, '') AS partner_name,
    COALESCE(PD.proveedor_nit,  POSD.cliente_nit,  '') AS partner_nrc,
    CASE S.tipo_mov
        WHEN 'TRASLADO INTERNO' THEN 'TRASLADO'
        WHEN 'COMPRA'           THEN PD.po_tipo_doc
        WHEN 'VENTA'            THEN COALESCE(POSD.pos_tipo_doc, 'PARTIDA')
        WHEN 'INGRESO'          THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_tipo_doc ELSE 'REQUISICION' END
        WHEN 'SALIDA'           THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_tipo_doc ELSE 'REQUISICION' END
        WHEN 'AJUSTE +'         THEN 'PARTIDA'
        WHEN 'AJUSTE -'         THEN 'PARTIDA'
        WHEN 'IMPORTACION'      THEN 'DECLARACION'
        WHEN 'REVALORIZACION'   THEN 'PARTIDA'
        ELSE 'PARTIDA'
    END AS TipoDoc,
    CASE S.tipo_mov
        WHEN 'TRASLADO INTERNO' THEN S.picking
        WHEN 'COMPRA'           THEN PD.po_no_doc
        WHEN 'VENTA'            THEN COALESCE(POSD.pos_no_doc, S.partida)
        WHEN 'INGRESO'          THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_no_doc ELSE S.picking END
        WHEN 'SALIDA'           THEN CASE WHEN S.pos_order IS NOT NULL THEN POSD.pos_no_doc ELSE S.picking END
        WHEN 'AJUSTE +'         THEN S.partida
        WHEN 'AJUSTE -'         THEN S.partida
        WHEN 'IMPORTACION'      THEN S.declaracion
        WHEN 'REVALORIZACION'   THEN S.partida
        ELSE S.partida
    END AS NoDoc
FROM StockMoves S
LEFT JOIN PurchaseDocs PD   ON PD.purchase_line_id = S.po
LEFT JOIN POSDocs      POSD ON POSD.pos_order_id   = S.pos_order
ORDER BY S.product_id, S.create_date ASC
        """

        self._cr.execute(query, tuple(params))
        rows = self._cr.fetchall()

        # Agrupar por product_id (columna índice 2)
        result = {}
        for row in rows:
            pid = row[2]
            if pid not in result:
                result[pid] = []
            result[pid].append(row)
        return result
