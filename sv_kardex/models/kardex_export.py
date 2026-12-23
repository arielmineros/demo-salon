# -*- coding: utf-8 -*-
"""
Exportación a Excel del kardex.

Contiene:
  - action_export_excel → genera archivo .xlsx con todas las líneas del kardex
"""
import base64
import io
import logging

import pandas as pd

from odoo import models

_logger = logging.getLogger(__name__)


class KardexExport(models.Model):
    _inherit = 'sv.kardex'

    def action_export_excel(self):
        """Exporta las líneas del kardex a Excel con formato profesional."""
        self.ensure_one()

        output = io.BytesIO()
        workbook = pd.ExcelWriter(output, engine='xlsxwriter').book
        worksheet = workbook.add_worksheet('Kardex')
        wb = workbook

        # ── Formatos ──
        header_format = wb.add_format({
            'bold': True, 'font_size': 14, 'font_color': '#3e8762',
            'align': 'center', 'valign': 'vcenter',
        })
        subheader_format = wb.add_format({
            'bold': True, 'font_size': 10, 'font_color': '#3e8762', 'align': 'left',
        })
        info_format = wb.add_format({
            'font_size': 10, 'font_color': '#3e8762', 'align': 'center', 'bold': True,
        })
        table_header_format = wb.add_format({
            'bold': True, 'font_size': 9, 'bg_color': '#f2f2f2',
            'border': 1, 'align': 'center', 'valign': 'vcenter', 'text_wrap': True,
        })
        product_header_format = wb.add_format({
            'bold': True, 'font_size': 10, 'bg_color': '#e8f5e9', 'border': 1, 'align': 'left',
        })
        cell_format      = wb.add_format({'font_size': 9, 'border': 1, 'align': 'left'})
        cell_format_alt  = wb.add_format({'font_size': 9, 'border': 1, 'align': 'left', 'bg_color': '#f9f9f9'})
        number_format    = wb.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '#,##0.0000'})
        number_format_alt= wb.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '#,##0.0000', 'bg_color': '#f9f9f9'})
        money_format     = wb.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '$#,##0.00'})
        money_format_alt = wb.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '$#,##0.00', 'bg_color': '#f9f9f9'})
        date_format      = wb.add_format({'font_size': 9, 'border': 1, 'align': 'center', 'num_format': 'dd/mm/yyyy hh:mm'})
        date_format_alt  = wb.add_format({'font_size': 9, 'border': 1, 'align': 'center', 'num_format': 'dd/mm/yyyy hh:mm', 'bg_color': '#f9f9f9'})
        sin_mov_format   = wb.add_format({'font_size': 8, 'border': 1, 'align': 'center', 'italic': True, 'font_color': '#777777', 'bg_color': '#f5f5f5'})

        # ── Formatos stock mín/máx ──
        op_hdr_fmt  = wb.add_format({'bold': True, 'font_size': 8, 'bg_color': '#dce8f5', 'border': 1, 'align': 'center', 'valign': 'vcenter'})
        op_loc_fmt  = wb.add_format({'font_size': 8, 'border': 1, 'align': 'left'})
        op_num_fmt  = wb.add_format({'font_size': 8, 'border': 1, 'align': 'right', 'num_format': '#,##0.0000'})
        op_ok_fmt   = wb.add_format({'bold': True, 'font_size': 8, 'border': 1, 'align': 'center', 'bg_color': '#e8f5ee', 'font_color': '#27ae60'})
        op_adv_fmt  = wb.add_format({'bold': True, 'font_size': 8, 'border': 1, 'align': 'center', 'bg_color': '#fff3cd', 'font_color': '#f39c12'})
        op_crit_fmt = wb.add_format({'bold': True, 'font_size': 8, 'border': 1, 'align': 'center', 'bg_color': '#fdecea', 'font_color': '#e74c3c'})

        # ── Encabezado del reporte ──
        row = 0
        worksheet.merge_range(row, 0, row, 17, self.company_id.name, header_format)
        row += 1
        worksheet.merge_range(row, 0, row, 8,  f"NIT: {self.company_id.partner_id.nit or 'N/A'}", info_format)
        worksheet.merge_range(row, 9, row, 17, f"NRC: {self.company_id.partner_id.nrc or 'N/A'}", info_format)
        row += 1
        worksheet.merge_range(row, 0, row, 17, 'KARDEX DE INVENTARIO', header_format)
        row += 2

        worksheet.write(row, 0, f'Período: {self.fecha1.strftime("%d/%m/%Y")} - {self.fecha2.strftime("%d/%m/%Y")}', subheader_format)
        row += 1
        worksheet.write(row, 0, f'Reporte: {self.name}', subheader_format)
        row += 1
        if self.todas_ubicaciones:
            worksheet.write(row, 0, 'Ubicaciones: Todas', subheader_format)
        else:
            worksheet.write(row, 0, f'Ubicaciones: {", ".join(self.ubicacion_ids.mapped("name"))}', subheader_format)
        row += 2

        # ── Agrupar y ordenar por producto ──
        productos = {}
        for line in self.line_ids.sorted(lambda l: (l.product_id.id, l.sequence)):
            if line.product_id not in productos:
                productos[line.product_id] = []
            productos[line.product_id].append(line)

        # Si excluir_sin_movimiento=False, incluir también productos sin líneas
        if not self.excluir_sin_movimiento:
            for product in self.product_ids:
                if product not in productos:
                    productos[product] = []

        productos_ordenados = sorted(
            productos.items(),
            key=lambda x: (x[0].default_code or 'ZZZZZ', x[0].name),
        )

        # ── Batch: orderpoints (stock mín/máx) por producto ──
        orderpoints_by_product = {}
        all_product_ids = [p.id for p, _ in productos_ordenados]
        if all_product_ids:
            ops = self.env['stock.warehouse.orderpoint'].search([
                ('product_id', 'in', all_product_ids),
            ])
            for op in ops:
                orderpoints_by_product.setdefault(op.product_id.id, []).append(op)

        # Filtro: solo productos bajo stock mínimo
        if self.solo_bajo_minimo:
            productos_ordenados = [
                (p, lines) for p, lines in productos_ordenados
                if any((op.qty_on_hand or 0.0) < (op.product_min_qty or 0.0)
                       for op in orderpoints_by_product.get(p.id, []))
            ]

        headers = [
            '#', 'Fecha', 'Tipo Mov.', 'Transacción', 'Ubicación',
            'Tipo Doc', 'No. Doc', 'Cliente/Proveedor', 'NIT',
            'Entrada\nCant.', 'Entrada\nCosto', 'Entrada\nValor',
            'Salida\nCant.',  'Salida\nCosto',  'Salida\nValor',
            'Saldo\nCant.',   'Saldo\nCosto',   'Saldo\nValor',
        ]

        for product, lines in productos_ordenados:
            worksheet.merge_range(row, 0, row, 17,
                f'[{product.default_code or ""}] {product.name}',
                product_header_format)
            row += 1

            # ── Stock mín/máx por ubicación ──
            product_ops = orderpoints_by_product.get(product.id, [])
            if product_ops:
                # Cabecera mini-tabla stock
                worksheet.merge_range(row, 0, row, 8, 'Ubicación',    op_hdr_fmt)
                worksheet.write(row, 9,  'Stock Actual', op_hdr_fmt)
                worksheet.write(row, 10, '',             op_hdr_fmt)
                worksheet.write(row, 11, '',             op_hdr_fmt)
                worksheet.write(row, 12, 'Mínimo',       op_hdr_fmt)
                worksheet.write(row, 13, '',             op_hdr_fmt)
                worksheet.write(row, 14, '',             op_hdr_fmt)
                worksheet.write(row, 15, 'Máximo',       op_hdr_fmt)
                worksheet.write(row, 16, '',             op_hdr_fmt)
                worksheet.write(row, 17, 'Estado',       op_hdr_fmt)
                row += 1
                for op in product_ops:
                    qty_val = op.qty_on_hand or 0.0
                    min_val = op.product_min_qty or 0.0
                    max_val = op.product_max_qty or 0.0
                    if qty_val < min_val:
                        estado_txt = '● CRÍTICO'
                        est_fmt    = op_crit_fmt
                    elif qty_val < max_val:
                        estado_txt = '● ADVERTENCIA'
                        est_fmt    = op_adv_fmt
                    else:
                        estado_txt = '● OK'
                        est_fmt    = op_ok_fmt
                    loc_name = op.location_id.complete_name or op.location_id.name or ''
                    worksheet.merge_range(row, 0, row, 8, loc_name,    op_loc_fmt)
                    worksheet.write(row, 9,  qty_val,    op_num_fmt)
                    worksheet.write(row, 10, '',         op_hdr_fmt)
                    worksheet.write(row, 11, '',         op_hdr_fmt)
                    worksheet.write(row, 12, min_val,    op_num_fmt)
                    worksheet.write(row, 13, '',         op_hdr_fmt)
                    worksheet.write(row, 14, '',         op_hdr_fmt)
                    worksheet.write(row, 15, max_val,    op_num_fmt)
                    worksheet.write(row, 16, '',         op_hdr_fmt)
                    worksheet.write(row, 17, estado_txt, est_fmt)
                    row += 1

            for col, header in enumerate(headers):
                worksheet.write(row, col, header, table_header_format)
            row += 1

            if not lines:
                worksheet.merge_range(row, 0, row, 17, 'Sin movimientos en el período', sin_mov_format)
                row += 1

            for idx, line in enumerate(lines):
                is_alt = idx % 2 == 1
                c_fmt = cell_format_alt   if is_alt else cell_format
                n_fmt = number_format_alt if is_alt else number_format
                m_fmt = money_format_alt  if is_alt else money_format
                d_fmt = date_format_alt   if is_alt else date_format

                worksheet.write(row, 0, line.sequence, c_fmt)
                worksheet.write_datetime(row, 1, line.fecha, d_fmt)
                worksheet.write(row, 2, line.tipo_mov or '', c_fmt)
                worksheet.write(row, 3, line.transaccion or '', c_fmt)
                worksheet.write(row, 4, line.bodega_sucursal or '', c_fmt)
                worksheet.write(row, 5, line.tipo_doc or '', c_fmt)
                worksheet.write(row, 6, line.no_doc or '', c_fmt)
                worksheet.write(row, 7, line.partner_name or '', c_fmt)
                worksheet.write(row, 8, line.partner_nrc or '', c_fmt)
                worksheet.write(row, 9,  line.entrada_cantidad, n_fmt)
                worksheet.write(row, 10, line.entrada_costo,    m_fmt)
                worksheet.write(row, 11, line.entrada_valor,    m_fmt)
                worksheet.write(row, 12, line.salida_cantidad,  n_fmt)
                worksheet.write(row, 13, line.salida_costo,     m_fmt)
                worksheet.write(row, 14, line.salida_valor,     m_fmt)
                worksheet.write(row, 15, line.saldo_cantidad,   n_fmt)
                worksheet.write(row, 16, line.saldo_costo,      m_fmt)
                worksheet.write(row, 17, line.saldo_valor,      m_fmt)
                row += 1

            row += 1  # espacio entre productos

        # ── Anchos de columnas ──
        worksheet.set_column(0,  0,  5)   # #
        worksheet.set_column(1,  1,  18)  # Fecha
        worksheet.set_column(2,  2,  12)  # Tipo Mov
        worksheet.set_column(3,  3,  20)  # Transacción
        worksheet.set_column(4,  4,  20)  # Ubicación
        worksheet.set_column(5,  5,  10)  # Tipo Doc
        worksheet.set_column(6,  6,  15)  # No Doc
        worksheet.set_column(7,  7,  25)  # Cliente/Proveedor
        worksheet.set_column(8,  8,  15)  # NIT
        worksheet.set_column(9,  9,  12)  # Entrada Cant
        worksheet.set_column(10, 10, 12)  # Entrada Costo
        worksheet.set_column(11, 11, 14)  # Entrada Valor
        worksheet.set_column(12, 12, 12)  # Salida Cant
        worksheet.set_column(13, 13, 12)  # Salida Costo
        worksheet.set_column(14, 14, 14)  # Salida Valor
        worksheet.set_column(15, 15, 12)  # Saldo Cant
        worksheet.set_column(16, 16, 12)  # Saldo Costo
        worksheet.set_column(17, 17, 14)  # Saldo Valor

        workbook.close()
        output.seek(0)
        excel_file = output.read()

        attachment = self.env['ir.attachment'].create({
            'name': f'{self.name}_kardex.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(excel_file),
            'res_model': 'sv.kardex',
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }
