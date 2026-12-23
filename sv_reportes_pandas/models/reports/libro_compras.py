from .base_report import BaseReport, ids_companias, nombre_companias
from datetime import datetime
from odoo.exceptions import UserError
import psycopg2
import logging
import pandas as pd
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

_logger = logging.getLogger(__name__)

class LibroCompras(BaseReport):
    report_name = 'libro_compras'
    report_title = 'Libro de Compras'

    @property
    def parameters(self):
        return {
            'year':{
                'type': 'integer',
                'string': 'Año',
                'required': True
            },
            'month': {
                'type': 'integer',
                'string': 'Mes',
                'required': True,
                'selection': [
                    (1, 'Enero'), (2, 'Febrero'), (3, 'Marzo'),
                    (4, 'Abril'), (5, 'Mayo'), (6, 'Junio'),
                    (7, 'Julio'), (8, 'Agosto'), (9, 'Septiembre'),
                    (10, 'Octubre'), (11, 'Noviembre'), (12, 'Diciembre')
                ]
            },
            'company_id': {
                'type': 'many2one',
                'string': 'Compañía',
                'required': True,
                'relation': 'res.company',
                'domain': [],
            },
            'contador': {
                'type': 'char',
                'string': 'Nombre Contador',
                'required': False,
            }
        }

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato personalizado similar a la imagen"""
        if not data:
            raise UserError("No hay datos para generar el Excel")
        
        # Obtener parámetros desde el contexto o parámetros pasados
        if params is None:
            params = {}
        
        company_id = params.get('company_id')
        month = params.get('month') or self.env.context.get('month', datetime.now().month)
        year = params.get('year')
        
        # Obtener información de la empresa
        # Con varias compañías (principal y sucursales) los datos fiscales salen de la primera
        companias = self.env['res.company'].browse(ids_companias(company_id))
        company = companias[:1]
        
        # Obtener nombres de mes
        month_names = {
            1: 'ENERO', 2: 'FEBRERO', 3: 'MARZO', 4: 'ABRIL',
            5: 'MAYO', 6: 'JUNIO', 7: 'JULIO', 8: 'AGOSTO',
            9: 'SEPTIEMBRE', 10: 'OCTUBRE', 11: 'NOVIEMBRE', 12: 'DICIEMBRE'
        }
        
        month_name = month_names[month]
        
        # Crear workbook y worksheet
        wb = Workbook()
        ws = wb.active
        ws.title = "Libro de Compras"
        
        # Configurar estilos
        title_font = Font(bold=True, size=12)
        subtitle_font = Font(bold=True, size=10)
        header_font = Font(bold=True, size=9)
        normal_font = Font(size=9)
        total_font = Font(bold=True, size=9, color='000000')  # Negrita y color negro
        center_alignment = Alignment(horizontal='center', vertical='center')
        left_alignment = Alignment(horizontal='left', vertical='center')
        right_alignment = Alignment(horizontal='right', vertical='center')
        
        # Bordes
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        current_row = 1
        
        # Título principal - Nombre de la empresa
        ws.merge_cells(f'A{current_row}:Q{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = ', '.join(companias.mapped('name')).upper() or "NOMBRE DE LA EMPRESA"
        cell.font = title_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Subtítulo
        ws.merge_cells(f'A{current_row}:Q{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = "LIBRO DE COMPRAS"
        cell.font = subtitle_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Información fiscal - extraer del partner_id de la compañía
        ws.merge_cells(f'A{current_row}:Q{current_row}')
        cell = ws[f'A{current_row}']
        
        # Obtener NIT y NRC del partner_id de la compañía
        if company.partner_id:
            partner = company.partner_id
            nit = partner.nit if hasattr(partner, 'nit') and partner.nit else "NIT"
            nrc = partner.nrc if hasattr(partner, 'nrc') and partner.nrc else "NRC"
        else:
            nit = "NIT"
            nrc = "NRC"
            
        cell.value = f"NIT:{nit}    NRC: {nrc}"
        cell.font = normal_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Mes y año
        ws.merge_cells(f'A{current_row}:Q{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = f"{month_name} {year}"
        cell.font = subtitle_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Nota sobre moneda
        ws.merge_cells(f'A{current_row}:Q{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = "VALORES EXPRESADOS EN DOLARES DE LOS ESTADOS UNIDOS"
        cell.font = normal_font
        cell.alignment = center_alignment
        current_row += 2  # Espacio adicional
        
        # Encabezados complejos de la tabla
        header_row = current_row
        
        # Primera fila de encabezados principales
        # # (A)
        ws.merge_cells(f'A{header_row}:A{header_row + 2}')
        ws[f'A{header_row}'] = "#"
        
        # FECHA (B)
        ws.merge_cells(f'B{header_row}:B{header_row + 2}')
        ws[f'B{header_row}'] = "FECHA"
        
        # # DE DOC (C)
        ws.merge_cells(f'C{header_row}:C{header_row + 2}')
        ws[f'C{header_row}'] = "# DE DOC"
        
        # NIT (D)
        ws.merge_cells(f'D{header_row}:D{header_row + 2}')
        ws[f'D{header_row}'] = "NIT"
        
        # N.R.C. (E)
        ws.merge_cells(f'E{header_row}:E{header_row + 2}')
        ws[f'E{header_row}'] = "N.R.C."
        
        # NOMBRE DEL PROVEEDOR (F)
        ws.merge_cells(f'F{header_row}:F{header_row + 2}')
        ws[f'F{header_row}'] = "NOMBRE DEL PROVEEDOR"
        
        # COMPRAS EXENTAS (G:H:I)
        ws.merge_cells(f'G{header_row}:I{header_row}')
        ws[f'G{header_row}'] = "COMPRAS EXENTAS"
        
        # COMPRAS GRAVADAS (J:K:L)
        ws.merge_cells(f'J{header_row}:L{header_row}')
        ws[f'J{header_row}'] = "COMPRAS GRAVADAS"
        
        # CREDITO FISCAL (M)
        ws.merge_cells(f'M{header_row}:M{header_row + 2}')
        ws[f'M{header_row}'] = "CREDITO FISCAL"
        
        # RETENCION (N)
        ws.merge_cells(f'N{header_row}:N{header_row + 2}')
        ws[f'N{header_row}'] = "RETENCION"
        
        # TOTAL COMPRAS (O)
        ws.merge_cells(f'O{header_row}:O{header_row + 2}')
        ws[f'O{header_row}'] = "TOTAL COMPRAS"
        
        # RET. A TERCEROS (P)
        ws.merge_cells(f'P{header_row}:P{header_row + 2}')
        ws[f'P{header_row}'] = "RET. A TERCEROS"
        
        # COMPRAS A SUJETO EXCLUIDO (N)
        ws.merge_cells(f'Q{header_row}:Q{header_row + 2}')
        ws[f'Q{header_row}'] = "SUJETO EXCLUIDO"
        
        # Aplicar estilos a primera fila
        for col in ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q']:
            cell = ws[f'{col}{header_row}']
            cell.font = header_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        header_row += 1
        
        # Segunda fila de encabezados
        # COMPRAS EXENTAS - INTERNAS (G), INTERNACION (H)
        ws[f'G{header_row}'] = "INTERNAS"
        ws[f'H{header_row}'] = "INTERNACION"
        ws[f'I{header_row}'] = "IMPORTACION"
        
        # COMPRAS GRAVADAS - INTERNAS (I), INTERNACION (J)
        ws[f'J{header_row}'] = "INTERNAS"
        ws[f'K{header_row}'] = "INTERNACION"
        ws[f'L{header_row}'] = "IMPORTACION"
        
        # Aplicar estilos a segunda fila
        for col in ['G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q']:
            cell = ws[f'{col}{header_row}']
            cell.font = header_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        # Aplicar bordes a las celdas mergeadas que no tienen contenido en esta fila
        for col in ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q']:
            if ws[f'{col}{header_row}'].value is None:
                ws[f'{col}{header_row}'].border = thin_border
        
        header_row += 1
        
        # Tercera fila (aplicar bordes a celdas mergeadas sin contenido)
        for col in ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q']:
            if ws[f'{col}{header_row}'].value is None:
                ws[f'{col}{header_row}'].border = thin_border
        
        current_row = header_row + 1
        
        # Calcular totales para el resumen y para la fila de totales
        total_compras_exentas = 0
        total_internaciones_exentas = 0
        total_importaciones_exentas = 0
        total_compras_gravadas = 0
        total_internaciones_gravadas = 0
        total_importaciones_gravadas = 0
        total_credito_fiscal = 0
        total_iva_percibido = 0
        total_iva_retenido = 0
        total_excluido = 0
        total_general = 0
        
        # Totales por columna para la fila de totales
        total_col_g = 0  # EXENTAS INTERNAS
        total_col_h = 0  # EXENTAS INTERNACION
        total_col_i = 0  # EXENTAS IMPORTACION
        total_col_j = 0  # GRAVADAS INTERNAS
        total_col_k = 0  # GRAVADAS INTERNACION
        total_col_l = 0  # GRAVADAS IMPORTACION
        total_col_m = 0  # CREDITO FISCAL
        total_col_n = 0  # RETENCION
        total_col_o = 0  # TOTAL COMPRAS
        total_col_p = 0  # RET. A TERCEROS
        total_col_q = 0  # COMPRAS A SUJETO EXCLUIDO
        
        # Agregar datos
        for i, row_data in enumerate(data, 1):
            # Obtener valores de la fila
            exento = float(row_data.get('exento', 0))
            gravado = float(row_data.get('gravado', 0))
            exentoimportacion = float(row_data.get('exentoimportacion', 0))
            gravadoimportacion = float(row_data.get('gravadoimportacion', 0))
            iva = float(row_data.get('iva', 0))
            retenido = float(row_data.get('retenido', 0))
            percibido = float(row_data.get('percibido', 0))
            excluido = float(row_data.get('excluido', 0))
            #importacion = row_data.get('importacion', False)
            importacion = bool(row_data.get('importacion', False))
            
            # Clasificar según si es importación o no
            if importacion:
                if exentoimportacion > 0:
                    total_importaciones_exentas += exentoimportacion
                if gravadoimportacion > 0:
                    total_importaciones_gravadas += gravadoimportacion
            else:
                # Sin filtrar > 0: las notas de crédito vienen en negativo y deben restar
                total_compras_exentas += exento
                total_compras_gravadas += gravado
            
            # Acumular otros totales
            total_credito_fiscal += iva
            total_iva_percibido += percibido
            total_iva_retenido += retenido
            
            # Total de la fila
            total_fila = exento + exentoimportacion + gravado + gravadoimportacion + iva + retenido + percibido
            total_general += total_fila
            total_excluido += excluido
            
            # Calcular valores para cada columna
            val_g = exento if not importacion else 0.00  # EXENTAS INTERNAS
            val_h = 0.00  # EXENTAS INTERNACION
            val_i = exentoimportacion if importacion else 0.00  # EXENTAS IMPORTACION
            val_j = gravado if not importacion else 0.00  # GRAVADAS INTERNAS
            val_k = 0.00  # GRAVADAS INTERNACION
            val_l = gravadoimportacion if importacion else 0.00 # GRAVADAS IMPORTACION
            val_m = iva  # CREDITO FISCAL
            val_n = retenido  # RETENCION
            val_o = total_fila  # TOTAL COMPRAS
            val_p = percibido  # RET. A TERCEROS
            val_q = excluido  # COMPRAS A SUJETO EXCLUIDO
            
            # Acumular totales por columna
            total_col_g += val_g
            total_col_h += val_h
            total_col_i += val_i
            total_col_j += val_j
            total_col_k += val_k
            total_col_l += val_l
            total_col_m += val_m
            total_col_n += val_n
            total_col_o += val_o
            total_col_p += val_p
            total_col_q += val_q
            
            # Datos de la fila en el orden correcto: A-O
            row_values = [
                i,  # A - #
                row_data.get('fecha', ''),  # B - FECHA
                row_data.get('factura', ''),  # C - # DE DOC
                row_data.get('nit', ''),  # D - NIT
                row_data.get('nrc', ''),  # E - N.R.C.
                row_data.get('proveedor', ''),  # F - NOMBRE DEL PROVEEDOR
                val_g,  # G - EXENTAS INTERNAS
                val_h,  # H - EXENTAS INTERNACION
                val_i,  # I - EXENTAS IMPORTACION
                val_j,  # J - GRAVADAS INTERNAS
                val_k,  # K - GRAVADAS INTERNACION
                val_l,  # L - GRAVADAS IMPORTACION
                val_m,  # M - CREDITO FISCAL
                val_n,  # N - RETENCION
                val_o,  # O - TOTAL COMPRAS
                val_p,   # P - RET. A TERCEROS
                val_q  # Q - COMPRAS A SUJETO EXCLUIDO
            ]
            
            # Escribir datos en las celdas
            for col_idx, value in enumerate(row_values, 1):
                cell = ws.cell(row=current_row, column=col_idx, value=value)
                cell.font = normal_font
                cell.border = thin_border
                
                # Alineación según tipo de dato
                if isinstance(value, (int, float)) and col_idx > 6:
                    cell.alignment = right_alignment
                    cell.number_format = '#,##0.00'
                elif col_idx <= 2:
                    cell.alignment = center_alignment
                else:
                    cell.alignment = left_alignment
            
            current_row += 1
        
        # AGREGAR FILA DE TOTALES
        total_row_values = [
            '',  # A - # (vacío)
            '',  # B - FECHA (vacío)
            '',  # C - # DE DOC (vacío)
            '',  # D - NIT (vacío)
            '',  # E - N.R.C. (vacío)
            'TOTALES',  # F - Etiqueta TOTALES
            total_col_g,  # G - EXENTAS INTERNAS
            total_col_h,  # H - EXENTAS INTERNACION
            total_col_i,  # H - EXENTAS IMPORTACION
            total_col_j,  # I - GRAVADAS INTERNAS
            total_col_k,  # J - GRAVADAS INTERNACION
            total_col_l,  # J - GRAVADAS IMPORTACION
            total_col_m,  # K - CREDITO FISCAL
            total_col_n,  # L - RETENCION
            total_col_o,  # M - TOTAL COMPRAS
            total_col_p,  # N - COMPRAS A SUJETO EXCLUIDO
            total_col_q   # O - RET. A TERCEROS
        ]
        
        # Escribir fila de totales
        for col_idx, value in enumerate(total_row_values, 1):
            cell = ws.cell(row=current_row, column=col_idx, value=value)
            cell.font = total_font
            cell.border = thin_border
            
            # Alineación según tipo de dato
            if isinstance(value, (int, float)) and col_idx > 6:
                cell.alignment = right_alignment
                cell.number_format = '#,##0.00'
            elif col_idx == 6:
                cell.alignment = center_alignment
            else:
                cell.alignment = center_alignment
        
        current_row += 1
        
        # Espacio antes del resumen (ajustado para incluir la fila de totales)
        current_row += 3
        
        # Tabla resumen - MOVIDA 5 COLUMNAS A LA DERECHA (comienza en columna F)
        ws[f'F{current_row}'] = "RESUMEN DE COMPRAS"
        ws[f'F{current_row}'].font = subtitle_font
        current_row += 1
        
        # Datos del resumen en formato tabla
        resumen_data = [
            ("Compras Exentas", total_compras_exentas),
            ("Internaciones Exentas", total_internaciones_exentas),
            ("Importaciones Exentas", total_importaciones_exentas),
            ("Compras Gravadas", total_compras_gravadas),
            ("Internaciones Gravadas", total_internaciones_gravadas),
            ("Importaciones Gravadas", total_importaciones_gravadas),
            ("Credito Fiscal", total_credito_fiscal),
            ("Ret. A Terceros", total_iva_percibido),
            ("IVA Retenido", total_iva_retenido),
            ("TOTAL", total_general),
            ("Compras a Sujeto Excluido", total_excluido)
        ]
        
        for concepto, valor in resumen_data:
            # Concepto en columna F (columna 6)
            cell = ws.cell(row=current_row, column=6, value=concepto)
            cell.font = normal_font
            cell.alignment = left_alignment
            cell.border = thin_border
            
            # Valor en columna G (columna 7)
            cell = ws.cell(row=current_row, column=7, value=valor)
            cell.font = normal_font
            cell.alignment = right_alignment
            cell.number_format = '#,##0.00'
            cell.border = thin_border
            
            current_row += 1
        
        # Espacio antes de la firma
        current_row += 3
        
        # Agregar sección de firmas
        self._add_signature_section(ws, current_row, params)
        
        # Ajustar ancho de columnas
        column_widths = {
            'A': 5,   # #
            'B': 12,  # FECHA
            'C': 15,  # # DE DOC
            'D': 15,  # NIT
            'E': 12,  # N.R.C.
            'F': 25,  # NOMBRE DEL PROVEEDOR
            'G': 12,  # EXENTAS INTERNAS
            'H': 12,  # EXENTAS INTERNACION
            'I': 12,  # EXENTAS IMPORTACION
            'J': 12,  # GRAVADAS INTERNAS
            'K': 12,  # GRAVADAS INTERNACION
            'L': 12,  # GRAVADAS IMPORTACION
            'M': 12,  # CREDITO FISCAL
            'N': 12,  # RETENCION
            'O': 15,  # TOTAL COMPRAS
            'P': 12,   # RET. A TERCEROS
            'Q': 15  # COMPRAS A SUJETO EXCLUIDO
        }
        
        for col, width in column_widths.items():
            ws.column_dimensions[col].width = width
        
        # Guardar en BytesIO
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        return output.getvalue()
    
    def _add_signature_section(self, worksheet, start_row, params):
        """Agrega la sección de firmas al final del reporte"""
        
        # Líneas de firma - distribuidas en las columnas del reporte
        signature_row = start_row
        
        # Contador (columnas F-H)
        worksheet.merge_cells(f'F{signature_row}:H{signature_row}')
        cell = worksheet[f'F{signature_row}']
        cell.value = "_" * 30
        cell.alignment = Alignment(horizontal='center')
        
        # Nombres debajo de las líneas
        names_row = signature_row + 1
        
        contador = params.get('contador', 'Contador')
        
        worksheet.merge_cells(f'F{names_row}:H{names_row}')
        cell = worksheet[f'F{names_row}']
        cell.value = contador
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(size=9)
        
        # Títulos de los roles
        roles_row = names_row + 1
        
        worksheet.merge_cells(f'F{roles_row}:H{roles_row}')
        cell = worksheet[f'F{roles_row}']
        cell.value = "Contador o Contribuyente"
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(bold=True, size=9)
    
    def get_query(self, params):
        query = """
