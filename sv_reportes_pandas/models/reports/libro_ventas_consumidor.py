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

class LibroVentasConsumidor(BaseReport):
    report_name = 'libro_ventas_consumidor'
    report_title = 'Libro Ventas Consumidor'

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
            # 'representante': {
            #     'type': 'char',
            #     'string': 'Nombre Representante',
            #     'required': False,
            # },
            'contador': {
                'type': 'char',
                'string': 'Nombre Contador',
                'required': False,
            },
            # 'auditor': {
            #     'type': 'char',
            #     'string': 'Nombre Auditor',
            #     'required': False,
            # }
        }

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato personalizado similar a la imagen"""
        if not data:
            raise UserError("No hay datos para generar el Excel")
        
        # Obtener parámetros desde el contexto o parámetros pasados
        if params is None:
            params = {}
        
        company_id = params.get('company_id') or self.env.context.get('company_id', 1)
        month = params.get('month') or self.env.context.get('month', datetime.now().month)
        year = params.get('year') or self.env.context.get('year', datetime.now().year)
        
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
        
        month_name = month_names.get(month, 'ENERO')
        
        # Crear workbook y worksheet
        wb = Workbook()
        ws = wb.active
        ws.title = "Libro Ventas Consumidor"
        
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
        ws.merge_cells(f'A{current_row}:J{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = ', '.join(companias.mapped('name')).upper() or "NOMBRE DE LA EMPRESA"
        cell.font = title_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Subtítulo
        ws.merge_cells(f'A{current_row}:J{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = "LIBRO DE VENTAS A CONSUMIDORES Y EXPORTACIONES"
        cell.font = subtitle_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Información fiscal - extraer del partner_id de la compañía
        ws.merge_cells(f'A{current_row}:J{current_row}')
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
        ws.merge_cells(f'A{current_row}:J{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = f"{month_name} {year}"
        cell.font = subtitle_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Nota sobre moneda
        ws.merge_cells(f'A{current_row}:J{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = "VALORES EXPRESADOS EN DOLARES DE LOS ESTADOS UNIDOS"
        cell.font = normal_font
        cell.alignment = center_alignment
        current_row += 2  # Espacio adicional
        
        # Encabezados de la tabla con merge correcto
        header_row = current_row
        
        # Primera fila de encabezados principales
        # # (A)
        ws.merge_cells(f'A{header_row}:A{header_row + 2}')
        ws[f'A{header_row}'] = "#"
        
        # FECHA (B)
        ws.merge_cells(f'B{header_row}:B{header_row + 2}')
        ws[f'B{header_row}'] = "FECHA"
        
        # DOCUMENTOS EMITIDOS (C:D)
        ws.merge_cells(f'C{header_row}:D{header_row}')
        ws[f'C{header_row}'] = "DOCUMENTOS EMITIDOS"
        
        # VENTAS (E:I)
        ws.merge_cells(f'E{header_row}:I{header_row}')
        ws[f'E{header_row}'] = "VENTAS"
        
        # VENTAS TOTALES (J)
        ws.merge_cells(f'J{header_row}:J{header_row + 2}')
        ws[f'J{header_row}'] = "VENTAS TOTALES"
        
        # Aplicar estilos a primera fila
        for col in ['A', 'B', 'C', 'E', 'J']:
            cell = ws[f'{col}{header_row}']
            cell.font = header_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        header_row += 1
        
        # Segunda fila de encabezados
        # DEL (C)
        ws.merge_cells(f'C{header_row}:C{header_row + 1}')
        ws[f'C{header_row}'] = "DEL"
        
        # AL (D)
        ws.merge_cells(f'D{header_row}:D{header_row + 1}')
        ws[f'D{header_row}'] = "AL"
        
        # EXENTAS (E)
        ws.merge_cells(f'E{header_row}:E{header_row + 1}')
        ws[f'E{header_row}'] = "EXENTAS"
        
        # GRAVADAS (F:G)
        ws.merge_cells(f'F{header_row}:G{header_row}')
        ws[f'F{header_row}'] = "GRAVADAS"
        
        # VENTAS NO SUJETAS (H)
        ws.merge_cells(f'H{header_row}:H{header_row + 1}')
        ws[f'H{header_row}'] = "VENTAS NO SUJETAS"
        
        # RETENCIÓN (I)
        ws.merge_cells(f'I{header_row}:I{header_row + 1}')
        ws[f'I{header_row}'] = "RETENCIÓN"
        
        # Aplicar estilos a segunda fila
        for col in ['C', 'D', 'E', 'F', 'H', 'I']:
            cell = ws[f'{col}{header_row}']
            cell.font = header_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        header_row += 1
        
        # Tercera fila de encabezados para subcolumnas de GRAVADAS
        # LOCALES (F)
        ws[f'F{header_row}'] = "LOCALES"
        ws[f'F{header_row}'].font = header_font
        ws[f'F{header_row}'].alignment = center_alignment
        ws[f'F{header_row}'].border = thin_border
        
        # EXPORTACION (G)
        ws[f'G{header_row}'] = "EXPORTACION"
        ws[f'G{header_row}'].font = header_font
        ws[f'G{header_row}'].alignment = center_alignment
        ws[f'G{header_row}'].border = thin_border
        
        # Aplicar bordes a las celdas mergeadas que no tienen contenido en esta fila
        for col in ['A', 'B', 'C', 'D', 'E', 'H', 'I', 'J']:
            if ws[f'{col}{header_row}'].value is None:
                ws[f'{col}{header_row}'].border = thin_border
        
        current_row = header_row + 1
        
        # Variables para el resumen y totales por columna
        total_exentas = 0
        total_locales = 0
        total_exportacion = 0
        total_nosujeto = 0
        
        # Totales por columna para la fila de totales
        total_col_e = 0  # EXENTAS
        total_col_f = 0  # LOCALES
        total_col_g = 0  # EXPORTACION
        total_col_h = 0  # VENTAS NO SUJETAS
        total_col_i = 0  # RETENCIÓN
        total_col_j = 0  # VENTAS TOTALES
        
        # Agregar datos
        for i, row_data in enumerate(data, 1):
            # Calcular exportación total (suma de todos los tipos de exportación)
            exportacion_total = (
                float(row_data.get('gravadoexportacion', 0)) +
                float(row_data.get('exportacionfueracca', 0)) +
                float(row_data.get('exportacionservicios', 0)) +
                float(row_data.get('zonafranca', 0)) +
                float(row_data.get('ventaterceros', 0))
            )
            
            # Acumular totales para el resumen
            exento_row = float(row_data.get('exento', 0))
            local_row = float(row_data.get('gravadolocal', 0))
            nosujeto_row = float(row_data.get('nosujeto', 0))
            retencion_row = float(row_data.get('retencion', 0))
            total_row = float(row_data.get('total', 0))
            
            total_exentas += exento_row
            total_locales += local_row
            total_exportacion += exportacion_total
            total_nosujeto += nosujeto_row
            
            # Acumular totales por columna
            total_col_e += exento_row
            total_col_f += local_row
            total_col_g += exportacion_total
            total_col_h += nosujeto_row
            total_col_i += retencion_row
            total_col_j += total_row
            
            # Datos de la fila en el orden correcto: A-J
            row_values = [
                i,  # A - Número de fila
                row_data.get('fecha', ''),  # B - FECHA
                row_data.get('del', ''),  # C - DEL
                row_data.get('al', ''),  # D - AL
                exento_row,  # E - EXENTAS
                local_row,  # F - LOCALES
                exportacion_total,  # G - EXPORTACION
                nosujeto_row,  # H - VENTAS NO SUJETAS
                retencion_row,  # I - RETENCIÓN
                total_row  # J - VENTAS TOTALES
            ]
            
            # Escribir datos en las celdas
            for col_idx, value in enumerate(row_values, 1):
                cell = ws.cell(row=current_row, column=col_idx, value=value)
                cell.font = normal_font
                cell.border = thin_border
                
                # Alineación según tipo de dato
                if isinstance(value, (int, float)) and col_idx > 2:
                    cell.alignment = right_alignment
                    if col_idx > 4:  # Valores monetarios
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
            '',  # C - DEL (vacío)
            'TOTALES',  # D - Etiqueta TOTALES
            total_col_e,  # E - EXENTAS
            total_col_f,  # F - LOCALES
            total_col_g,  # G - EXPORTACION
            total_col_h,  # H - VENTAS NO SUJETAS
            total_col_i,  # I - RETENCIÓN
            total_col_j   # J - VENTAS TOTALES
        ]
        
        # Escribir fila de totales
        for col_idx, value in enumerate(total_row_values, 1):
            cell = ws.cell(row=current_row, column=col_idx, value=value)
            cell.font = total_font
            cell.border = thin_border
            
            # Alineación según tipo de dato
            if isinstance(value, (int, float)) and col_idx > 4:
                cell.alignment = right_alignment
                cell.number_format = '#,##0.00'
            elif col_idx == 4:
                cell.alignment = center_alignment
            else:
                cell.alignment = center_alignment
        
        current_row += 1
        
        # Agregar espacio antes del resumen (ajustado para incluir la fila de totales)
        current_row += 3
        
        # === TABLA DE RESUMEN - MOVIDA 1 COLUMNA A LA DERECHA (comienza en columna D) ===
        
        # Calcular valores del resumen
        total_gravadas = total_locales + total_exportacion
        netas_gravadas = total_gravadas / 1.13 if total_gravadas > 0 else 0
        debito_fiscal = total_gravadas - netas_gravadas
        exportaciones_0 = 0.00  # Valor por defecto
        total_resumen = total_exentas + netas_gravadas + debito_fiscal + exportaciones_0
        
        # Título del resumen - ahora en columnas D y E
        ws.merge_cells(f'D{current_row}:E{current_row}')
        cell = ws[f'D{current_row}']
        cell.value = "Resumen"
        cell.font = Font(bold=True, size=10)
        cell.alignment = left_alignment
        cell.border = thin_border
        
        # Celda vacía para completar la tabla
        ws[f'E{current_row}'].border = thin_border
        current_row += 1
        
        # Datos del resumen
        resumen_data = [
            ("Exentas", total_exentas),
            ("Netas Gravadas 13%", netas_gravadas),
            ("Débito Fiscal", debito_fiscal),
            ("Exportaciones 0%", exportaciones_0),
            ("Total", total_resumen)
        ]
        
        for concepto, valor in resumen_data:
            # Columna D - Concepto
            cell_d = ws[f'D{current_row}']
            cell_d.value = concepto
            cell_d.font = normal_font
            cell_d.alignment = left_alignment
            cell_d.border = thin_border
            
            # Columna E - Valor
            cell_e = ws[f'E{current_row}']
            cell_e.value = valor
            cell_e.font = normal_font
            cell_e.alignment = right_alignment
            cell_e.border = thin_border
            cell_e.number_format = '#,##0.00'
            
            # Si es la fila del total, ponerla en negrita
            if concepto == "Total":
                cell_d.font = Font(bold=True, size=9)
                cell_e.font = Font(bold=True, size=9)
            
            current_row += 1
        
        # === SECCIÓN DE FIRMAS ===
        current_row += 3  # Espacio antes de las firmas
    
        # Líneas de firma
        signature_row = current_row
    
        # Representante Legal (columna D)
        ws[f'D{signature_row}'] = "_" * 30
        ws[f'D{signature_row}'].alignment = Alignment(horizontal='center')
    
        # Contador (columna F)
        ws[f'F{signature_row}'] = "_" * 30
        ws[f'F{signature_row}'].alignment = Alignment(horizontal='center')
    
        # Auditor (columna H)
        # ws[f'H{signature_row}'] = "_" * 30
        # ws[f'H{signature_row}'].alignment = Alignment(horizontal='center')
    
        # Nombres debajo de las líneas
        names_row = signature_row + 1
    
        # representante = params.get('representante', 'Representante Legal')
        contador = params.get('contador', 'Contador')
        # auditor = params.get('auditor', 'Auditor')
    
        # ws[f'D{names_row}'] = representante
        # ws[f'D{names_row}'].alignment = Alignment(horizontal='center')
        # ws[f'D{names_row}'].font = Font(bold=True, size=9)
    
        ws[f'F{names_row}'] = contador
        ws[f'F{names_row}'].alignment = Alignment(horizontal='center')
        ws[f'F{names_row}'].font = Font(bold=True, size=9)
    
        # ws[f'H{names_row}'] = auditor
        # ws[f'H{names_row}'].alignment = Alignment(horizontal='center')
        # ws[f'H{names_row}'].font = Font(bold=True, size=9)
    
        # Títulos de los roles
        roles_row = names_row + 1
    
        # ws[f'D{roles_row}'] = "Representante Legal"
        # ws[f'D{roles_row}'].alignment = Alignment(horizontal='center')
        # ws[f'D{roles_row}'].font = normal_font
    
        ws[f'F{roles_row}'] = "Contador o Contribuyente"
        ws[f'F{roles_row}'].alignment = Alignment(horizontal='center')
        ws[f'F{roles_row}'].font = normal_font
    
        # ws[f'H{roles_row}'] = "Auditor"
        # ws[f'H{roles_row}'].alignment = Alignment(horizontal='center')
        # ws[f'H{roles_row}'].font = normal_font


        # Ajustar ancho de columnas según la nueva estructura
        column_widths = {
            'A': 18,   # #
            'B': 12,  # FECHA
            'C': 10,  # DEL
            'D': 10,  # AL
            'E': 12,  # EXENTAS
            'F': 12,  # LOCALES
            'G': 15,  # EXPORTACION
            'H': 18,  # VENTAS NO SUJETAS
            'I': 12,  # RETENCIÓN
            'J': 15   # VENTAS TOTALES
        }
        
        for col, width in column_widths.items():
            ws.column_dimensions[col].width = width
        
        # Guardar en BytesIO
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        return output.getvalue()
    
    def get_query(self, params):
        query = """
