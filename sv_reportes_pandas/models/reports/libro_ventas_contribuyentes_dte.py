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

class LibroVentasContribuyente(BaseReport):
    report_name = 'libro_ventas_contribuyentes_dte'
    report_title = 'Libro de Ventas a Contribuyentes'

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
            'representante': {
                'type': 'char',
                'string': 'Nombre Representante',
                'required': False,
            },
            'contador': {
                'type': 'char',
                'string': 'Nombre Contador',
                'required': False,
            },
            'auditor': {
                'type': 'char',
                'string': 'Nombre Auditor',
                'required': False,
            }
        }

    def _get_consumidor_data(self, params):
        """
        Obtiene los datos de ventas a consumidor final para la tabla resumen
        Convierte la consulta SQL a código Python
        """
        try:
            # Construir la consulta equivalente en Python usando el ORM de Odoo
            query = """
            SELECT 
                -- Ventas Exentas
                SUM(CASE 
                    WHEN NOT EXISTS (
                        SELECT 1 
                        FROM account_move_line_account_tax_rel ailt
                        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
                        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
                        WHERE ailt.account_move_line_id = aml.id 
                        AND LOWER(atg.code) IN ('iva', 'nosujeto', 'ccf', 'nogravada')
                    ) 
                    THEN aml.price_subtotal 
                    ELSE 0 
                END) AS total_exento,

                -- Ventas Gravadas (incluye IVA)
                SUM(CASE 
                    WHEN EXISTS (
                        SELECT 1 
                        FROM account_move_line_account_tax_rel ailt
                        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
                        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
                        WHERE ailt.account_move_line_id = aml.id 
                        AND LOWER(atg.code) = 'iva'
                    ) 
                    THEN aml.price_total 
                    ELSE 0 
                END) AS total_gravado,

                -- Retenciones
                SUM(CASE 
                    WHEN aml.tax_line_id IS NOT NULL 
                    AND EXISTS (
                        SELECT 1 
                        FROM account_tax atx
                        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
                        WHERE aml.tax_line_id = atx.id 
                        AND LOWER(atg.code) = 'retencion'
                    ) 
                    THEN aml.debit - aml.credit 
                    ELSE 0 
                END) AS total_retencion

            FROM account_move am
            INNER JOIN account_move_line aml ON am.id = aml.move_id
            INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
            WHERE EXTRACT(MONTH FROM am.invoice_date) = %(month)s
            AND EXTRACT(YEAR FROM am.invoice_date) = %(year)s
            AND am.company_id IN %(company_id)s
            AND am.state = 'posted'
            AND am.move_type = 'out_invoice'
            -- Filtro de código de generación desactivado (por si se necesita luego)
            -- AND am.uuid IS NOT NULL
            -- Por el código del documento (no por el nombre, que cada empresa puede cambiar),
            -- igual que la parte de contribuyentes usa 'ccf'
            AND LOWER(ofd.codigo) IN ('factura', 'ticket parqueo')
            AND (am.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
            """
            
            # Filtro DTE desactivado (por si se necesita luego): sin él, filtrar_dte = False
            # y las condiciones dte_estado = 'PROCESADO' de la consulta no restringen nada.
            # self._set_filtro_dte(params)
            params['filtrar_dte'] = False
            _logger.info("Ejecutando consulta de consumidor con params: %s", params)
            self.env.cr.execute(query, params)
            result = self.env.cr.fetchone()
            
            if result:
                total_exento, total_gravado, total_retencion = result
                # Convertir None a 0.0
                total_exento = float(total_exento or 0.0)
                total_gravado = float(total_gravado or 0.0)
                total_retencion = float(total_retencion or 0.0)
                
                _logger.info("Datos de consumidor obtenidos - Exento: %s, Gravado: %s, Retención: %s", 
                           total_exento, total_gravado, total_retencion)
                
                return {
                    'total_exento': total_exento,
                    'total_gravado': total_gravado,
                    'total_retencion': total_retencion
                }
            else:
                _logger.warning("No se encontraron datos de consumidor")
                return {
                    'total_exento': 0.0,
                    'total_gravado': 0.0,
                    'total_retencion': 0.0
                }
                
        except Exception as e:
            _logger.error("Error obteniendo datos de consumidor: %s", str(e))
            return {
                'total_exento': 0.0,
                'total_gravado': 0.0,
                'total_retencion': 0.0
            }

    def _calculate_consumidor_values(self, consumidor_data):
        """
        Calcula los valores que se mostrarán en la tabla resumen para consumidor
        según las reglas especificadas
        """
        total_exento_raw = consumidor_data['total_exento']
        total_gravado_raw = consumidor_data['total_gravado']
        total_retencion = consumidor_data['total_retencion']
        
        # Aplicar las reglas de cálculo
        exento = total_exento_raw  # Se muestra tal como viene
        gravado = total_gravado_raw / 1.13 if total_gravado_raw > 0 else 0.0  # Subtotal sin IVA
        debito = total_gravado_raw - gravado if total_gravado_raw > 0 else 0.0  # Solo el IVA
        retencion = total_retencion
        total = exento + gravado + debito - retencion
        
        _logger.info("Valores calculados para consumidor - Exento: %s, Gravado: %s, Débito: %s, Retención: %s, Total: %s",
                   exento, gravado, debito, retencion, total)
        
        return {
            'exento': round(exento, 2),
            'gravado': round(gravado, 2), 
            'debito': round(debito, 2),
            'retencion': round(retencion, 2),
            'total': round(total, 2)
        }

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato personalizado similar a la imagen"""
        if not data:
            raise UserError("No hay datos para generar el Excel")
        
        # Obtener parámetros desde el contexto o parámetros pasados
        if params is None:
            params = {}
        
        company_id = params['company_id'] if 'company_id' in params and params['company_id'] is not None else self.env.context.get('company_id', 1)
        company_id = ids_companias(company_id)  # la consulta de consumidor usa IN %(company_id)s
        month = params['month'] if 'month' in params and params['month'] is not None else self.env.context.get('month', datetime.now().month)
        year = params['year'] if 'year' in params and params['year'] is not None else self.env.context.get('year', datetime.now().year)
        
        # Obtener datos de consumidor
        consumidor_params = {
            'company_id': company_id,
            'month': month,
            'year': year
        }
        consumidor_data = self._get_consumidor_data(consumidor_params)
        consumidor_values = self._calculate_consumidor_values(consumidor_data)
        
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
        ws.title = "Libro Ventas Contribuyentes"
        
        # Configurar estilos
        title_font = Font(bold=True, size=12)
        subtitle_font = Font(bold=True, size=10)
        header_font = Font(bold=True, size=9)
        normal_font = Font(size=9)
        total_font = Font(bold=True, size=9, color='000000')  # Negrita y color negro
        summary_font = Font(bold=True, size=9)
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
        ws.merge_cells(f'A{current_row}:K{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = ', '.join(companias.mapped('name')).upper() or "NOMBRE DE LA EMPRESA"
        cell.font = title_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Subtítulo
        ws.merge_cells(f'A{current_row}:K{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = "LIBRO DE VENTAS A CONTRIBUYENTES"
        cell.font = subtitle_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Información fiscal - extraer del partner_id de la compañía
        ws.merge_cells(f'A{current_row}:K{current_row}')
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
        ws.merge_cells(f'A{current_row}:K{current_row}')
        cell = ws[f'A{current_row}']
        cell.value = f"{month_name} {year}"
        cell.font = subtitle_font
        cell.alignment = center_alignment
        current_row += 1
        
        # Nota sobre moneda
        ws.merge_cells(f'A{current_row}:K{current_row}')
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
        
        # CORR. POR TIPO DE DOCUMENTO (C)
        ws.merge_cells(f'C{header_row}:C{header_row + 2}')
        ws[f'C{header_row}'] = "CORR. POR TIPO DE DOCUMENTO"
        
        # CLIENTE (D)
        ws.merge_cells(f'D{header_row}:D{header_row + 2}')
        ws[f'D{header_row}'] = "CLIENTE"
        
        # NIT (E)
        ws.merge_cells(f'E{header_row}:E{header_row + 2}')
        ws[f'E{header_row}'] = "NIT"
        
        # N.R.C. (F)
        ws.merge_cells(f'F{header_row}:F{header_row + 2}')
        ws[f'F{header_row}'] = "N.R.C."
        
        # OPERACIONES DE VENTAS PROPIAS Y A CUENTA DE TERCEROS (G:I)
        ws.merge_cells(f'G{header_row}:L{header_row}')
        ws[f'G{header_row}'] = "OPERACIONES DE VENTAS PROPIAS Y A CUENTA DE TERCEROS"
        
        # RETENCIÓN (M)
        ws.merge_cells(f'M{header_row}:M{header_row + 2}')
        ws[f'M{header_row}'] = "RETENCIÓN"
        
        # PERCEPCIÓN (N)
        ws.merge_cells(f'N{header_row}:N{header_row + 2}')
        ws[f'N{header_row}'] = "PERCEPCIÓN"
        
        # TOTAL (O)
        ws.merge_cells(f'O{header_row}:O{header_row + 2}')
        ws[f'O{header_row}'] = "TOTAL"
        
        # Aplicar estilos a primera fila
        for col in ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'M', 'N', 'O']:
            cell = ws[f'{col}{header_row}']
            cell.font = header_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        header_row += 1
        
        # Segunda fila de encabezados
        # PROPIAS (G:I)
        ws.merge_cells(f'G{header_row}:I{header_row}')
        ws[f'G{header_row}'] = "PROPIAS"
        
        # A CUENTA DE TERCEROS (J:L)
        ws.merge_cells(f'J{header_row}:L{header_row}')
        ws[f'J{header_row}'] = "A CUENTA DE TERCEROS"
        
        # Aplicar estilos a segunda fila
        for col in ['G', 'J']:
            cell = ws[f'{col}{header_row}']
            cell.font = header_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        # Aplicar bordes a las celdas mergeadas que no tienen contenido en esta fila
        for col in ['A', 'B', 'C', 'D', 'E', 'F', 'H', 'I', 'K', 'L', 'M', 'N', 'O']:
            if ws[f'{col}{header_row}'].value is None:
                ws[f'{col}{header_row}'].border = thin_border
        
        header_row += 1
        
        # Tercera fila de encabezados para subcolumnas
        # PROPIAS: EXENTAS (G), GRAVADAS (H), DEBITO (I)
        ws[f'G{header_row}'] = "EXENTAS"
        ws[f'G{header_row}'].font = header_font
        ws[f'G{header_row}'].alignment = center_alignment
        ws[f'G{header_row}'].border = thin_border
        
        ws[f'H{header_row}'] = "GRAVADAS"
        ws[f'H{header_row}'].font = header_font
        ws[f'H{header_row}'].alignment = center_alignment
        ws[f'H{header_row}'].border = thin_border
        
        ws[f'I{header_row}'] = "DEBITO"
        ws[f'I{header_row}'].font = header_font
        ws[f'I{header_row}'].alignment = center_alignment
        ws[f'I{header_row}'].border = thin_border
        
        # A CUENTA DE TERCEROS: EXENTAS (J), GRAVADAS (K), DEBITO (L)
        ws[f'J{header_row}'] = "EXENTAS"
        ws[f'J{header_row}'].font = header_font
        ws[f'J{header_row}'].alignment = center_alignment
        ws[f'J{header_row}'].border = thin_border
        
        ws[f'K{header_row}'] = "GRAVADAS"
        ws[f'K{header_row}'].font = header_font
        ws[f'K{header_row}'].alignment = center_alignment
        ws[f'K{header_row}'].border = thin_border
        
        ws[f'L{header_row}'] = "DEBITO"
        ws[f'L{header_row}'].font = header_font
        ws[f'L{header_row}'].alignment = center_alignment
        ws[f'L{header_row}'].border = thin_border
        
        # Aplicar bordes a las celdas mergeadas que no tienen contenido en esta fila
        for col in ['A', 'B', 'C', 'D', 'E', 'F', 'M', 'N', 'O']:
            if ws[f'{col}{header_row}'].value is None:
                ws[f'{col}{header_row}'].border = thin_border
        
        current_row = header_row + 1
        
        # Variables para el resumen y totales por columna
        total_exento = 0
        total_gravado = 0
        total_iva = 0
        total_retenido = 0
        total_percibido = 0
        
        # Totales por columna para la fila de totales
        total_col_g = 0  # PROPIAS EXENTAS
        total_col_h = 0  # PROPIAS GRAVADAS
        total_col_i = 0  # PROPIAS DEBITO
        total_col_j = 0  # TERCEROS EXENTAS
        total_col_k = 0  # TERCEROS GRAVADAS
        total_col_l = 0  # TERCEROS DEBITO
        total_col_m = 0  # RETENCIÓN
        total_col_n = 0  # PERCEPCIÓN
        total_col_o = 0  # TOTAL
        
        # Agregar datos
        for i, row_data in enumerate(data, 1):
            # Calcular total
            exento_val = float(row_data.get('exento', 0))
            gravado_val = float(row_data.get('gravado', 0))
            iva_val = float(row_data.get('iva', 0))
            retenido_val = float(row_data.get('retenido', 0))
            percibido_val = float(row_data.get('percibido', 0))
            
            # La retención la descuenta el cliente; la percepción se le cobra encima
            total = exento_val + gravado_val + iva_val - retenido_val + percibido_val
            
            # Sumar para el resumen
            total_exento += exento_val
            total_gravado += gravado_val
            total_iva += iva_val
            total_retenido += retenido_val
            total_percibido += percibido_val
            
            # Valores para las columnas de terceros (por defecto 0.00)
            val_j = 0.00
            val_k = 0.00
            val_l = 0.00
            
            # Acumular totales por columna
            total_col_g += exento_val
            total_col_h += gravado_val
            total_col_i += iva_val
            total_col_j += val_j
            total_col_k += val_k
            total_col_l += val_l
            total_col_m += retenido_val
            total_col_n += percibido_val
            total_col_o += total
            
            # Datos de la fila en el orden correcto: A-O
            row_values = [
                i,  # A - Número de fila
                row_data.get('fecha', ''),  # B - FECHA
                row_data.get('factura', ''),  # C - CORR. POR TIPO DE DOCUMENTO
                row_data.get('cliente', ''),  # D - CLIENTE
                row_data.get('nit', ''),  # E - NIT
                row_data.get('nrc', ''),  # F - N.R.C.
                exento_val,  # G - PROPIAS EXENTAS
                gravado_val,  # H - PROPIAS GRAVADAS
                iva_val,  # I - PROPIAS DEBITO
                val_j,  # J - TERCEROS EXENTAS
                val_k,  # K - TERCEROS GRAVADAS
                val_l,  # L - TERCEROS DEBITO
                retenido_val,  # M - RETENCIÓN
                percibido_val,  # N - PERCEPCIÓN
                total  # O - TOTAL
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
            '',  # C - CORR. POR TIPO DE DOCUMENTO (vacío)
            '',  # D - CLIENTE (vacío)
            '',  # E - NIT (vacío)
            'TOTALES',  # F - Etiqueta TOTALES
            total_col_g,  # G - PROPIAS EXENTAS
            total_col_h,  # H - PROPIAS GRAVADAS
            total_col_i,  # I - PROPIAS DEBITO
            total_col_j,  # J - TERCEROS EXENTAS
            total_col_k,  # K - TERCEROS GRAVADAS
            total_col_l,  # L - TERCEROS DEBITO
            total_col_m,  # M - RETENCIÓN
            total_col_n,  # N - PERCEPCIÓN
            total_col_o   # O - TOTAL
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
        
        # Agregar 4 filas de espacio antes del resumen (incluye la fila entre totales y resumen)
        current_row += 4
        
        # TABLA RESUMEN - Posicionar en columna D
        summary_start_col = 4  # Columna D (4 en índice 1-based)
        summary_row = current_row
        
        # Encabezado del resumen
        ws.merge_cells(f'D{summary_row}:I{summary_row}')
        cell = ws[f'D{summary_row}']
        cell.value = "RESUMEN DE OPERACIONES"
        cell.font = summary_font
        cell.alignment = center_alignment
        summary_row += 1
        
        # Encabezados de las columnas del resumen
        summary_headers = ["", "EXENTO", "GRAVADO", "DEBITO", "RETENCION", "PERCEPCION", "TOTAL"]
        for col_idx, header in enumerate(summary_headers):
            col_letter = get_column_letter(summary_start_col - 1 + col_idx)  # C, D, E, F, G, H, I
            cell = ws[f'{col_letter}{summary_row}']
            cell.value = header
            cell.font = summary_font
            cell.alignment = center_alignment
            cell.border = thin_border
        
        summary_row += 1
        
        # Datos del resumen - INCLUYENDO LOS DATOS DE CONSUMIDOR
        summary_data = [
            ("CONTRIBUYENTES", total_exento, total_gravado, total_iva, total_retenido, total_percibido, total_exento + total_gravado + total_iva - total_retenido + total_percibido),
            # La percepción solo va en créditos fiscales: consumidor final en 0
            ("CONSUMIDOR", consumidor_values['exento'], consumidor_values['gravado'], consumidor_values['debito'], consumidor_values['retencion'], 0.00, consumidor_values['total']),
            ("EXPORTACION", 0.00, 0.00, 0.00, 0.00, 0.00, 0.00),  # Fila vacía
        ]
        
        # Variables para totales generales
        total_general_exento = total_exento + consumidor_values['exento']
        total_general_gravado = total_gravado + consumidor_values['gravado']
        total_general_debito = total_iva + consumidor_values['debito']
        total_general_retencion = total_retenido + consumidor_values['retencion']
        total_general_percepcion = total_percibido
        total_general_total = total_general_exento + total_general_gravado + total_general_debito - total_general_retencion + total_general_percepcion
        
        for row_name, exento, gravado, debito, retencion, percepcion, total_row in summary_data:
            # Nombre de la fila
            col_letter = get_column_letter(summary_start_col - 1)  # Columna C
            cell = ws[f'{col_letter}{summary_row}']
            cell.value = row_name
            cell.font = summary_font
            cell.alignment = left_alignment
            cell.border = thin_border
            
            # Valores
            values = [exento, gravado, debito, retencion, percepcion, total_row]
            for col_idx, value in enumerate(values):
                col_letter = get_column_letter(summary_start_col + col_idx)  # D, E, F, G, H, I
                cell = ws[f'{col_letter}{summary_row}']
                cell.value = value
                cell.font = summary_font
                cell.alignment = right_alignment
                cell.border = thin_border
                cell.number_format = '#,##0.00'
            
            summary_row += 1
        
        # Fila de TOTALES GENERALES
        col_letter = get_column_letter(summary_start_col - 1)  # Columna C
        cell = ws[f'{col_letter}{summary_row}']
        cell.value = "TOTALES"
        cell.font = summary_font
        cell.alignment = left_alignment
        cell.border = thin_border
        
        # Totales generales
        totales_values = [total_general_exento, total_general_gravado, total_general_debito, total_general_retencion, total_general_percepcion, total_general_total]
        for col_idx, value in enumerate(totales_values):
            col_letter = get_column_letter(summary_start_col + col_idx)  # D, E, F, G, H, I
            cell = ws[f'{col_letter}{summary_row}']
            cell.value = value
            cell.font = summary_font
            cell.alignment = right_alignment
            cell.border = thin_border
            cell.number_format = '#,##0.00'
        
        summary_row += 1
        
        # Agregar espacio antes de las firmas
        summary_row += 3
        
        # Agregar sección de firmas
        self._add_signature_section(ws, summary_row, params)
        
        # Ajustar ancho de columnas según la nueva estructura
        column_widths = {
            'A': 5,   # #
            'B': 12,  # FECHA
            'C': 15,  # CORR. POR TIPO DE DOCUMENTO
            'D': 25,  # CLIENTE
            'E': 15,  # NIT
            'F': 12,  # N.R.C.
            'G': 12,  # PROPIAS EXENTAS
            'H': 12,  # PROPIAS GRAVADAS
            'I': 12,  # PROPIAS DEBITO
            'J': 18,  # TERCEROS EXENTAS / RESUMEN NOMBRE
            'K': 12,  # TERCEROS GRAVADAS / EXENTO
            'L': 12,  # TERCEROS DEBITO / GRAVADO
            'M': 12,  # RETENCIÓN / DEBITO
            'N': 12,  # PERCEPCIÓN
            'O': 15   # TOTAL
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
        
        # Representante Legal (columnas B-D)
        # worksheet.merge_cells(f'B{signature_row}:D{signature_row}')
        # cell = worksheet[f'B{signature_row}']
        # cell.value = "_" * 30
        # cell.alignment = Alignment(horizontal='center')
        
        # Contador (columnas F-H)
        worksheet.merge_cells(f'F{signature_row}:H{signature_row}')
        cell = worksheet[f'F{signature_row}']
        cell.value = "_" * 30
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor (columnas J-L)
        # worksheet.merge_cells(f'J{signature_row}:L{signature_row}')
        # cell = worksheet[f'J{signature_row}']
        # cell.value = "_" * 30
        # cell.alignment = Alignment(horizontal='center')
        
        # Nombres debajo de las líneas
        names_row = signature_row + 1
        
        # representante = params.get('representante', 'Representante Legal')
        contador = params.get('contador', 'Contador')
        # auditor = params.get('auditor', 'Auditor')
        
        # worksheet.merge_cells(f'B{names_row}:D{names_row}')
        # cell = worksheet[f'B{names_row}']
        # cell.value = representante
        # cell.alignment = Alignment(horizontal='center')
        # cell.font = Font(size=9)
        
        worksheet.merge_cells(f'F{names_row}:H{names_row}')
        cell = worksheet[f'F{names_row}']
        cell.value = contador
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(size=9)
        
        # worksheet.merge_cells(f'J{names_row}:L{names_row}')
        # cell = worksheet[f'J{names_row}']
        # cell.value = auditor
        # cell.alignment = Alignment(horizontal='center')
        # cell.font = Font(size=9)
        
        # Títulos de los roles
        roles_row = names_row + 1
        
        # worksheet.merge_cells(f'B{roles_row}:D{roles_row}')
        # cell = worksheet[f'B{roles_row}']
        # cell.value = "Representante Legal"
        # cell.alignment = Alignment(horizontal='center')
        # cell.font = Font(bold=True, size=9)
        
        worksheet.merge_cells(f'F{roles_row}:H{roles_row}')
        cell = worksheet[f'F{roles_row}']
        cell.value = "Contador o Contribuyente"
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(bold=True, size=9)
        
        # worksheet.merge_cells(f'J{roles_row}:L{roles_row}')
        # cell = worksheet[f'J{roles_row}']
        # cell.value = "Auditor"
        # cell.alignment = Alignment(horizontal='center')
        # cell.font = Font(bold=True, size=9)
    
    def get_query(self, params):
        query = """
