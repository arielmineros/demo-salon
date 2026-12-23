from .base_report import BaseReport
from datetime import datetime
from odoo.exceptions import UserError
import psycopg2
import logging
import pandas as pd
from io import BytesIO
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
import base64
from odoo import models, fields, api
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter

"""
    echo por el layox
    ⠄⠄⠄⠄⢠⣿⣿⣿⣿⣿⢻⣿⣿⣿⣿⣿⣿⣿⣿⣯⢻⣿⣿⣿⣿⣆⠄⠄⠄
    ⠄⠄⣼⢀⣿⣿⣿⣿⣏⡏⠄⠹⣿⣿⣿⣿⣿⣿⣿⣿⣧⢻⣿⣿⣿⣿⡆⠄⠄
    ⠄⠄⡟⣼⣿⣿⣿⣿⣿⠄⠄⠄⠈⠻⣿⣿⣿⣿⣿⣿⣿⣇⢻⣿⣿⣿⣿⠄⠄
    ⠄⢰⠃⣿⣿⠿⣿⣿⣿⠄⠄⠄⠄⠄⠄⠙⠿⣿⣿⣿⣿⣿⠄⢿⣿⣿⣿⡄⠄
    ⠄⢸⢠⣿⣿⣧⡙⣿⣿⡆⠄⠄⠄⠄⠄⠄⠄⠈⠛⢿⣿⣿⡇⠸⣿⡿⣸⡇⠄
    ⠄⠈⡆⣿⣿⣿⣿⣦⡙⠳⠄⠄⠄⠄⠄⠄⢀⣠⣤⣀⣈⠙⠃⠄⠿⢇⣿⡇⠄
    ⠄⠄⡇⢿⣿⣿⣿⣿⡇⠄⠄⠄⠄⠄⣠⣶⣿⣿⣿⣿⣿⣿⣷⣆⡀⣼⣿⡇⠄
    ⠄⠄⢹⡘⣿⣿⣿⢿⣷⡀⠄⢀⣴⣾⣟⠉⠉⠉⠉⣽⣿⣿⣿⣿⠇⢹⣿⠃⠄
    ⠄⠄⠄⢷⡘⢿⣿⣎⢻⣷⠰⣿⣿⣿⣿⣦⣀⣀⣴⣿⣿⣿⠟⢫⡾⢸⡟⠄.
    ⠄⠄⠄⠄⠻⣦⡙⠿⣧⠙⢷⠙⠻⠿⢿⡿⠿⠿⠛⠋⠉⠄⠂⠘⠁⠞⠄⠄⠄
    ⠄⠄⠄⠄⠄⠈⠙⠑⣠⣤⣴⡖⠄⠿⣋⣉⣉⡁⠄⢾⣦⠄⠄⠄⠄⠄⠄⠄⠄
    """
_logger = logging.getLogger(__name__)