-- Facturas normales
SELECT 
    TO_CHAR(fd.fecha, 'DD/MM/YYYY') as fecha,
    '4' as clasedocumento,
    '01' as tipodocumento,
    'NA' as resolucion,
    'NA' as serie,
    'NA' as controlinternodel,
    'NA' as controlinternoal,
    fd.documentodel AS del,
    fd.documentoal AS al,
    COALESCE(fd.caja_id::text, '') AS caja,
    COALESCE(e.exento, 0.00) AS exento,
    0.00 AS exentonoproporcional,
    COALESCE(n.nosujeto, 0.00) AS nosujeto,
    COALESCE(g_l.gravado_local, 0.00) + COALESCE(r.retenido, 0.00) AS gravadolocal,
    COALESCE(g_e.gravado_exportacion, 0.00) + COALESCE(i_e.iva_exportacion, 0.00) AS gravadoexportacion,
    COALESCE(g_ca.gravado_exportacion_ca, 0.00) + COALESCE(i_ca.iva_exportacion_ca, 0.00) AS exportacionfueracca,
    COALESCE(g_se.gravado_exportacion_se, 0.00) + COALESCE(i_se.iva_exportacion_se, 0.00) AS exportacionservicios,
    COALESCE(g_zf.gravado_exportacion_zf, 0.00) + COALESCE(i_zf.iva_exportacion_zf, 0.00) AS zonafranca,
    COALESCE(t.tercero, 0.00) + COALESCE(i_t.iva_tercero, 0.00) AS ventaterceros,
    COALESCE(e.exento, 0.00) + COALESCE(n.nosujeto, 0.00) + COALESCE(g_l.gravado_local, 0.00) + 
    COALESCE(g_e.gravado_exportacion, 0.00) + COALESCE(i_e.iva_exportacion, 0.00) + 
    COALESCE(g_ca.gravado_exportacion_ca, 0.00) + COALESCE(g_se.gravado_exportacion_se, 0.00) + 
    COALESCE(g_zf.gravado_exportacion_zf, 0.00) + COALESCE(t.tercero, 0.00) + COALESCE(r.retenido, 0.00) AS total,
    '13' as tipo_operaciondte,
    '13' AS tipo_ingresodte,
    '2' as anexo