select 
    to_char(fecha, 'DD/MM/YY') as  fecha,
    '4' as ClaseDocumento,
    case when move_type = 'in_refund' then '05' else '03' end as tipodocumento,
    replace(coalesce(factura, ''), '-', '') as factura,
    -- Campo NIT: sujeto excluido -> DUI, o el NIT si no tiene DUI (igual que el DTE 14);
    -- los demás -> NIT
    CASE 
        WHEN excluido > 0 THEN REPLACE(REPLACE(TRIM(COALESCE(NULLIF(TRIM(dui), ''), nit)), ' ', ''), '-', '')
        WHEN is_company = False AND NIT IS NOT NULL AND TRIM(NIT) <> '' 
        THEN REPLACE(NIT, '-', '')
        ELSE replace(NIT, '-', '')
    END AS nit,
    --replace(NIT, '-', '') as nit,
    -- Campo NRC: vacío si es sujeto excluido, sino mostrar NRC si is_company = True
    CASE 
        WHEN excluido > 0 THEN ''
        WHEN is_company = True AND NRC IS NOT NULL AND TRIM(NRC) <> '' 
        THEN REPLACE(NRC, '-', '')
        ELSE ''
    END AS nrc,
    proveedor,
    case when Importacion = False then exento else 0.00 end as exento,
    0.00 as exentoInternacion,
    case when Importacion = True then exento else 0.00 end as exentoImportacion,
    case when Importacion = False then Gravado else 0.00 end as Gravado,
    0.00 as GravadoInternacion,
    case when Importacion = True then gravadoimportacion else 0.00 end as gravadoimportacion,
    0.00 as gravadoImportacionServicios,
    iva,
    exento + Gravado + gravadoimportacion + iva as total,
    case when dui is not null then dui else '' end as dui,
    coalesce(split_part(tipo_operacion, ' ', 1),'') as tipo_operacion,
    coalesce(split_part(tipo_costo_gasto, ' ', 1),'') as tipo_costo_gasto,
    excluido,
    retenido,
    percibido,
    Importacion as importacion,
    '3' as Anexo