class AdValoremReport(BaseReport):
    report_name = 'ad_valorem_report'
    report_title = 'Ad Valorem'
    
    @property
    def parameters(self):
        return{
           'date_from': {
                'type': 'date',
                'string': 'Fecha Inicio',
                'required': False,
            },
            'date_to': {
                'type': 'date', 
                'string': 'Fecha Fin',
                'required': True,
            },
            'categoria_productos': {
                'type': 'many2many',
                'string': 'Categoría de Productos',
                'required': False,
                'relation': 'product.category',
                'domain': [],
            },
            
            
        }
    def get_query(self, params):
        fecha_inicio = params.get('date_from')
        fecha_fin = params.get('date_to')
        categoria_productos = params.get('categoria_productos', [])

        if hasattr(categoria_productos, 'ids'):
            categoria_productos = categoria_productos.ids
        elif not isinstance(categoria_productos, (list, tuple)):
            categoria_productos = [categoria_productos]

        data = self.get_report_data(fecha_inicio, fecha_fin, categoria_productos)

        if not data:
            raise UserError("No se encontraron datos para el rango y filtros especificados.")

        mensaje = " **Reporte Acumulado**\n\n"
        for item in data:
            mensaje += (
                f"Producto: {item['producto']}\n"
                f"Categoría: {item['categoria']}\n"
                f"Cantidad: {item['cantidad']}\n"
                f"valor_venta: {item['valor_venta']:.2f}\n"
                f"precio_sugerido: {item['precio_sugerido']:.2f}\n"
                
                "----------------------\n"
            )
        #self.generate_excel_ad(data)
        #raise UserError(mensaje)
        return data 

    def get_report_data(self, fecha_inicio, fecha_fin, categoria_ids):
        
        aml_lines = self.env['account.move.line'].search([
            ('date', '>=', fecha_inicio),
            ('date', '<=', fecha_fin),
            ('product_id', '!=', False),
            ('product_category_id', '!=', False),
            ('product_category_id', 'in', categoria_ids),
            ('move_id.state', '=', 'posted'),   
            ('quantity', '!=', 0),
            # ('move_id.dte_estado', '=', 'PROCESADO'),

        ])
        
        report_data = {}
        
        for line in aml_lines:
            producto = line.product_id
            categoria = line.product_category_id
            key = (producto.id, categoria.id if categoria else False)
            
            list_price = producto.list_price or 0.0
            precio_sugerido = 0.0
            
            if hasattr(producto, 'precio_sugerido') and producto.precio_sugerido:
                precio_sugerido = producto.precio_sugerido
            elif hasattr(producto.product_tmpl_id, 'precio_sugerido') and producto.product_tmpl_id.precio_sugerido:
                precio_sugerido = producto.product_tmpl_id.precio_sugerido
            
            diferencia_precio = list_price - precio_sugerido
            precio_sin_iva = round(diferencia_precio / 1.13, 2) if diferencia_precio else 0.0
            if  categoria.id in [ 369]:
                multiplicacion_8_39 = precio_sin_iva * 0.39
            else:
                multiplicacion_8_39 = precio_sin_iva * 0.08
            
                

            
            if key not in report_data:
                report_data[key] = {
                    'producto': producto.name,
                    'categoria': categoria.name if categoria else 'N/A',
                    'cantidad': 0.0,
                    'valor': 0.0,
                    'valor_venta': list_price,
                    'precio_sugerido': precio_sugerido,
                    'precio_diferencia': diferencia_precio,
                    'precio_sin_iva': precio_sin_iva,
                    'venta_gravda':0.0,
                    'multiplicacion_8_porciento': multiplicacion_8_39,
                    'total': 0.0,
                }
            
            report_data[key]['cantidad'] += line.quantity or 0.0
            report_data[key]['valor'] += line.price_subtotal or 0.0
        
        result_data = []
        for data in report_data.values():
            data['total'] = data['multiplicacion_8_porciento'] * data['cantidad']
            data['venta_gravda'] = round(data['precio_sin_iva'] * data['cantidad'],2)
            result_data.append(data)
        
        return sorted(result_data, key=lambda x: (x['categoria'], x['producto']))


    def generate_excel_ad(self, data):
        if not data:
            raise UserError("No hay datos para generar el Excel")
        print("dentro de generate_excel_ad")
        
        df = pd.DataFrame(data)
        columnas = ['producto', 'categoria', 'cantidad', 'valor_venta', 'precio_sugerido',
                    'precio_diferencia','precio_sin_iva','venta_gravda', 'multiplicacion_8_porciento', 'total']
        df = df[columnas]
        
        categorias = df.groupby('categoria')
        
        wb = Workbook()
        ws = wb.active
        ws.title = "Ad Valorem Report " + datetime.now().strftime("%Y-%m-%d %H-%M")
        
        header_font = Font(name='Arial', size=12, bold=True, color='FFFFFF')
        header_fill = PatternFill(start_color='006B2C', end_color='006B2C', fill_type='solid')
        header_alignment = Alignment(horizontal='center', vertical='center')
        
        category_font = Font(name='Arial', size=14, bold=True, color='FFFFFF')
        category_fill = PatternFill(start_color='2E8B57', end_color='2E8B57', fill_type='solid')  
        category_alignment = Alignment(horizontal='center', vertical='center')
        
        data_font = Font(name='Arial', size=10)
        data_alignment = Alignment(horizontal='center', vertical='center')
        
        row_color1 = PatternFill(start_color='F0F8F0', end_color='F0F8F0', fill_type='solid')  
        row_color2 = PatternFill(start_color='E8F5E8', end_color='E8F5E8', fill_type='solid')  
        
        subtotal_font = Font(name='Arial', size=11, bold=True, color='FFFFFF')
        subtotal_fill = PatternFill(start_color='4CAF50', end_color='4CAF50', fill_type='solid')  
        
        total_font = Font(name='Arial', size=12, bold=True, color='FFFFFF')
        total_fill = PatternFill(start_color='1B5E20', end_color='1B5E20', fill_type='solid')  
        
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        thick_border = Border(
            left=Side(style='thick'),
            right=Side(style='thick'),
            top=Side(style='thick'),
            bottom=Side(style='thick')
        )
        
        nombres_columnas = {
            'producto': 'Producto',
            'categoria': 'Categoría', 
            'cantidad': 'Cantidad',
            'valor_venta': 'Valor Venta',
            'precio_sugerido': 'Precio Sugerido',
            'precio_diferencia': 'Diferencia',
            'precio_sin_iva': 'Precio sin IVA',
            'venta_gravda': 'Venta Gravada',
            'multiplicacion_8_porciento': 'Impuesto 8% y 39% para cigarros',
            'total': 'Total'
        }
        
        ws.merge_cells('A1:I1')
        titulo_cell = ws['A1']
        titulo_cell.value = f"REPORTE AD VALOREM - {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        titulo_cell.font = Font(name='Arial', size=16, bold=True, color='006B2C')
        titulo_cell.alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[1].height = 35
        
        current_row = 3
        totales_generales = {col: 0 for col in [3, 4, 5, 6, 7, 8, 9,10]} 
        
        for categoria_nombre, grupo_categoria in categorias:
            ws.merge_cells(f'A{current_row}:I{current_row}')
            categoria_cell = ws[f'A{current_row}']
            categoria_cell.value = f"CATEGORÍA: {categoria_nombre.upper()}"
            categoria_cell.font = category_font
            categoria_cell.fill = category_fill
            categoria_cell.alignment = category_alignment
            categoria_cell.border = thick_border
            ws.row_dimensions[current_row].height = 30
            current_row += 1
            
            for col_num, col_name in enumerate(grupo_categoria.columns, start=1):
                cell = ws.cell(row=current_row, column=col_num)
                cell.value = nombres_columnas.get(col_name, col_name)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = header_alignment
                cell.border = thin_border
            
            ws.row_dimensions[current_row].height = 25
            current_row += 1
            
            data_start_row = current_row
            for i, (index, row) in enumerate(grupo_categoria.iterrows()):
                fill_color = row_color1 if i % 2 == 0 else row_color2
                
                for col_num, value in enumerate(row.values, start=1):
                    cell = ws.cell(row=current_row, column=col_num)
                    cell.value = value
                    cell.font = data_font
                    cell.alignment = data_alignment
                    cell.border = thin_border
                    cell.fill = fill_color
                    
                    if col_num in [4, 5, 6, 7, 8, 9,10]: 
                        if isinstance(value, (int, float)):
                            cell.number_format = '"$"#,##0.00'
                    elif col_num == 3:  
                        if isinstance(value, (int, float)):
                            cell.number_format = '#,##0'
                
                current_row += 1
            
            subtotal_row = current_row
            ws.cell(row=subtotal_row, column=1, value=f"SUBTOTAL {categoria_nombre.upper()}").font = subtotal_font
            ws.cell(row=subtotal_row, column=1).fill = subtotal_fill
            ws.cell(row=subtotal_row, column=1).alignment = Alignment(horizontal='center', vertical='center')
            ws.cell(row=subtotal_row, column=1).border = thin_border
            
            columnas_numericas = [3, 4, 5, 6, 7, 8, 9,10]
            
            for col_num in columnas_numericas:
                if data_start_row < subtotal_row:
                    formula = f"=SUM({ws.cell(row=data_start_row, column=col_num).coordinate}:{ws.cell(row=subtotal_row-1, column=col_num).coordinate})"
                    subtotal_cell = ws.cell(row=subtotal_row, column=col_num)
                    subtotal_cell.value = formula
                    subtotal_cell.font = subtotal_font
                    subtotal_cell.fill = subtotal_fill
                    subtotal_cell.alignment = Alignment(horizontal='center', vertical='center')
                    subtotal_cell.border = thin_border
                    
                    if col_num in [4, 5, 6, 7, 8, 9,10]:  
                        subtotal_cell.number_format = '"$"#,##0.00'
                    elif col_num == 3:  
                        subtotal_cell.number_format = '#,##0'
                    
                    totales_generales[col_num] += grupo_categoria.iloc[:, col_num-1].sum()
            
            for col_num in [2]: 
                cell = ws.cell(row=subtotal_row, column=col_num)
                cell.value = ""
                cell.fill = subtotal_fill
                cell.border = thin_border
            
            current_row += 2  
        
        current_row += 1
        ws.merge_cells(f'A{current_row}:I{current_row}')
        total_general_cell = ws[f'A{current_row}']
        total_general_cell.value = "RESUMEN GENERAL"
        total_general_cell.font = Font(name='Arial', size=14, bold=True, color='FFFFFF')
        total_general_cell.fill = PatternFill(start_color='1B5E20', end_color='1B5E20', fill_type='solid')
        total_general_cell.alignment = Alignment(horizontal='center', vertical='center')
        total_general_cell.border = thick_border
        ws.row_dimensions[current_row].height = 35
        current_row += 2
        
        ws.cell(row=current_row, column=1, value="TOTAL GENERAL").font = total_font
        ws.cell(row=current_row, column=1).fill = total_fill
        ws.cell(row=current_row, column=1).alignment = Alignment(horizontal='center', vertical='center')
        ws.cell(row=current_row, column=1).border = thick_border
        
        for col_num in [2]:  
            cell = ws.cell(row=current_row, column=col_num)
            cell.value = ""
            cell.fill = total_fill
            cell.border = thick_border
        
        for col_num in [3, 4, 5, 6, 7, 8, 9,10]:
            total_cell = ws.cell(row=current_row, column=col_num)
            total_cell.value = totales_generales[col_num]
            total_cell.font = total_font
            total_cell.fill = total_fill
            total_cell.alignment = Alignment(horizontal='center', vertical='center')
            total_cell.border = thick_border
            
            if col_num in [4, 5, 6, 7, 8, 9,10]:  
                total_cell.number_format = '"$"#,##0.00'
            elif col_num == 3: 
                total_cell.number_format = '#,##0'
        
        column_widths = {
            1: 40,  # Producto
            2: 25,  # Categoría
            3: 15,  # Cantidad
            4: 18,  # Valor Venta
            5: 18,  # Precio Sugerido
            6: 18,  # Diferencia
            7: 18,  # Precio sin IVA
            8: 22,  # Mult. 8%
            9: 18 ,  # Total
            10:18
        }
        
        for col_num, width in column_widths.items():
            column_letter = get_column_letter(col_num)
            ws.column_dimensions[column_letter].width = width
        
        ws.freeze_panes = "A5"
        
        print("dentro de generate_excel_ad 2")
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        file_data = output.getvalue()
        print("dentro de generate_excel_ad 3")
        
        attachment = self.env['ir.attachment'].create({
            'name': f"Reporte_AdValorem_{fields.Date.today().strftime('%Y%m%d')}.xlsx",
            'datas': base64.b64encode(file_data),
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        print("dentro de generate_excel_ad 4")
        
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }        