FROM (
    -- Subquery modificada para facturas normales
    SELECT 
        fech.fecha,
        fech.controld,
        fech.cod_generacion,
        fech.documentodel,
        fech.documentoal,
        fech.cantidad_dia,
        fech.caja_id,
        fech.estado
    FROM (
        SELECT 
            f.fecha,
            f.caja_id,
            f.estado, 
            MIN(CASE WHEN f.rn_id_asc = 1 THEN f.control ELSE NULL END) AS controld,
            MIN(CASE WHEN f.rn_id_asc = 1 THEN f.sello ELSE NULL END) AS cod_generacion,
            MIN(CASE WHEN f.rn_create_asc = 1 THEN f.uuid ELSE NULL END) AS documentodel,
            MIN(CASE WHEN f.rn_create_desc = 1 THEN f.uuid ELSE NULL END) AS documentoal,
            COUNT(*) AS cantidad_dia
        FROM (
            SELECT 
                CAST(am.invoice_date AS DATE) AS fecha,
                am.uuid,
                am.control,
                am.sello,
                am.caja_id,
                am.es_factura_devolucion,
                am.reversion_sello,
                am.state as estado,  
                ROW_NUMBER() OVER (PARTITION BY CAST(am.invoice_date AS DATE), am.caja_id ORDER BY am.create_date, am.id) AS rn_create_asc,
                ROW_NUMBER() OVER (PARTITION BY CAST(am.invoice_date AS DATE), am.caja_id ORDER BY am.create_date DESC, am.id DESC) AS rn_create_desc,
                ROW_NUMBER() OVER (PARTITION BY CAST(am.invoice_date AS DATE), am.caja_id ORDER BY am.id) AS rn_id_asc,
                COUNT(*) OVER (PARTITION BY am.invoice_date::date, am.caja_id) AS cantidad_dia,
                ofd.codigo
            FROM account_move am 
            INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
             WHERE EXTRACT(MONTH FROM am.invoice_date) = %(month)s
                AND EXTRACT(YEAR FROM am.invoice_date) = %(year)s
                AND am.company_id IN %(company_id)s
                AND am.state != 'cancel' 
                AND am.move_type = 'out_invoice' 
                AND am.uuid IS NOT null 
                AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
                AND (am.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
              --  AND (am.es_factura_devolucion = FALSE OR am.es_factura_devolucion IS NULL)
        ) f
        GROUP BY f.fecha, f.caja_id, f.estado
    ) fech
) fd
LEFT JOIN (
    SELECT 
        DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(ail.price_total), 0.00) AS gravado_local
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE EXISTS (
        SELECT 1 FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND ai.state = 'posted' 
    AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL) -- Solo facturas normales
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND NOT EXISTS (
        SELECT 1 FROM odoosv_fiscal_document doc 
        WHERE ai.tipo_documento_id = doc.id 
        AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
    )
    GROUP BY fecha, ai.caja_id
) g_l ON fd.fecha = g_l.fecha AND fd.caja_id = g_l.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'Exportacion'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) =%(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    GROUP BY fecha, ai.caja_id
) g_e ON fd.fecha = g_e.fecha AND fd.caja_id = g_e.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion_ca
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'ExportacionCA'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) g_ca ON fd.fecha = g_ca.fecha AND fd.caja_id = g_ca.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion_zf
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'ExportacionZF'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    GROUP BY fecha, ai.caja_id
) g_zf ON fd.fecha = g_zf.fecha AND fd.caja_id = g_zf.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion_se
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'ExportacionSE'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) g_se ON fd.fecha = g_se.fecha AND fd.caja_id = g_se.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS tercero
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'Factura Tercero'
  --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) t ON fd.fecha = t.fecha AND fd.caja_id = t.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(am.date, am.invoice_date)) AS fecha, 
        am.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN am.state = 'cancel' AND am.es_factura_devolucion = TRUE THEN ail.price_subtotal
                ELSE ail.price_subtotal
            END
        ), 0.00) AS exento
    FROM account_move_line ail
    INNER JOIN account_move am ON am.id = ail.move_id
    INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
    where NOT EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) IN ('iva', 'nosujeto', 'ccf', 'nogravada')
    )
    AND am.move_type = 'out_invoice'
    AND (
          (am.state = 'posted' AND (am.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (am.state = 'cancel' AND am.es_factura_devolucion = TRUE)
      )
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    -- AND (am.es_factura_devolucion = FALSE OR am.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(am.date, am.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(am.date, am.invoice_date)) =%(month)s 
    GROUP BY fecha, am.caja_id
) e ON fd.fecha = e.fecha AND fd.caja_id = e.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha, 
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_local
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    AND NOT EXISTS (
        SELECT 1 FROM odoosv_fiscal_document doc 
        WHERE ai.tipo_documento_id = doc.id 
        AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
    )
    GROUP BY fecha, ai.caja_id
) i_l ON fd.fecha = i_l.fecha AND fd.caja_id = i_l.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha, 
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'Exportacion'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
     -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) =%(month)s
    GROUP BY fecha, ai.caja_id
) i_e ON fd.fecha = i_e.fecha AND fd.caja_id = i_e.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion_ca
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'ExportacionCA'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    GROUP BY fecha, ai.caja_id
) i_ca ON fd.fecha = i_ca.fecha AND fd.caja_id = i_ca.caja_id
/* Unión con IVA exportación ZF */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion_zf
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'ExportacionZF'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    GROUP BY fecha, ai.caja_id
) i_zf ON fd.fecha = i_zf.fecha AND fd.caja_id = i_zf.caja_id
/* Unión con IVA exportación SE */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion_se
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'ExportacionSE'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) i_se ON fd.fecha = i_se.fecha AND fd.caja_id = i_se.caja_id
/* Unión con IVA tercero */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_tercero
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'Factura Tercero'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
     -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) i_t ON fd.fecha = i_t.fecha AND fd.caja_id = i_t.caja_id
