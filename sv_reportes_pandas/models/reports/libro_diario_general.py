# models/reports/libro_diario_general.py

from .base_report import BaseReport, excel_streaming, ids_companias, nombre_companias, raiz_companias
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

class LibroDiarioGeneral(BaseReport):
    report_name = 'libro_diario_general'
    report_title = 'Libro Diario'
    
    @property
    def parameters(self):
        return {
            'date_from': {
                'type': 'date',
                'string': 'Fecha Inicio',
                'required': True,
            },
            'date_to': {
                'type': 'date', 
                'string': 'Fecha Fin',
                'required': True,
            },
            'company_id': {
                'type': 'many2one',
                'string': 'Compañía',
                'required': True,
                'relation': 'res.company',
                'domain': [],
            },
            'move_status': {
                'type': 'selection',
                'string': 'Estado de Asientos',
                'selection': [
                    ('posted', 'Solo Confirmados'),
                    ('all', 'Todos los Estados')
                ],
                'default': 'posted',
                'required': True,
            },
        }

    def get_query(self, params):
        """Consulta para obtener movimientos agrupados por día"""
        
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"
            
        query = f"""
        SELECT
            am.date,
            am.id as move_id,
            am.name as asiento_name,
            am.ref as referencia,
            aj.name as diario,
            aa.code_store->>%(root_company_id)s as cuenta_code,
            aa.name as cuenta_name,
            aml.name as concepto,
            sum(aml.debit) as debit,
            sum(aml.credit) as credit
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aa.id = aml.account_id
        INNER JOIN account_journal aj ON aj.id = am.journal_id
        WHERE am.date >= %(date_from)s
          AND am.date <= %(date_to)s
          AND am.company_id IN %(company_id)s
          {move_status_condition}
        GROUP BY am.date, am.name, am.ref, aj.name, aa.code_store->>%(root_company_id)s, aa.name, aml.name, am.id
        ORDER BY am.date, am.id, aa.code_store->>%(root_company_id)s
        """
        
        return query

    def execute_query(self, params):
        """Ejecuta la consulta y procesa los datos agrupados por día"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Libro Diario General query")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # code_store es JSONB con llave = id de la compañía raíz (root_id)
            params['root_company_id'] = raiz_companias(self.env, company_id)
            
            # Convertir fechas si son strings
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            
            if isinstance(date_from, str):
                date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
                params['date_from'] = date_from
                
            if isinstance(date_to, str):
                date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
                params['date_to'] = date_to
            
            # Obtener movimientos
            query = self.get_query(params)
            _logger.info("Getting movements...")
            self.env.cr.execute(query, params)
            movements_data = self.env.cr.dictfetchall()
            _logger.info(f"Found {len(movements_data)} movements")
            
            if not movements_data:
                _logger.warning("No se encontraron movimientos")
                return []
            
            # Procesar y agrupar datos por día
            processed_data = self._group_movements_by_day(movements_data)
            
            return processed_data
            
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _group_movements_by_day(self, movements_data):
        """Agrupa los movimientos por día y calcula totales"""
        try:
            _logger.info("Grouping movements by day")
            
            processed_data = []
            current_date = None
            day_debe_total = 0
            day_haber_total = 0
            
            for movement in movements_data:
                mov_date = movement.get('date')
                mov_debe = float(movement.get('debit', 0) or 0)
                mov_haber = float(movement.get('credit', 0) or 0)
                
                # Si cambia el día, agregar total del día anterior
                if current_date is not None and mov_date != current_date:
                    # Agregar línea de total del día
                    total_data = {
                        'tipo_fila': 'total_dia',
                        'date': current_date,
                        'concepto': f'TOTAL DEL DÍA',
                        'referencia': '',
                        'asiento_name': '',
                        'cuenta_code': '',
                        'cuenta_name': '',
                        'debe': day_debe_total,
                        'haber': day_haber_total
                    }
                    processed_data.append(total_data)
                    
                    # Resetear totales
                    day_debe_total = 0
                    day_haber_total = 0
                
                # Si es un nuevo día, agregar encabezado "Partida del [fecha]"
                if mov_date != current_date:
                    header_data = {
                        'tipo_fila': 'header_dia',
                        'date': mov_date,
                        'concepto': '',
                        'referencia': '',
                        'asiento_name': '',
                        'cuenta_code': '',
                        'cuenta_name': '',
                        'debe': 0,
                        'haber': 0
                    }
                    processed_data.append(header_data)
                
                # Actualizar fecha actual
                current_date = mov_date
                
                # Agregar movimiento
                movement_data = {
                    'tipo_fila': 'movimiento',
                    'date': mov_date,
                    'move_id': movement.get('move_id'),
                    'diario': movement.get('diario', ''),
                    'asiento_name': movement.get('asiento_name', ''),
                    'referencia': movement.get('referencia', ''),
                    'cuenta_code': movement.get('cuenta_code', ''),
                    'cuenta_name': movement.get('cuenta_name', ''),
                    'concepto': movement.get('concepto', ''),
                    'debe': mov_debe,
                    'haber': mov_haber
                }
                processed_data.append(movement_data)
                
                # Acumular totales del día
                day_debe_total += mov_debe
                day_haber_total += mov_haber
            
            # Agregar total del último día
            if current_date is not None:
                total_data = {
                    'tipo_fila': 'total_dia',
                    'date': current_date,
                    'concepto': f'TOTAL DEL DÍA',
                    'referencia': '',
                    'asiento_name': '',
                    'cuenta_code': '',
                    'cuenta_name': '',
                    'debe': day_debe_total,
                    'haber': day_haber_total
                }
                processed_data.append(total_data)
            
            _logger.info(f"Processed data has {len(processed_data)} total rows")
            return processed_data
            
        except Exception as e:
            _logger.error(f"Error grouping movements: {str(e)}", exc_info=True)
            raise UserError(f"Error agrupando movimientos: {str(e)}")

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato del libro diario general"""
        
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Excel en streaming: las filas no quedan en memoria
            return excel_streaming(
                "Libro Diario",
                lambda ws: self._create_libro_diario(ws, data, params or {}))
            
        except Exception as e:
            _logger.error(f"Error generating Excel: {str(e)}", exc_info=True)
            raise UserError(f"Error al generar el archivo Excel: {str(e)}")

    def _format_date_spanish(self, date_obj):
        """Convierte fecha a formato español"""
        if not date_obj:
            return ""
            
        if isinstance(date_obj, str):
            try:
                from datetime import datetime
                date_obj = datetime.strptime(date_obj, '%Y-%m-%d').date()
            except:
                return str(date_obj)
        
        meses = {
            1: 'enero', 2: 'febrero', 3: 'marzo', 4: 'abril',
            5: 'mayo', 6: 'junio', 7: 'julio', 8: 'agosto',
            9: 'septiembre', 10: 'octubre', 11: 'noviembre', 12: 'diciembre'
        }
        
        day = date_obj.day
        month = meses.get(date_obj.month, date_obj.month)
        year = date_obj.year
        
        return f"{day} de {month} de {year}"

    def _create_libro_diario(self, worksheet, data, params):
        """Crea el libro diario con formato detallado"""
    
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        info_font = Font(size=10, italic=True)
        header_font = Font(bold=True, size=10)
        header_dia_font = Font(bold=True, size=11, color='000080')
        detail_font = Font(size=9)
        total_font = Font(bold=True, size=10)
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'), 
                        top=Side(style='thin'), bottom=Side(style='thin'))

        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 16  # Código / Fecha
        worksheet.column_dimensions['B'].width = 55  # Descripción / Número
        worksheet.column_dimensions['C'].width = 14  # Cheque / Tp
        worksheet.column_dimensions['D'].width = 15  # Debe
        worksheet.column_dimensions['E'].width = 15  # Haber
    
        # Congelar paneles (título del reporte)
        worksheet.freeze_panes = 'A5'

    
        # Obtener información de la empresa
        company_name = "Empresa"
        if params.get('company_id'):
            try:
                company_name = nombre_companias(self.env, params['company_id'])
            except:
                pass
    
        # Encabezado - Nombre de la empresa
        worksheet.merge_cells('A1:E1')
        cell = worksheet['A1']
        cell.value = company_name
        cell.font = title_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
    
        # Título del reporte con fechas
        date_from = params.get('date_from', '')
        date_to = params.get('date_to', '')
    
        try:
            date_from_str = self._format_date_spanish(date_from)
            date_to_str = self._format_date_spanish(date_to)
            report_title = f"Libro Diario General del {date_from_str} al {date_to_str}"
        except:
            report_title = f"Libro Diario General del {date_from} al {date_to}"
        
        worksheet.merge_cells('A2:E2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
    
        # Texto adicional - VALORES EXPRESADOS EN DÓLARES DE LOS ESTADOS UNIDOS
        worksheet.merge_cells('A3:E3')
        cell = worksheet['A3']
        cell.value = "VALORES EXPRESADOS EN DÓLARES DE LOS ESTADOS UNIDOS"
        cell.font = info_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
    
        # Línea vacía
        current_row = 5
    
        # Formato del libro diario oficial: por cada partida un encabezado con
        # Fecha / Número / Tp (diario) y las columnas Código, Descripción,
        # Cheque, Debe y Haber.
        partida_font = Font(bold=True, italic=True, size=9)
        concepto_font = Font(size=8, italic=True)
        borde_sup = Border(top=Side(style='thin'))
        borde_inf = Border(bottom=Side(style='thin'))
        columnas = ['Código', 'Descripción', 'Cheque', 'Debe', 'Haber']
    
        # Número de cheque de los pagos (si está instalado account_check_printing)
        cheque_por_asiento = {}
        move_ids = list({r.get('move_id') for r in data if r.get('move_id')})
        Payment = self.env['account.payment']
        if move_ids and 'check_number' in Payment._fields:
            for pago in Payment.search_read(
                    [('move_id', 'in', move_ids), ('check_number', '!=', False)],
                    ['move_id', 'check_number']):
                cheque_por_asiento[pago['move_id'][0]] = pago['check_number']
    
        def texto(valor):
            if isinstance(valor, dict):
                return valor.get('es_ES') or valor.get('en_US') or next(iter(valor.values()), '')
            return valor or ''
    
        # Variables para acumular totales generales
        total_general_debe = 0
        total_general_haber = 0
        partida_actual = None
    
        # Escribir datos
        for row_data in data:
            tipo_fila = row_data.get('tipo_fila', 'movimiento')
        
            if tipo_fila == 'header_dia':
                # La fecha va en el encabezado de cada partida
                continue
        
            if tipo_fila == 'total_dia':
                # Fila de totales del día
                cell = worksheet.cell(row=current_row, column=2,
                                      value=row_data.get('concepto', 'TOTAL DEL DÍA'))
                cell.font = total_font
                for col, valor in ((4, row_data.get('debe')), (5, row_data.get('haber'))):
                    cell = worksheet.cell(row=current_row, column=col, value=float(valor or 0))
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                    cell.border = borde_sup
                current_row += 2
                partida_actual = None
                continue
        
            # Encabezado de la partida (cuando cambia el asiento)
            partida = row_data.get('move_id') or row_data.get('asiento_name')
            if partida != partida_actual:
                partida_actual = partida
                fecha = row_data.get('date')
                fecha_txt = fecha.strftime('%d/%m/%Y') if hasattr(fecha, 'strftime') else (fecha or '')
                worksheet.cell(row=current_row, column=1, value=f"Fecha:  {fecha_txt}")
                worksheet.cell(row=current_row, column=2,
                               value=f"Número:  {row_data.get('asiento_name') or ''}")
                worksheet.merge_cells(start_row=current_row, start_column=3,
                                      end_row=current_row, end_column=5)
                worksheet.cell(row=current_row, column=3,
                               value=f"Tp:  {texto(row_data.get('diario'))}")
                for col in range(1, 6):
                    cell = worksheet.cell(row=current_row, column=col)
                    cell.font = partida_font
                    cell.border = borde_sup
                current_row += 1
                for col, header in enumerate(columnas, 1):
                    cell = worksheet.cell(row=current_row, column=col, value=header)
                    cell.font = partida_font
                    cell.border = borde_inf
                    if col >= 4:
                        cell.alignment = Alignment(horizontal='right')
                current_row += 1
        
            # Línea de la partida: Código | Descripción (cuenta) | Cheque | Debe | Haber
            cell = worksheet.cell(row=current_row, column=1, value=row_data.get('cuenta_code', ''))
            cell.font = detail_font
            cell = worksheet.cell(row=current_row, column=2, value=texto(row_data.get('cuenta_name')))
            cell.font = detail_font
            cheque = cheque_por_asiento.get(row_data.get('move_id'))
            if cheque:
                cell = worksheet.cell(row=current_row, column=3, value=cheque)
                cell.font = detail_font
        
            debe = float(row_data.get('debe', 0) or 0)
            if debe != 0:
                cell = worksheet.cell(row=current_row, column=4, value=debe)
                cell.number_format = '$ #,##0.00'
                cell.font = detail_font
            total_general_debe += debe
        
            haber = float(row_data.get('haber', 0) or 0)
            if haber != 0:
                cell = worksheet.cell(row=current_row, column=5, value=haber)
                cell.number_format = '$ #,##0.00'
                cell.font = detail_font
            total_general_haber += haber
        
            # Concepto de la línea debajo de la cuenta
            concepto = texto(row_data.get('concepto'))
            if concepto:
                current_row += 1
                cell = worksheet.cell(row=current_row, column=2, value=concepto)
                cell.font = concepto_font
        
            current_row += 1
    
        # Espacio antes del cuadro resumen
        current_row += 2
    
        # CUADRO RESUMEN - Título
        worksheet.merge_cells(f'C{current_row}:E{current_row}')
        cell = worksheet.cell(row=current_row, column=3, value="RESUMEN GENERAL")
        cell.font = Font(bold=True, size=11)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.fill = PatternFill(start_color='D9D9D9', end_color='D9D9D9', fill_type='solid')
        cell.border = border_thin
    
        current_row += 1
    
        # Encabezado de columnas del resumen
        for col, header in ((3, "Concepto"), (4, "Debe"), (5, "Haber")):
            cell = worksheet.cell(row=current_row, column=col, value=header)
            cell.font = Font(bold=True, size=10)
            cell.border = border_thin
            cell.alignment = Alignment(horizontal='center', vertical='center')
    
        current_row += 1
    
        # Fila de totales generales
        cell = worksheet.cell(row=current_row, column=3, value="Total General")
        cell.font = Font(bold=True, size=10)
        cell.border = border_thin
    
        cell = worksheet.cell(row=current_row, column=4, value=total_general_debe)
        cell.number_format = '$ #,##0.00'
        cell.font = detail_font
        cell.border = border_thin
    
        cell = worksheet.cell(row=current_row, column=5, value=total_general_haber)
        cell.number_format = '$ #,##0.00'
        cell.font = detail_font
        cell.border = border_thin
    
        # Espacio antes de firmas
        current_row += 2
    
        # Sección de firmas (comentada)
        # self._add_signature_section(worksheet, current_row, params)
    

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos del libro diario general"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = [
                'tipo_fila', 'date', 'asiento_name', 'referencia', 
                'cuenta_code', 'cuenta_name', 'concepto', 'debe', 'haber'
            ]
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = [
                'Tipo Fila', 'Fecha', 'Asiento', 'Referencia', 
                'Código Cuenta', 'Nombre Cuenta', 'Concepto', 'Debe', 'Haber'
            ]
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')