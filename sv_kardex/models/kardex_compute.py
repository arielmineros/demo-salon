# -*- coding: utf-8 -*-
"""
Cálculo de líneas del kardex.

Contiene:
  - compute_lines               → calcula y guarda todas las líneas del período
  - action_cargar_por_categoria → carga product_ids desde categ_ids
  - get_name                    → genera el nombre del kardex por fechas
"""
import logging
from odoo import api, models

_logger = logging.getLogger(__name__)


class KardexCompute(models.Model):
    _inherit = 'sv.kardex'

    def get_name(self):
        for r in self:
            r.name = (str(r.fecha1) if r.fecha1 else '') + '-' + (str(r.fecha2) if r.fecha2 else '')

    @api.onchange('categ_ids')
    def _onchange_categ_ids(self):
        """Auto-carga product_ids al cambiar las categorías seleccionadas."""
        if not self.categ_ids:
            self.product_ids = [(5,)]  # limpiar si no hay categorías
            return
        products = self.env['product.product'].search([
            ('categ_id', 'in', self.categ_ids.ids),
            ('is_storable', '=', True),
            ('active', '=', True),
        ])
        self.product_ids = [(6, 0, products.ids)]

    def compute_lines(self):
        """
        Calcula y almacena todas las líneas del kardex de forma optimizada.
        Usa 1 sola query batch para todos los productos (evita N+1 queries).
        """
        self.ensure_one()
        self.line_ids.unlink()

        if not self.product_ids:
            return

        _logger.info(
            '[KARDEX CALC] %s: calculando %d productos con 1 query batch...',
            self.name, len(self.product_ids),
        )

        # 1 sola query para todos los productos (antes: N queries, una por producto)
        movimientos_batch = self.get_valoresdetalle_batch(self.product_ids.ids)
        _logger.info(
            '[KARDEX CALC] %s: batch completado, %d movimientos totales.',
            self.name, sum(len(v) for v in movimientos_batch.values()),
        )

        sequence = 0
        for product in self.product_ids:
            cantidad_inicial, valor_inicial = self.get_valores(product.id)
            movimientos = movimientos_batch.get(product.id, [])

            saldo_cantidad = cantidad_inicial
            saldo_valor = valor_inicial
            # AVCO global corriente — se actualiza con cada SVL real.
            # Traslados internos (sin SVL) usan este valor para no perder costo.
            running_avco = valor_inicial / cantidad_inicial if abs(cantidad_inicial) > 1e-9 else 0.0

            # Primera línea: saldo anterior — siempre, incluso si es cero
            if movimientos or not self.excluir_sin_movimiento:
                saldo_costo_ini = valor_inicial / cantidad_inicial if abs(cantidad_inicial) > 1e-9 else 0.0
                sequence += 1
                self.env['kardex.lines'].create({
                    'kardex_id':        self.id,
                    'product_id':       product.id,
                    'sequence':         sequence,
                    'fecha':            self.fecha1,
                    'bodega_sucursal':  '',
                    'uom_name':         product.uom_id.name,
                    'transaccion':      'SALDO ANTERIOR',
                    'tipo_mov':         'SALDO ANTERIOR',
                    'tipo_doc':         '',
                    'no_doc':           '',
                    'partner_name':     '',
                    'partner_nrc':      '',
                    'entrada_cantidad':  0.0,
                    'entrada_costo':     0.0,
                    'entrada_valor':     0.0,
                    'salida_cantidad':   0.0,
                    'salida_costo':      0.0,
                    'salida_valor':      0.0,
                    'saldo_cantidad':    cantidad_inicial,
                    'saldo_costo':       saldo_costo_ini,
                    'saldo_valor':       valor_inicial,
                })

            for mov in movimientos:
                # Índices de columnas retornadas por get_valoresdetalle_batch
                fecha          = mov[0]    # create_date
                bodega_sucursal = mov[1]   # bodega_sucursal
                uom_name       = mov[3]    # uom_name
                transaccion    = mov[4]    # transaccion
                tipo_mov       = mov[5]    # tipo_mov
                quantity       = mov[6]    # quantity
                value          = mov[12]   # value
                loc_dest_id    = mov[14]   # location_dest_id del stock_move
                unit_cost      = mov[15]   # svl.unit_cost (None para traslados sin SVL)
                partner_name   = mov[16]   # partner_name
                partner_nrc    = mov[17]   # partner_nrc
                tipo_doc       = mov[18]   # TipoDoc
                no_doc         = mov[19]   # NoDoc

                # Mantener AVCO corriente desde el último SVL real
                if unit_cost is not None:
                    running_avco = float(unit_cost)

                # TRASLADO INTERNO:
                # - Todas las bodegas: no afecta saldo global (entra y sale, neto=0)
                # - Por bodega específica: SÍ afecta saldo según dirección del traslado.
                #   El costo real del traslado es el AVCO global vigente (no SVL, no existe).
                if tipo_mov == 'TRASLADO INTERNO':
                    por_bodega = not self.todas_ubicaciones and bool(self.ubicacion_ids)
                    if por_bodega:
                        selected_ids = set(self.ubicacion_ids.ids)
                        if loc_dest_id in selected_ids:
                            # Traslado entrante → ENTRADA que suma al saldo
                            entrada_cantidad = abs(quantity)
                            entrada_costo    = running_avco
                            entrada_valor    = entrada_cantidad * running_avco
                            salida_cantidad  = salida_valor = salida_costo = 0.0
                            saldo_cantidad  += entrada_cantidad
                            saldo_valor     += entrada_valor
                        else:
                            # Traslado saliente → SALIDA que resta del saldo
                            salida_cantidad  = abs(quantity)
                            salida_costo     = running_avco
                            salida_valor     = salida_cantidad * running_avco
                            entrada_cantidad = entrada_valor = entrada_costo = 0.0
                            saldo_cantidad  -= salida_cantidad
                            saldo_valor     -= salida_valor
                    else:
                        # Todas las bodegas: traslado informativo, no afecta saldo global
                        entrada_cantidad = abs(quantity)
                        entrada_costo    = running_avco
                        entrada_valor    = entrada_cantidad * running_avco
                        salida_cantidad  = salida_valor = salida_costo = 0.0
                else:
                    # Entradas
                    entrada_cantidad = quantity if quantity > 0 else 0.0
                    entrada_valor    = value    if quantity > 0 else 0.0
                    entrada_costo    = entrada_valor / entrada_cantidad if entrada_cantidad != 0 else 0.0

                    # Salidas
                    salida_cantidad = abs(quantity) if quantity < 0 else 0.0
                    salida_valor    = abs(value)    if quantity < 0 else 0.0
                    salida_costo    = salida_valor / salida_cantidad if salida_cantidad != 0 else 0.0

                    # Saldos acumulados
                    saldo_cantidad += quantity
                    saldo_valor    += value

                saldo_cantidad = round(saldo_cantidad, 6)
                saldo_valor   = round(saldo_valor, 6)
                saldo_costo = saldo_valor / saldo_cantidad if abs(saldo_cantidad) > 1e-9 else running_avco
                saldo_costo = max(0.0, saldo_costo)

                sequence += 1
                self.env['kardex.lines'].create({
                    'kardex_id':        self.id,
                    'product_id':       product.id,
                    'sequence':         sequence,
                    'fecha':            fecha,
                    'bodega_sucursal':  bodega_sucursal or '',
                    'uom_name':         uom_name or '',
                    'transaccion':      transaccion or '',
                    'tipo_mov':         tipo_mov or '',
                    'tipo_doc':         tipo_doc or '',
                    'no_doc':           no_doc or '',
                    'partner_name':     partner_name or '',
                    'partner_nrc':      partner_nrc or '',
                    'entrada_cantidad': entrada_cantidad,
                    'entrada_costo':    entrada_costo,
                    'entrada_valor':    entrada_valor,
                    'salida_cantidad':  salida_cantidad,
                    'salida_costo':     salida_costo,
                    'salida_valor':     salida_valor,
                    'saldo_cantidad':   saldo_cantidad,
                    'saldo_costo':      saldo_costo,
                    'saldo_valor':      saldo_valor,
                })