/* Unión con IVA general */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    --AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) i ON fd.fecha = i.fecha AND fd.caja_id = i.caja_id
/* Unión con nosujeto */

LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
           ai.caja_id,
           COALESCE(SUM(
               CASE 
                   WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_subtotal
                   ELSE ail.price_subtotal
               END
           ), 0.00) AS nosujeto
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
          AND LOWER(atg.code) = 'nosujeto'
    )
    AND ai.move_type = 'out_invoice'
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    --AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND (
        (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
        OR 
        (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
    )
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) n ON fd.fecha = n.fecha AND fd.caja_id = n.caja_id


/* Unión con retenido */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.debit - ait.credit)
                ELSE (ait.debit - ait.credit)
            END
        ), 0.00) AS retenido
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE LOWER(atg.code) = 'retencion'
    AND ai.move_type = 'out_invoice'
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
      --AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s 
    GROUP BY fecha, ai.caja_id
) r ON fd.fecha = r.fecha AND fd.caja_id = r.caja_id
UNION ALL

-- DEVOLUCIONES INDIVIDUALES (sin agrupar)
SELECT 
    TO_CHAR(am.fecha_invalidacion, 'DD/MM/YYYY') as fecha,
    '4' as clasedocumento,
    '01' as tipodocumento,
    'NA' as resolucion,
    'NA' as serie,
    'NA' as controlinternodel,
    'NA' as controlinternoal,
    am.reversion_sello as documentodel,
    am.reversion_sello as documentoal,
    COALESCE(am.caja_id::text, '') AS caja,
    -COALESCE(am.exento, 0.00) AS exento,
    0.00 AS exentonoproporcional,
    -COALESCE(am.nosujeto, 0.00) AS nosujeto,
    -COALESCE(am.gravado_local, 0.00) AS gravadolocal,
    -COALESCE(am.gravado_exportacion, 0.00) AS gravadoexportacion,
    -COALESCE(am.gravado_exportacion_ca, 0.00) AS exportacionfueracca,
    -COALESCE(am.gravado_exportacion_se, 0.00) AS exportacionservicios,
    -COALESCE(am.gravado_exportacion_zf, 0.00) AS zonafranca,
    -COALESCE(am.tercero, 0.00) AS ventaterceros,
    -COALESCE(am.total_devolucion, 0.00) AS total,
    '13' as tipo_operaciondte,
    '13' AS tipo_ingresodte,
    '2' as anexo