from (
    -- PRIMERA SUBCONSULTA: Facturas de compra normales
    select ai.id as id,
           ai.invoice_date as fecha,
           ai."codigoGen" as factura,
           ai.tipo_operaciondte as tipo_operacion,
           ai."tipo_costo_gasto" as tipo_costo_gasto,
           replace (rp.name,'"','') as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
           rp.is_company as is_company,
           REPLACE(REPLACE(TRIM(rp.dui), ' ', ''), '-', '') AS dui,
           False as Importacion,
           /* Calculando el gravado (todo lo que tiene un impuesto aplicado de IVA) */
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.code) = 'iva')
           ) as Gravado,
           0.00 as gravadoimportacion, 
           /* Calculando el exento que no tiene IVA */
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.code) = 'exento')
           ) as exento,
           /* Calculando el IVA */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and lower(atg.code) = 'iva'
           ) as iva,
           0.00 as excluido,
           /* Calculando el RETENIDO */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and lower(atg.code) = 'retencion'
           ) as retenido,
           /* Calculando el PERCIBIDO */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and atg.code = 'Percepcion'
           ) as percibido,
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    WHERE 
        ai.company_id IN %(company_id)s
        AND date_part('year', ai.date) = %(year)s
        AND date_part('month', ai.date) = %(month)s
        and ai.move_type = 'in_invoice' 
        and ai.state in ('posted')  
        and doc.contribuyente = true
        and doc.codigo != 'excluido' 
        and ((doc.requiere_poliza is null) or (doc.requiere_poliza = false))
        and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
    
    union all
    
    -- SEGUNDA SUBCONSULTA: Notas de crédito
    select ai.id as id,
           ai.invoice_date as fecha,
           ai."codigoGen" as factura,
           ai.tipo_operaciondte,
           ai."tipo_costo_gasto",
           rp.name as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
           rp.is_company as is_company,
           REPLACE(REPLACE(TRIM(rp.dui), ' ', ''), '-', '') AS dui,
           False as Importacion,
           /* Gravado en negativo: la nota de crédito resta del libro. Se busca por código del
              grupo de impuesto, igual que en las facturas (el nombre en Odoo 18 es JSON traducible) */
           -(select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.code) = 'iva')
           ) as Gravado,
           0.00 as gravadoimportacion, 
           /* Exento en negativo */
           -(select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.code) = 'exento')
           ) as exento,
           /* IVA: en la nota el impuesto va al haber, debe - haber ya sale negativo */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and lower(atg.code) = 'iva'
           ) as iva,
           0.00 as excluido,
           /* Calculando el RETENIDO */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and lower(atg.code) = 'retencion'
           ) as retenido,
           /* Calculando el PERCIBIDO */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and atg.code = 'Percepcion'
           ) as percibido,
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    WHERE 
        ai.company_id IN %(company_id)s
        AND date_part('year', ai.date) = %(year)s
        AND date_part('month', ai.date) = %(month)s
        and ai.move_type = 'in_refund' 
        and doc.contribuyente = true 
        and ((doc.requiere_poliza is null) or (doc.requiere_poliza = false))
        and ai.state in ('posted') 
        and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
      
    union all
    
    -- TERCERA SUBCONSULTA: Sujeto excluido
    select ai.id as id,
           ai.invoice_date as fecha,
           ai."uuid" as factura,
           ai.tipo_operaciondte,
           ai."tipo_costo_gasto",
           rp.name as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
           rp.is_company as is_company,
           REPLACE(REPLACE(TRIM(rp.dui), ' ', ''), '-', '') AS dui,
           False as Importacion,
           0.00 as Gravado,
           0.00 as gravadoimportacion, 
           0.00 as exento,
           0.00 as iva,
           ai.amount_untaxed as excluido,
           0.00 as retenido,
           0.00 as percibido,
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    WHERE 
        ai.company_id IN %(company_id)s
        AND date_part('year', ai.date) = %(year)s
        AND date_part('month', ai.date) = %(month)s
        and ai.move_type = 'in_invoice' 
        and doc.contribuyente = false
        and doc.codigo = 'excluido' 
        and ((doc.requiere_poliza is null) or (doc.requiere_poliza = false))
        and ai.state in ('posted') 
        and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
    
    union all

    -- CUARTA SUBCONSULTA: Importaciones
    select ai.id as id,
           ai.invoice_date as fecha,
           ai."codigoGen" as factura,
           ai.tipo_operaciondte,
           ai."tipo_costo_gasto",
           rp.name as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
           rp.is_company as is_company,
           REPLACE(REPLACE(TRIM(rp.dui), ' ', ''), '-', '') AS dui,
           True as Importacion,
           0.00 as Gravado,  
           round((select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
            and exists(select 1
                        from account_move_line_account_tax_rel ailt
                        inner join account_tax atx on ailt.account_tax_id = atx.id
                        inner join account_tax_group atg on atx.tax_group_id = atg.id
                        where ailt.account_move_line_id = ail.id
                            and lower(atg.code) = 'ivai')
            ) / 0.13, 2) as  gravadoimportacion,
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
            and exists(select 1
                        from account_move_line_account_tax_rel ailt
                        inner join account_tax atx on ailt.account_tax_id = atx.id
                        inner join account_tax_group atg on atx.tax_group_id = atg.id
                        where ailt.account_move_line_id = ail.id
                            and lower(atg.code) = 'exento')
           ) as Exento,
           --round(ai.amount_total - (ai.amount_total / 1.13), 2) as Iva,
             round(
                (select coalesce(sum(ail.price_total), 0.00)
                from account_move_line ail
                where ail.move_id = ai.id
                and exists(select 1
                            from account_move_line_account_tax_rel ailt
                            inner join account_tax atx on ailt.account_tax_id = atx.id
                            inner join account_tax_group atg on atx.tax_group_id = atg.id
                            where ailt.account_move_line_id = ail.id
                                and lower(atg.code) = 'ivai')
                ), 2) as Iva,
           /* Otros cálculos aquí */
           0.00 as excluido,
           0.00 as retenido,
           0.00 as percibido,
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    WHERE 
        ai.company_id IN %(company_id)s
        AND date_part('year', ai.date) = %(year)s
        AND date_part('month', ai.date) = %(month)s
        and ai.move_type = 'in_invoice' 
        and doc.contribuyente = true 
        and doc.requiere_poliza = true
        and ai.state in ('posted') 
        and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
        and exists (
            select 1
            from account_move_line ail
            inner join account_move_line_account_tax_rel ailt on ailt.account_move_line_id = ail.id
            inner join account_tax atx on ailt.account_tax_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ail.move_id = ai.id
            and lower(atg.code) = 'ivai'
        )
) S
order by s.fecha, s.factura, s.nrc, s.nit
"""
        return query
    
    def execute_query(self, params):
        self.validate_parameters(params)

        try:
            _logger.info("Executing query with params: %s", params)
            _logger.info("Executing query with params: %s", params)
            
            if not isinstance(params.get('year'), int):
                raise UserError(f"El año debe ser un número entero, se recibió: {params.get('year')} ({type(params.get('year'))})")
            
            if not isinstance(params.get('month'), int):
                raise UserError(f"El mes debe ser un número entero, se recibió: {params.get('month')} ({type(params.get('month'))})")
            
            params['company_id'] = ids_companias(params.get('company_id'))

            # Ejecutar la consulta
            query = self.get_query(params)
            _logger.info("SQL Query: %s", query)
            self.env.cr.execute(query, params)
            results = self.env.cr.dictfetchall()
        
            if not results:
                error_msg = (
                    f"No se encontraron documentos para:\n"
                    f"- Año: {params['year']}\n"
                    f"- Mes: {params['month']}\n"
                    f"- Compañía: {nombre_companias(self.env, params['company_id'])}\n\n"
                    f"Documentos existentes en el sistema:\n"
                )
                self.env['bus.bus']._sendone(
                    self.env.user.partner_id,
                    'simple_notification',
                    {
                        'title':'No data',
                        'message': error_msg,
                        'type':'warning',
                        'sticky':True
                    }
                )
                raise UserError(error_msg)
            return results
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")