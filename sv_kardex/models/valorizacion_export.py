# -*- coding: utf-8 -*-
import base64
import io
import logging

import pandas as pd

from odoo import models

_logger = logging.getLogger(__name__)


class SvValorizacionExport(models.TransientModel):
    _inherit = 'sv.valorizacion'

    def action_export_excel(self):
        self.ensure_one()

        groups, gt = self.get_valorizacion_grouped()

        output = io.BytesIO()
        workbook = pd.ExcelWriter(output, engine='xlsxwriter').book

        header_fmt = workbook.add_format({
            'bold': True, 'font_size': 14, 'font_color': '#3e8762',
            'align': 'center', 'valign': 'vcenter',
        })
        subheader_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'font_color': '#3e8762', 'align': 'left',
        })
        info_fmt = workbook.add_format({
            'font_size': 10, 'font_color': '#3e8762', 'align': 'center', 'bold': True,
        })
        bodega_title_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'bg_color': '#2d6347', 'font_color': '#ffffff',
            'border': 1, 'align': 'left', 'valign': 'vcenter',
        })
        tbl_hdr_fmt = workbook.add_format({
            'bold': True, 'font_size': 9, 'bg_color': '#d0e8da', 'font_color': '#1a3d2b',
            'border': 1, 'align': 'center', 'valign': 'vcenter', 'text_wrap': True,
        })
        cell_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'left'})
        cell_alt_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'left', 'bg_color': '#f0f7f3'})
        num_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '#,##0.0000'})
        num_alt_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '#,##0.0000', 'bg_color': '#f0f7f3'})
        money_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '$#,##0.00', 'bold': True})
        money_alt_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '$#,##0.00', 'bg_color': '#f0f7f3', 'bold': True})
        pct_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '0.0%'})
        pct_alt_fmt = workbook.add_format({'font_size': 9, 'border': 1, 'align': 'right', 'num_format': '0.0%', 'bg_color': '#f0f7f3'})
        subtotal_row_fmt = workbook.add_format({
            'bold': True, 'font_size': 9, 'bg_color': '#5a9e7a', 'font_color': '#ffffff',
            'border': 1, 'align': 'left', 'valign': 'vcenter',
        })
        subtotal_num_fmt = workbook.add_format({
            'bold': True, 'font_size': 9, 'bg_color': '#5a9e7a', 'font_color': '#ffffff',
            'border': 1, 'align': 'right', 'num_format': '#,##0.0000',
        })
        subtotal_money_fmt = workbook.add_format({
            'bold': True, 'font_size': 9, 'bg_color': '#5a9e7a', 'font_color': '#ffffff',
            'border': 1, 'align': 'right', 'num_format': '$#,##0.00',
        })
        subtotal_pct_fmt = workbook.add_format({
            'bold': True, 'font_size': 9, 'bg_color': '#5a9e7a', 'font_color': '#ffffff',
            'border': 1, 'align': 'right', 'num_format': '0.0%',
        })
        total_label_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'bg_color': '#1a3d2b', 'font_color': '#ffffff',
            'border': 1, 'align': 'left', 'valign': 'vcenter',
        })
        total_num_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'bg_color': '#1a3d2b', 'font_color': '#ffffff',
            'border': 1, 'align': 'right', 'num_format': '#,##0.0000',
        })
        total_money_fmt = workbook.add_format({
            'bold': True, 'font_size': 12, 'bg_color': '#1a3d2b', 'font_color': '#ffffff',
            'border': 1, 'align': 'right', 'num_format': '$#,##0.00',
        })
        total_pct_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'bg_color': '#1a3d2b', 'font_color': '#ffffff',
            'border': 1, 'align': 'right', 'num_format': '0.0%',
        })

        ws = workbook.add_worksheet('Valorizacion')

        cols = ['Ref.', 'Producto', 'U.M.', 'Cantidad', 'Costo Unit.', 'Valor Total ($)', '% Bodega']
        col_widths = [10, 45, 10, 15, 18, 20, 14]

        row = 0
        ws.merge_range(row, 0, row, 6, self.company_id.name, header_fmt)
        row += 1
        ws.merge_range(row, 0, row, 3, f"NIT: {self.company_id.partner_id.nit or 'N/A'}", info_fmt)
        ws.merge_range(row, 4, row, 6, f"NRC: {self.company_id.partner_id.nrc or 'N/A'}", info_fmt)
        row += 1
        ws.merge_range(row, 0, row, 6, 'VALORIZACION DE INVENTARIO POR BODEGA', header_fmt)
        row += 1
        ws.merge_range(row, 0, row, 6, f'Al cierre de: {self.fecha.strftime("%d/%m/%Y")}', info_fmt)
        row += 1
        if self.todas_ubicaciones:
            ws.merge_range(row, 0, row, 6, 'Bodegas: Todas', subheader_fmt)
        else:
            ws.merge_range(row, 0, row, 6, f'Bodegas: {", ".join(self.location_ids.mapped("name"))}', subheader_fmt)
        row += 2

        for grp in groups:
            ws.merge_range(row, 0, row, 6, f"  {grp['bodega']}", bodega_title_fmt)
            row += 1

            for col_idx, header in enumerate(cols):
                ws.write(row, col_idx, header, tbl_hdr_fmt)
            row += 1

            for idx, r in enumerate(grp['rows']):
                is_alt = idx % 2 == 1
                c = cell_alt_fmt if is_alt else cell_fmt
                n = num_alt_fmt if is_alt else num_fmt
                m = money_alt_fmt if is_alt else money_fmt
                p = pct_alt_fmt if is_alt else pct_fmt

                ws.write(row, 0, r['ref'], c)
                ws.write(row, 1, r['product_name'], c)
                ws.write(row, 2, r['uom_name'], c)
                ws.write_number(row, 3, r['qty'], n)
                ws.write_number(row, 4, r['unit_cost'], m)
                ws.write_number(row, 5, r['total_val'], m)
                if grp['subtotal_val'] != 0:
                    ws.write_number(row, 6, r['total_val'] / grp['subtotal_val'], p)
                else:
                    ws.write(row, 6, '', p)
                row += 1

            ws.merge_range(row, 0, row, 2, f"SUBTOTAL - {grp['bodega']}", subtotal_row_fmt)
            ws.write_number(row, 3, grp['subtotal_qty'], subtotal_num_fmt)
            ws.write(row, 4, '', subtotal_row_fmt)
            ws.write_number(row, 5, grp['subtotal_val'], subtotal_money_fmt)
            if grp['subtotal_val'] > 0:
                ws.write_number(row, 6, grp['subtotal_val'] / gt['val_base'], subtotal_pct_fmt)
            else:
                ws.write(row, 6, '', subtotal_row_fmt)
            row += 2

        ws.merge_range(row, 0, row, 2, 'TOTAL GENERAL DE INVENTARIO', total_label_fmt)
        ws.write_number(row, 3, gt['qty'], total_num_fmt)
        ws.write(row, 4, '', total_label_fmt)
        ws.write_number(row, 5, gt['val'], total_money_fmt)
        ws.write_number(row, 6, 1.0, total_pct_fmt)

        for i, w in enumerate(col_widths):
            ws.set_column(i, i, w)

        workbook.close()
        output.seek(0)
        excel_file = output.read()

        attachment = self.env['ir.attachment'].create({
            'name': f'Valorizacion_{self.fecha.strftime("%Y%m%d")}.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(excel_file),
            'res_model': 'sv.valorizacion',
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }