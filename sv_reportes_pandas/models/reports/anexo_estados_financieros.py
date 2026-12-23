# models/reports/anexos_estados_financieros.py

from .base_report import BaseReport, ids_companias, nombre_companias, raiz_companias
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

class AnexosEstadosFinancieros(BaseReport):
    report_name = 'anexos_estados_financieros'
    report_title = 'Anexos Estados Financieros'
    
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
            }
        }

    def get_query(self, params):
        """Consulta para obtener saldos mensuales de cuentas de resultado"""
        
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"
        
        query = f"""
        SELECT 
            aa.code_store->>%(root_company_id)s as code,
            aa.id as account_id,
            aa.name,
            aa.account_type,
            CASE 
                WHEN aa.account_type = 'income' THEN 'INGRESOS'
                WHEN aa.account_type = 'expense' THEN 'GASTOS'
                WHEN aa.account_type = 'expense_direct_cost' THEN 'COSTOS'
                ELSE 'OTROS'
            END as categoria,
            EXTRACT(MONTH FROM am.date) as mes,
            EXTRACT(YEAR FROM am.date) as anio,
            SUM(aml.debit) as debe,
            SUM(aml.credit) as haber
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aml.account_id = aa.id
        WHERE am.date >= %(date_from)s 
          AND am.date <= %(date_to)s
          AND am.company_id IN %(company_id)s
          AND aa.account_type IN ('income', 'expense', 'expense_direct_cost')
          AND COALESCE(aa.code_store->>%(root_company_id)s, '') !~ '^9'
          {move_status_condition}
        GROUP BY aa.code_store->>%(root_company_id)s, aa.id, aa.name, aa.account_type, 
                 EXTRACT(MONTH FROM am.date), EXTRACT(YEAR FROM am.date)
        ORDER BY aa.code_store->>%(root_company_id)s, EXTRACT(YEAR FROM am.date), EXTRACT(MONTH FROM am.date)
        """
        
        return query

    def execute_query(self, params):
        """Ejecuta la consulta y procesa los datos agrupados por mes"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Anexos Estados Financieros query")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # Convertir fechas si son strings
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            
            if isinstance(date_from, str):
                date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
                params['date_from'] = date_from
                
            if isinstance(date_to, str):
                date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
                params['date_to'] = date_to
            
            # En Odoo 19 code_store es JSONB con llave = id de la compañía raíz (root_id)
            query_params = dict(params, root_company_id=raiz_companias(self.env, company_id))
            
            # Ejecutar consulta
            query = self.get_query(params)
            _logger.info("SQL Query: %s", query)
            self.env.cr.execute(query, query_params)
            results = self.env.cr.dictfetchall()
            
            if not results:
                _logger.warning("No se encontraron movimientos en el período")
                return []
            
            _logger.info(f"Found {len(results)} account-month combinations")
            
            # Procesar datos para agrupar por cuenta y mes
            processed_data = self._process_monthly_data(results, params)
            
            return processed_data
            
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _process_monthly_data(self, results, params):
        """Procesa los datos para crear una estructura con saldos mensuales"""
        try:
            _logger.info("Processing monthly data")
            
            # Crear diccionario de cuentas
            accounts_data = {}
            
            for row in results:
                account_code = row.get('code', '')
                mes = int(row.get('mes', 0))
                categoria = row.get('categoria', 'OTROS')
                
                # Inicializar cuenta si no existe
                if account_code not in accounts_data:
                    accounts_data[account_code] = {
                        'code': account_code,
                        'name': row.get('name', ''),
                        'account_type': row.get('account_type', ''),
                        'categoria': categoria,
                        'monthly_balance': {i: 0.0 for i in range(1, 13)},  # 12 meses
                    }
                
                # Calcular saldo según categoría
                debe = float(row.get('debe', 0) or 0)
                haber = float(row.get('haber', 0) or 0)
                
                if categoria == 'INGRESOS':
                    saldo = haber - debe
                else:  # GASTOS y COSTOS
                    saldo = debe - haber
                
                # Acumular saldo del mes
                accounts_data[account_code]['monthly_balance'][mes] += saldo
            
            # Convertir a lista y calcular totales
            processed_data = []
            for account_code, account_data in sorted(accounts_data.items()):
                # Calcular total anual
                total_anual = sum(account_data['monthly_balance'].values())
                
                # Solo incluir cuentas con saldo
                if total_anual != 0:
                    account_data['total'] = total_anual
                    processed_data.append(account_data)
            
            _logger.info(f"Processed {len(processed_data)} accounts with movements")
            return processed_data
            
        except Exception as e:
            _logger.error(f"Error processing monthly data: {str(e)}", exc_info=True)
            raise UserError(f"Error procesando datos mensuales: {str(e)}")

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato mensual"""
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Anexos Estados Financieros"
            
            # Separar datos por categoría
            ingresos_data = [row for row in data if row.get('categoria') == 'INGRESOS']
            costos_data = [row for row in data if row.get('categoria') == 'COSTOS']
            gastos_data = [row for row in data if row.get('categoria') == 'GASTOS']
            
            _logger.info(f"Ingresos: {len(ingresos_data)}, Costos: {len(costos_data)}, Gastos: {len(gastos_data)}")
            
            # Crear reporte
            self._create_monthly_report(ws, ingresos_data, costos_data, gastos_data, params or {})
            
            # Guardar en BytesIO
            output = BytesIO()
            wb.save(output)
            output.seek(0)
            
            return output.getvalue()
            
        except Exception as e:
            _logger.error(f"Error generating Excel: {str(e)}", exc_info=True)
            raise UserError(f"Error al generar el archivo Excel: {str(e)}")

    def execute_query_with_params(self, params):
        """Ejecuta la consulta y guarda los parámetros"""
        self._params = params
        return self.execute_query(params)

    def generate_excel_with_params(self, data):
        """Wrapper que pasa los parámetros guardados"""
        return self.generate_excel(data, getattr(self, '_params', {}))

    def _format_date_spanish(self, date_obj):
        """Convierte fecha a formato español"""
        if not date_obj:
            return ""
            
        if isinstance(date_obj, str):
            try:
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

    def _create_monthly_report(self, worksheet, ingresos_data, costos_data, gastos_data, params):
        """Crea el reporte con formato mensual"""
        
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10, color='FFFFFF')
        section_font = Font(bold=True, size=12, color='FFFFFF')
        detail_font = Font(size=9)
        total_font = Font(bold=True, size=10)
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'), 
                           top=Side(style='thin'), bottom=Side(style='thin'))
        
        # Obtener información de la empresa
        company_name = "Empresa"
        if params.get('company_id'):
            try:
                company_name = nombre_companias(self.env, params['company_id'])
            except:
                pass
        
        # Encabezado - Nombre de la empresa
        worksheet.merge_cells('A1:O1')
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
            report_title = f"Anexos Estados Financieros del {date_from_str} al {date_to_str}"
        except:
            report_title = f"Anexos Estados Financieros del {date_from} al {date_to}"
            
        worksheet.merge_cells('A2:O2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Línea vacía
        current_row = 4
        
        # Encabezados de columnas
        headers = ['CUENTA', 'DESCRIPCION', 'ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 
                   'MAYO', 'JUNIO', 'JULIO', 'AGOSTO', 'SEPTIEMBRE', 'OCTUBRE', 
                   'NOVIEMBRE', 'DICIEMBRE', 'TOTAL']
        
        for col, header in enumerate(headers, 1):
            cell = worksheet.cell(row=current_row, column=col, value=header)
            cell.font = header_font
            cell.border = border_thin
            cell.fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        current_row += 1
        
        # ============== SECCIÓN INGRESOS ==============
        if ingresos_data:
            # Título de sección
            worksheet.merge_cells(f'A{current_row}:O{current_row}')
            cell = worksheet.cell(row=current_row, column=1, value="INGRESOS")
            cell.font = section_font
            cell.fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
            current_row += 1
            
            # Escribir datos de ingresos
            total_ingresos_mensuales = {i: 0.0 for i in range(1, 13)}
            total_ingresos = 0.0
            
            for account in ingresos_data:
                self._write_account_row_monthly(worksheet, account, current_row, detail_font)
                
                # Acumular totales
                for mes in range(1, 13):
                    total_ingresos_mensuales[mes] += account['monthly_balance'][mes]
                total_ingresos += account['total']
                
                current_row += 1
            
            # Fila de totales de ingresos
            cell = worksheet.cell(row=current_row, column=1, value="")
            cell = worksheet.cell(row=current_row, column=2, value="INGRESOS")
            cell.font = total_font
            
            for mes in range(1, 13):
                cell = worksheet.cell(row=current_row, column=mes + 2, value=abs(total_ingresos_mensuales[mes]))
                cell.number_format = '$ #,##0.00'
                cell.font = total_font
            
            cell = worksheet.cell(row=current_row, column=15, value=abs(total_ingresos))
            cell.number_format = '$ #,##0.00'
            cell.font = total_font
            
            current_row += 2  # Espacio entre secciones
        
        # ============== SECCIÓN COSTOS ==============
        if costos_data:
            # Título de sección
            worksheet.merge_cells(f'A{current_row}:O{current_row}')
            cell = worksheet.cell(row=current_row, column=1, value="COSTOS")
            cell.font = section_font
            cell.fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
            current_row += 1
            
            # Escribir datos de costos
            total_costos_mensuales = {i: 0.0 for i in range(1, 13)}
            total_costos = 0.0
            
            for account in costos_data:
                self._write_account_row_monthly(worksheet, account, current_row, detail_font)
                
                # Acumular totales
                for mes in range(1, 13):
                    total_costos_mensuales[mes] += account['monthly_balance'][mes]
                total_costos += account['total']
                
                current_row += 1
            
            # Fila de totales de costos
            cell = worksheet.cell(row=current_row, column=1, value="")
            cell = worksheet.cell(row=current_row, column=2, value="TOTAL COSTOS")
            cell.font = total_font
            
            for mes in range(1, 13):
                cell = worksheet.cell(row=current_row, column=mes + 2, value=abs(total_costos_mensuales[mes]))
                cell.number_format = '$ #,##0.00'
                cell.font = total_font
            
            cell = worksheet.cell(row=current_row, column=15, value=abs(total_costos))
            cell.number_format = '$ #,##0.00'
            cell.font = total_font
            
            current_row += 2  # Espacio entre secciones
        
        # ============== SECCIÓN GASTOS ==============
        if gastos_data:
            # Título de sección
            worksheet.merge_cells(f'A{current_row}:O{current_row}')
            cell = worksheet.cell(row=current_row, column=1, value="GASTOS")
            cell.font = section_font
            cell.fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
            current_row += 1
            
            # Escribir datos de gastos
            total_gastos_mensuales = {i: 0.0 for i in range(1, 13)}
            total_gastos = 0.0
            
            for account in gastos_data:
                self._write_account_row_monthly(worksheet, account, current_row, detail_font)
                
                # Acumular totales
                for mes in range(1, 13):
                    total_gastos_mensuales[mes] += account['monthly_balance'][mes]
                total_gastos += account['total']
                
                current_row += 1
            
            # Fila de totales de gastos
            cell = worksheet.cell(row=current_row, column=1, value="")
            cell = worksheet.cell(row=current_row, column=2, value="TOTAL GASTOS")
            cell.font = total_font
            
            for mes in range(1, 13):
                cell = worksheet.cell(row=current_row, column=mes + 2, value=abs(total_gastos_mensuales[mes]))
                cell.number_format = '$ #,##0.00'
                cell.font = total_font
            
            cell = worksheet.cell(row=current_row, column=15, value=abs(total_gastos))
            cell.number_format = '$ #,##0.00'
            cell.font = total_font
        
        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 12  # Cuenta
        worksheet.column_dimensions['B'].width = 40  # Descripción
        for col in range(3, 16):  # Meses y Total
            worksheet.column_dimensions[get_column_letter(col)].width = 12
        
        # Congelar paneles
        worksheet.freeze_panes = 'C5'
    
    def _write_account_row_monthly(self, worksheet, account, row, detail_font):
        """Escribe una fila de cuenta con saldos mensuales"""
        
        # Código de cuenta
        cell = worksheet.cell(row=row, column=1, value=account.get('code', ''))
        cell.font = detail_font
        
        # Nombre de cuenta
        account_name = account.get('name', '')
        if isinstance(account_name, dict):
            account_name = account_name.get('es_ES', str(account_name))
        
        cell = worksheet.cell(row=row, column=2, value=account_name)
        cell.font = detail_font
        
        # Saldos mensuales (columnas 3-14)
        for mes in range(1, 13):
            saldo = account['monthly_balance'][mes]
            if saldo != 0:
                cell = worksheet.cell(row=row, column=mes + 2, value=abs(saldo))
                cell.number_format = '#,##0.00'
                cell.font = detail_font
        
        # Total anual (columna 15)
        total = account.get('total', 0)
        if total != 0:
            cell = worksheet.cell(row=row, column=15, value=abs(total))
            cell.number_format = '#,##0.00'
            cell.font = detail_font

    def generate_csv(self, data):
        """Genera CSV con datos mensuales"""
        # Preparar datos para CSV
        csv_data = []
        for row in data:
            csv_row = {
                'Código': row.get('code', ''),
                'Descripción': row.get('name', ''),
                'Categoría': row.get('categoria', ''),
            }
            
            # Agregar columnas de meses
            meses_nombres = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
                           'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
            
            for mes in range(1, 13):
                csv_row[meses_nombres[mes-1]] = row['monthly_balance'][mes]
            
            csv_row['Total'] = row.get('total', 0)
            csv_data.append(csv_row)
        
        df = pd.DataFrame(csv_data)
        return df.to_csv(index=False).encode('utf-8')