FROM (
    SELECT 
        am.id,
        am.fecha_invalidacion,
        am.caja_id,
        am.reversion_sello,
        -- Exento
        (SELECT COALESCE(SUM(ail.price_subtotal), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND NOT EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id 
             AND LOWER(atg.code) IN ('iva', 'nosujeto', 'ccf', 'nogravada')
         )) as exento,
        -- No Sujeto
        (SELECT COALESCE(SUM(ail.price_subtotal), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id 
             AND LOWER(atg.code) = 'nosujeto'
         )) as nosujeto,
        -- Gravado Local (con IVA)
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )
         AND NOT EXISTS (
             SELECT 1 FROM odoosv_fiscal_document doc 
             WHERE am.tipo_documento_id = doc.id 
             AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
         )) as gravado_local,
        -- Exportación
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'Exportacion'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion,
        -- Exportación CA
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionCA'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_ca,
        -- Exportación SE
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionSE'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_se,
        -- Exportación ZF
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionZF'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_zf,
        -- Tercero
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'Factura Tercero'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as tercero,
        -- Total (amount_total ya incluye todo)
        am.amount_total as total_devolucion
    FROM account_move am
    INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
     WHERE EXTRACT(MONTH FROM am.fecha_invalidacion) = %(month)s
                AND EXTRACT(YEAR FROM am.fecha_invalidacion) = %(year)s
                AND am.company_id IN %(company_id)s
        AND am.state = 'cancel'
        AND am.es_factura_devolucion = TRUE
        AND am.move_type = 'out_invoice'
        AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
        -- Filtro de sello de invalidación de Hacienda desactivado (por si se necesita luego)
        -- AND am.reversion_sello IS NOT NULL
) am

ORDER BY caja, fecha;


"""
        return query
    
    def execute_query(self, params):
        self.validate_parameters(params)
        # Filtro DTE desactivado (por si se necesita luego): sin él, filtrar_dte = False
        # y las condiciones dte_estado = 'PROCESADO' de las consultas no restringen nada.
        # self._set_filtro_dte(params)
        params['filtrar_dte'] = False

        try:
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