select * from(
select COALESCE(ai.date,ai.invoice_date) as fecha
        ,ai.uuid as factura
        ,ai.caja_id as idcaja,
        CASE 
            WHEN ai.facturar_empresa = TRUE THEN rc.name 
            ELSE rp.name 
        END AS cliente,

        CASE 
            WHEN ai.facturar_empresa = TRUE THEN REPLACE(rc.nrc, '-', '')
            ELSE REPLACE(rp.nrc, '-', '')
        END AS NRC,
        
        CASE 
            WHEN ai.facturar_empresa = TRUE THEN REPLACE(rc.nit, '-', '')
            ELSE REPLACE(rp.nit, '-', '')
        END AS NIT
        ,ai.state as estado
        ,/*Calculando el gravado (todo lo que tiene un impuesto aplicado de iva)*/
     (select coalesce(sum(ail.price_subtotal),0.00) 
      from account_move_line ail
      where ail.move_id=ai.id
          --and ail.exclude_from_invoice_tab=False 
              and exists(select ailt.account_tax_id 
                                        from account_move_line_account_tax_rel ailt
                                        inner join account_tax atx on ailt.account_tax_id=atx.id
                                        inner join account_tax_group atg on atx.tax_group_id=atg.id
                                 where ailt.account_move_line_id=ail.id and lower(atg.code)='iva')
      )*(case when ai.move_type='out_refund' then -1 else 1 end) * 1 as Gravado,
      /*Calculando el excento que no tiene iva*/
     (Select coalesce(sum(ail.price_subtotal),0.00)
      from account_move_line ail
      where ail.move_id=ai.id
          --and ail.exclude_from_invoice_tab=False 
              and not exists(select ailt.account_tax_id 
                                                 from account_move_line_account_tax_rel ailt
                                             inner join account_tax atx on ailt.account_tax_id=atx.id
                                             inner join account_tax_group atg on atx.tax_group_id=atg.id
                                     where ailt.account_move_line_id=ail.id and lower(atg.code) IN ('iva','nosujeto'))            
      )*(case when ai.move_type='out_refund' then -1 else 1 end) * 1 as Exento
      ,/*Calculando el gravado (todo lo que tiene un impuesto aplicado de iva)*/
     (select coalesce(sum(ail.price_subtotal),0.00) 
      from account_move_line ail
      where ail.move_id=ai.id
          --and ail.exclude_from_invoice_tab=False 
              and exists(select ailt.account_tax_id 
                                        from account_move_line_account_tax_rel ailt
                                        inner join account_tax atx on ailt.account_tax_id=atx.id
                                        inner join account_tax_group atg on atx.tax_group_id=atg.id
                                 where ailt.account_move_line_id=ail.id and lower(atg.code)='nosujeto')
      )*(case when ai.move_type='out_refund' then -1 else 1 end) * 1 as NoSujeto
      ,/*Calculando el iva*/
      (Select coalesce(sum(ait.credit-ait.debit),0.00)
       from account_move_line ait 
               inner join account_tax atx on ait.tax_line_id=atx.id
               inner join account_tax_group atg on atx.tax_group_id=atg.id
       where ait.move_id=ai.id
               and lower(atg.code)='iva'
       ) as Iva
           ,/*Calculando el retenido*/
      (Select coalesce(sum(ait.debit-ait.credit),0.00)
       from account_move_line ait 
               inner join account_tax atx on ait.tax_line_id=atx.id
               inner join account_tax_group atg on atx.tax_group_id=atg.id
       where ait.move_id=ai.id
               and lower(atg.code)='retencion'
       ) as Retenido
            ,/*Calculando el percibido*/
      (Select coalesce(sum(ait.credit-ait.debit),0.00)
       from account_move_line ait 
               inner join account_tax atx on ait.tax_line_id=atx.id
               inner join account_tax_group atg on atx.tax_group_id=atg.id
       where ait.move_id=ai.id
               and lower(atg.code)='percepcion'
       ) as Percibido
       
from account_move ai
        inner join res_partner rp on ai.partner_id=rp.id
        LEFT JOIN res_partner rc ON rp.parent_id = rc.id
        inner join odoosv_fiscal_document doc on ai.tipo_documento_id=doc.id
        inner join odoosv_caja oc on ai.caja_id = oc.id 
where ai.company_id IN %(company_id)s
        and date_part('year',COALESCE(ai.date,ai.invoice_date))=  %(year)s 
        and date_part('month',COALESCE(ai.date,ai.invoice_date))=  %(month)s
        /*and ((ai.move_type='out_invoice') or (ai.move_type='out_refund'))*/
        and ai.move_type in ('out_invoice','out_refund')
        and (lower(doc.codigo)='ccf' or (ai.move_type='out_refund' and ai.fe_codigo='05'))
        and ai.state in ('posted')
        and (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
        -- Filtro de sello de Hacienda desactivado (por si se necesita luego)
        -- and ai.sello IS NOT NULL
        -- and ai.sello <> ''

union 

select COALESCE(ai.date,ai.invoice_date) as fecha
        ,ai.doc_numero as factura
        ,ai.caja_id as idcaja
        ,'Anulado' as cliente
        ,rp.nrc as NRC
        ,rp.nit as nit
        ,ai.state as estado
        ,0.0 as Gravado
        ,0.0 as Exento
        ,0.0 as NoSujeto
    ,0.0 as Iva
        ,0.0 as Retenido
        ,0.0 as Percibido        
from account_move ai
        inner join res_partner rp on ai.partner_id=rp.id
        inner join odoosv_fiscal_document doc on ai.tipo_documento_id=doc.id
        inner join odoosv_caja oc on ai.caja_id = oc.id 
where ai.company_id IN %(company_id)s
        and date_part('year',COALESCE(ai.date,ai.invoice_date))=  %(year)s 
        and date_part('month',COALESCE(ai.date,ai.invoice_date))=  %(month)s
        /*and ((ai.move_type='out_invoice') or (ai.move_type='out_refund'))*/
        and ai.move_type in ('out_invoice','out_refund')
        and (lower(doc.codigo)='ccf' or (ai.move_type='out_refund' and ai.fe_codigo='05'))
        and ai.state in ('cancel')
        and ai.dte_estado = 'INVALIDADO'
        and ((ai.nofiscal is not null and ai.nofiscal = False)or (ai.nofiscal is null))
)S
order by s.idcaja, s.fecha, s.factura
"""
        return query
    
    def execute_query(self, params):
        self.validate_parameters(params)
        # Filtro DTE desactivado (por si se necesita luego): sin él, filtrar_dte = False
        # y las condiciones dte_estado = 'PROCESADO' de la consulta no restringen nada.
        # self._set_filtro_dte(params)
        params['filtrar_dte'] = False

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