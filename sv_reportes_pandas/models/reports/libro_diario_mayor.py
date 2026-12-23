# models/reports/libro_diario.py

from .base_report import BaseReport
from datetime import datetime
from odoo.exceptions import UserError
import psycopg2
import logging
import pandas as pd
from io import BytesIO
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

_logger = logging.getLogger(__name__)

class LibroDiario(BaseReport):
    report_name = 'libro_diario'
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
            'cuenta_desde': {
                'type': 'char',
                'string': 'Cuenta Desde',
                'required': True,
                'default': '1',
                'help': 'Código de cuenta inicial (ej: 1, 11, 111)'
            },
            'cuenta_hasta': {
                'type': 'char',
                'string': 'Cuenta Hasta',
                'required': True,
                'default': '9',
                'help': 'Código de cuenta final (ej: 9, 99, 999)'
            },
            'nivel': {
                'type': 'selection',
                'string': 'Nivel de Cuentas',
                'selection': [
                    (1, '1 - Primer nivel'), (2, '2 - Segundo nivel'), (3, '3 - Tercer nivel'),
                    (4, '4 - Cuarto nivel'), (5, '5 - Quinto nivel'), (6, '6 - Sexto nivel'),
                    (7, '7 - Séptimo nivel'), (8, '8 - Octavo nivel'), (9, '9 - Noveno nivel'),
                    (10, '10 - Décimo nivel'), (11, '11 - Undécimo nivel'), (12, '12 - Duodécimo nivel')
                ],
                'default': 3,
                'required': True,
                'help': 'Nivel de detalle de las cuentas a mostrar'
            },
            'mostrar_detalle': {
                'type': 'boolean',
                'string': 'Mostrar Detalle de Movimientos',
                'default': True,
                'help': 'Si está marcado, muestra el detalle de cada movimiento. Si no, muestra consolidado por día.'
            },
            'acumulativo': {
                'type': 'boolean',
                'string': 'Mostrar Saldo Acumulativo',
                'default': True,
                'help': 'Si está marcado, muestra el saldo anterior a la fecha inicial en la línea de la cuenta.'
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

    def get_query(self, params):
        """Método abstracto requerido - usar get_accounts_query para compatibilidad"""
        return self.get_accounts_query(params)

    def get_accounts_query(self, params):
        """Consulta para obtener las cuentas principales con sus totales"""
        
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am1.state = 'posted'"
            
        move_status_condition2 = ""
        if params.get('move_status') == 'posted':
            move_status_condition2 = "AND am2.state = 'posted'"
            
        accounts_query = f"""
        SELECT S1.*
        FROM (
            SELECT 
                aa.code_store->>%(root_company_id)s as code,
                aa.id,
                aa.name,
                aa.account_type as type,
                
                -- Saldo previo
                (SELECT COALESCE(sum(aml1.debit),0) - COALESCE(sum(aml1.credit),0)
                 FROM account_account aa1
                 INNER JOIN account_move_line aml1 ON aa1.id = aml1.account_id
                 INNER JOIN account_move am1 ON aml1.move_id = am1.id
                 WHERE am1.company_id = %(company_id)s 
                   AND (aa1.code_store->>%(root_company_id)s) LIKE (aa.code_store->>%(root_company_id)s) || '%%'
                   AND am1.date < %(date_from)s
                   {move_status_condition}
                ) as previo,
                
                -- Debe del período
                (SELECT COALESCE(sum(aml2.debit),0)
                 FROM account_account aa2
                 INNER JOIN account_move_line aml2 ON aa2.id = aml2.account_id
                 INNER JOIN account_move am2 ON aml2.move_id = am2.id
                 WHERE am2.company_id = %(company_id)s 
                   AND (aa2.code_store->>%(root_company_id)s) LIKE (aa.code_store->>%(root_company_id)s) || '%%'
                   AND am2.date >= %(date_from)s 
                   AND am2.date <= %(date_to)s
                   {move_status_condition2}
                ) as debe,
                
                -- Haber del período
                (SELECT COALESCE(sum(aml2.credit),0)
                 FROM account_account aa2
                 INNER JOIN account_move_line aml2 ON aa2.id = aml2.account_id
                 INNER JOIN account_move am2 ON aml2.move_id = am2.id
                 WHERE am2.company_id = %(company_id)s 
                   AND (aa2.code_store->>%(root_company_id)s) LIKE (aa.code_store->>%(root_company_id)s) || '%%'
                   AND am2.date >= %(date_from)s 
                   AND am2.date <= %(date_to)s
                   {move_status_condition2}
                ) as haber
                
            FROM account_account aa
            WHERE aa.code_store ? %(root_company_id)s
              AND aa.code_store->>%(root_company_id)s >= %(cuenta_desde)s 
              AND aa.code_store->>%(root_company_id)s <= %(cuenta_hasta)s
              AND length(aa.code_store->>%(root_company_id)s) <= %(nivel)s
            ORDER BY aa.code_store->>%(root_company_id)s
        ) S1
        WHERE S1.previo != 0 OR S1.debe != 0 OR S1.haber != 0
        """
        
        return accounts_query
    
    def get_movements_query(self, params):
        """Consulta para obtener el detalle de movimientos por cuenta"""
        
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"
            
        movements_query = f"""
        SELECT 
            aa.code_store->>%(root_company_id)s as cuenta_code,
            am.date,
            am.name as asiento_name,
            aml.name as concepto,
            am.ref as referencia,
            sum(aml.debit) as debit,
            sum(aml.credit) as credit
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aa.id = aml.account_id
        WHERE aa.code_store ? %(root_company_id)s
          AND aa.code_store->>%(root_company_id)s >= %(cuenta_desde)s 
          AND aa.code_store->>%(root_company_id)s <= %(cuenta_hasta)s
          AND length(aa.code_store->>%(root_company_id)s) = %(nivel)s
          AND am.date >= %(date_from)s 
          AND am.date <= %(date_to)s
          AND am.company_id = %(company_id)s
          {move_status_condition}
        GROUP BY aa.code_store->>%(root_company_id)s, am.date, am.name, aml.name, am.ref, am.id
        ORDER BY aa.code_store->>%(root_company_id)s, am.date, am.id
        """
        
        return movements_query

    def get_daily_consolidated_query(self, params):
        """Consulta para obtener movimientos consolidados por día"""
        
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"
            
        consolidated_query = f"""
        SELECT 
            aa.code_store->>%(root_company_id)s as cuenta_code,
            am.date,
            sum(aml.debit) as debit,
            sum(aml.credit) as credit,
            count(distinct am.id) as num_asientos
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aa.id = aml.account_id
        WHERE aa.code_store ? %(root_company_id)s
          AND aa.code_store->>%(root_company_id)s >= %(cuenta_desde)s 
          AND aa.code_store->>%(root_company_id)s <= %(cuenta_hasta)s
          AND length(aa.code_store->>%(root_company_id)s) <= %(nivel)s
          AND am.date >= %(date_from)s 
          AND am.date <= %(date_to)s
          AND am.company_id = %(company_id)s
          {move_status_condition}
        GROUP BY aa.code_store->>%(root_company_id)s, am.date
        HAVING sum(aml.debit) != 0 OR sum(aml.credit) != 0
        ORDER BY aa.code_store->>%(root_company_id)s, am.date
        """
        
        return consolidated_query

    def execute_query(self, params):
        """Ejecuta las consultas y procesa los datos"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Libro Diario queries")
            
            # Validar tipos de parámetros
            company_id = params.get('company_id')
            if not isinstance(company_id, int):
                raise UserError(f"company_id debe ser un número entero")
            
            # code_store es JSONB con llave = id de la compañía raíz (root_id)
            params['root_company_id'] = str(self.env['res.company'].browse(company_id).root_id.id)
                
            nivel = params.get('nivel')
            if not isinstance(nivel, str):
                raise UserError(f"nivel debe ser un número entero")
            
            # Convertir fechas si son strings
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            
            if isinstance(date_from, str):
                date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
                params['date_from'] = date_from
                
            if isinstance(date_to, str):
                date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
                params['date_to'] = date_to
            
            # 1. Obtener cuentas principales
            accounts_query = self.get_accounts_query(params)
            _logger.info("Getting accounts...")
            self.env.cr.execute(accounts_query, params)
            accounts_data = self.env.cr.dictfetchall()
            _logger.info(f"Found {len(accounts_data)} accounts")
            
            if not accounts_data:
                _logger.warning("No se encontraron cuentas con movimientos")
                return []
            
            # Verificar si se debe mostrar detalle
            mostrar_detalle = params.get('mostrar_detalle', True)
            
            if mostrar_detalle:
                # 2. Obtener movimientos detallados
                movements_query = self.get_movements_query(params)
                _logger.info("Getting detailed movements...")
                self.env.cr.execute(movements_query, params)
                movements_data = self.env.cr.dictfetchall()
                _logger.info(f"Found {len(movements_data)} movements")
                
                # 3. Combinar datos con detalle
                combined_data = self._combine_accounts_and_movements_detailed(accounts_data, movements_data, params)
            else:
                # 2. Obtener movimientos consolidados por día
                consolidated_query = self.get_daily_consolidated_query(params)
                _logger.info("Getting daily consolidated movements...")
                self.env.cr.execute(consolidated_query, params)
                consolidated_data = self.env.cr.dictfetchall()
                _logger.info(f"Found {len(consolidated_data)} daily consolidated records")
                
                # 3. Combinar datos con consolidado diario
                combined_data = self._combine_accounts_and_daily_consolidated(accounts_data, consolidated_data, params)
            
            return combined_data
            
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _combine_accounts_and_movements_detailed(self, accounts_data, movements_data, params):
        """Combina las cuentas con sus movimientos detallados (lógica original)"""
        try:
            _logger.info("Combining accounts and detailed movements data")
            
            # Crear diccionario de movimientos por cuenta
            movements_by_account = {}
            for movement in movements_data:
                cuenta_code = movement.get('cuenta_code', '')
                if cuenta_code not in movements_by_account:
                    movements_by_account[cuenta_code] = []
                movements_by_account[cuenta_code].append(movement)
            
            combined_data = []
            acumulativo = params.get('acumulativo', True)
            
            # Procesar cada cuenta
            for account in accounts_data:
                account_code = account.get('code', '')
                
                # Calcular saldo final
                previo = float(account.get('previo', 0) or 0)
                debe = float(account.get('debe', 0) or 0)
                haber = float(account.get('haber', 0) or 0)
                saldo_final = previo + debe - haber
                
                # Agregar datos de la cuenta principal con saldo inicial si acumulativo está activado
                account_data = {
                    'tipo_fila': 'cuenta',
                    'code': account_code,
                    'name': account.get('name', ''),
                    'account_type': account.get('type', ''),
                    'previo': previo if acumulativo else 0,
                    'debe_periodo': 0,  # No mostrar debe y haber en la línea de cuenta
                    'haber_periodo': 0,  # No mostrar debe y haber en la línea de cuenta
                    'saldo_final': saldo_final,
                    'saldo_inicial': previo if acumulativo else 0,  # Para mostrar en la columna saldo
                    'date': None,
                    'concepto': None,
                    'referencia': None,
                    'asiento_name': None
                }
                combined_data.append(account_data)
                
                # Agregar movimientos de la cuenta si existen
                account_movements = movements_by_account.get(account_code, [])
                
                # Agregar movimientos ordenados cronológicamente
                saldo_acumulado = previo if acumulativo else 0
                for movement in sorted(account_movements, key=lambda x: (x.get('date', ''), x.get('asiento_name', ''))):
                    mov_debe = float(movement.get('debit', 0) or 0)
                    mov_haber = float(movement.get('credit', 0) or 0)
                    saldo_acumulado += mov_debe - mov_haber
                    
                    movement_data = {
                        'tipo_fila': 'movimiento',
                        'code': account_code,
                        'name': account.get('name', ''),
                        'account_type': account.get('type', ''),
                        'date': movement.get('date'),
                        'concepto': movement.get('concepto', ''),
                        'referencia': movement.get('referencia', ''),
                        'asiento_name': movement.get('asiento_name', ''),
                        'debe_periodo': mov_debe,
                        'haber_periodo': mov_haber,
                        'saldo_acumulado': saldo_acumulado,
                        'previo': 0,
                        'saldo_final': 0
                    }
                    combined_data.append(movement_data)
                
                # Agregar línea de totales al final de cada cuenta
                if account_movements:  # Solo si hay movimientos
                    total_data_row = {
                        'tipo_fila': 'total_cuenta',
                        'code': account_code,
                        'name': account.get('name', ''),
                        'account_type': account.get('type', ''),
                        'date': None,
                        'concepto': 'TOTAL',
                        'referencia': '',
                        'asiento_name': '',
                        'debe_periodo': debe,  # Total del período
                        'haber_periodo': haber,  # Total del período
                        'saldo_acumulado': saldo_final,  # Saldo final
                        'previo': 0,
                        'saldo_final': 0,
                        'num_asientos': None
                    }
                    combined_data.append(total_data_row)
            
            _logger.info(f"Combined detailed data has {len(combined_data)} total rows")
            return combined_data
            
        except Exception as e:
            _logger.error(f"Error combining detailed data: {str(e)}", exc_info=True)
            raise UserError(f"Error combinando datos detallados: {str(e)}")

    def _combine_accounts_and_daily_consolidated(self, accounts_data, consolidated_data, params):
        """Combina las cuentas con movimientos consolidados por día"""
        try:
            _logger.info("Combining accounts and daily consolidated data")
            _logger.info(f"Accounts data: {len(accounts_data)} accounts")
            _logger.info(f"Consolidated data: {len(consolidated_data)} daily records")
            
            # Crear diccionario de movimientos consolidados por cuenta
            consolidated_by_account = {}
            for consolidated in consolidated_data:
                cuenta_code = consolidated.get('cuenta_code', '')
                if cuenta_code not in consolidated_by_account:
                    consolidated_by_account[cuenta_code] = []
                consolidated_by_account[cuenta_code].append(consolidated)
            
            _logger.info(f"Consolidated by account keys: {list(consolidated_by_account.keys())}")
            
            combined_data = []
            acumulativo = params.get('acumulativo', True)
            
            # Procesar cada cuenta
            for account in accounts_data:
                account_code = account.get('code', '')
                _logger.info(f"Processing account: {account_code}")
                
                # Calcular saldos
                previo = float(account.get('previo', 0) or 0)
                debe = float(account.get('debe', 0) or 0)
                haber = float(account.get('haber', 0) or 0)
                saldo_final = previo + debe - haber
                
                # Agregar datos de la cuenta principal con saldo inicial si acumulativo está activado
                account_data = {
                    'tipo_fila': 'cuenta',
                    'code': account_code,
                    'name': account.get('name', ''),
                    'account_type': account.get('type', ''),
                    'previo': previo if acumulativo else 0,
                    'debe_periodo': 0,  # No mostrar debe y haber en la línea de cuenta
                    'haber_periodo': 0,  # No mostrar debe y haber en la línea de cuenta
                    'saldo_final': saldo_final,
                    'saldo_inicial': previo if acumulativo else 0,  # Para mostrar en la columna saldo
                    'date': None,
                    'concepto': None,
                    'referencia': None,
                    'asiento_name': None,
                    'num_asientos': None
                }
                combined_data.append(account_data)
                
                # Obtener movimientos consolidados de la cuenta
                account_consolidated = consolidated_by_account.get(account_code, [])
                _logger.info(f"Account {account_code} has {len(account_consolidated)} daily consolidated records")
                
                # Agregar UNA LÍNEA por cada día que tenga movimientos
                saldo_acumulado = previo if acumulativo else 0
                for consolidated in sorted(account_consolidated, key=lambda x: x.get('date', '')):
                    cons_debe = float(consolidated.get('debit', 0) or 0)
                    cons_haber = float(consolidated.get('credit', 0) or 0)
                    num_asientos = int(consolidated.get('num_asientos', 0) or 0)
                    
                    # Solo agregar si hay movimientos
                    if cons_debe != 0 or cons_haber != 0:
                        saldo_acumulado += cons_debe - cons_haber
                        
                        consolidated_data_row = {
                            'tipo_fila': 'consolidado_dia',
                            'code': account_code,
                            'name': account.get('name', ''),
                            'account_type': account.get('type', ''),
                            'date': consolidated.get('date'),
                            'concepto': 'Movimientos',  # Cambio aquí
                            'referencia': f"{num_asientos} asientos",
                            'asiento_name': '',  # No mostrar nada en asiento
                            'debe_periodo': cons_debe,
                            'haber_periodo': cons_haber,
                            'saldo_acumulado': saldo_acumulado,
                            'previo': 0,
                            'saldo_final': 0,
                            'num_asientos': num_asientos
                        }
                        combined_data.append(consolidated_data_row)
                        _logger.info(f"Added daily consolidated row for {account_code} on {consolidated.get('date')} - Debe: {cons_debe}, Haber: {cons_haber}")
                
                # Agregar línea de totales al final de cada cuenta
                if account_consolidated:  # Solo si hay movimientos
                    total_data_row = {
                        'tipo_fila': 'total_cuenta',
                        'code': account_code,
                        'name': account.get('name', ''),
                        'account_type': account.get('type', ''),
                        'date': None,
                        'concepto': 'TOTAL',
                        'referencia': '',
                        'asiento_name': '',
                        'debe_periodo': debe,  # Total del período
                        'haber_periodo': haber,  # Total del período
                        'saldo_acumulado': saldo_final,  # Saldo final
                        'previo': 0,
                        'saldo_final': 0,
                        'num_asientos': None
                    }
                    combined_data.append(total_data_row)
            
            _logger.info(f"Combined consolidated data has {len(combined_data)} total rows")
            return combined_data
            
        except Exception as e:
            _logger.error(f"Error combining consolidated data: {str(e)}", exc_info=True)
            raise UserError(f"Error combinando datos consolidados: {str(e)}")
    
    # Mantener el método original por compatibilidad
    def _combine_accounts_and_movements(self, accounts_data, movements_data, params):
        """Método de compatibilidad - redirige al método detallado"""
        return self._combine_accounts_and_movements_detailed(accounts_data, movements_data, params)
    
    def _process_accounts_only(self, accounts_data, params):
        """Procesa solo los totales de cuentas sin detalle"""
        try:
            _logger.info("Processing accounts summary only")
            
            processed_data = []
            
            for account in accounts_data:
                previo = float(account.get('previo', 0) or 0)
                debe = float(account.get('debe', 0) or 0)
                haber = float(account.get('haber', 0) or 0)
                saldo_final = previo + debe - haber
                
                account_data = {
                    'tipo_fila': 'cuenta',
                    'code': account.get('code', ''),
                    'name': account.get('name', ''),
                    'account_type': account.get('type', ''),
                    'previo': previo,
                    'debe_periodo': debe,
                    'haber_periodo': haber,
                    'saldo_final': saldo_final,
                    'date': None,
                    'concepto': None,
                    'referencia': None,
                    'asiento_name': None,
                    'saldo_acumulado': saldo_final
                }
                processed_data.append(account_data)
            
            return processed_data
            
        except Exception as e:
            _logger.error(f"Error processing accounts only: {str(e)}", exc_info=True)
            raise UserError(f"Error procesando resumen de cuentas: {str(e)}")

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato del libro diario"""
        
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Libro Diario"
            
            # Crear libro diario
            self._create_libro_diario(ws, data, params or {})
            
            # Guardar en BytesIO
            output = BytesIO()
            wb.save(output)
            output.seek(0)
            
            return output.getvalue()
            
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
        header_font = Font(bold=True, size=10)
        account_font = Font(bold=True, size=11, color='000080')
        detail_font = Font(size=9)
        total_font = Font(bold=True, size=10)
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'), 
                           top=Side(style='thin'), bottom=Side(style='thin'))
        
        # Obtener información de la empresa
        company_name = "Empresa"
        if params.get('company_id'):
            try:
                company = self.env['res.company'].browse(params['company_id'])
                company_name = company.name
            except:
                pass
        
        # Encabezado - Nombre de la empresa
        worksheet.merge_cells('A1:H1')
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
            report_title = f"Libro Diario del {date_from_str} al {date_to_str}"
        except:
            report_title = f"Libro Diario del {date_from} al {date_to}"
            
        worksheet.merge_cells('A2:H2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Información de parámetros
        nivel = params.get('nivel', '')
        cuenta_desde = params.get('cuenta_desde', '')
        cuenta_hasta = params.get('cuenta_hasta', '')
        mostrar_detalle = params.get('mostrar_detalle', True)
        
        worksheet.merge_cells('A3:H3')
        cell = worksheet['A3']
        param_info = f"Cuentas: {cuenta_desde} a {cuenta_hasta} (Nivel {nivel})"
        if mostrar_detalle:
            param_info += " - Con detalle de movimientos"
        else:
            param_info += " - Consolidado por día"
        cell.value = param_info
        cell.font = Font(size=10, italic=True)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Línea vacía
        current_row = 5
        
        # Encabezados de columnas
        headers = ['Fecha', 'Concepto', 'Referencia', 'Asiento', 'Debe', 'Haber', 'Saldo', 'Cuenta']
        
        for col, header in enumerate(headers, 1):
            cell = worksheet.cell(row=current_row, column=col, value=header)
            cell.font = header_font
            cell.border = border_thin
            cell.fill = PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        current_row += 1
        
        # Escribir datos
        for row_data in data:
            tipo_fila = row_data.get('tipo_fila', 'cuenta')
            
            if tipo_fila == 'cuenta':
                # Fila de encabezado de cuenta
                cell = worksheet.cell(row=current_row, column=1, value="")
                
                # Nombre de cuenta en columna 2 (Concepto)
                account_name = row_data.get('name', '')
                if isinstance(account_name, dict):
                    account_name = account_name.get('es_ES', str(account_name))
                
                account_display = f"{row_data.get('code', '')} - {account_name}"
                cell = worksheet.cell(row=current_row, column=2, value=account_display)
                cell.font = account_font
                
                # No mostrar debe y haber en la línea de la cuenta según los requerimientos
                # Solo mostrar saldo inicial si acumulativo está activado
                saldo_inicial = float(row_data.get('saldo_inicial', 0) or 0)
                if saldo_inicial != 0:
                    cell = worksheet.cell(row=current_row, column=7, value=saldo_inicial)
                    cell.number_format = '$ #,##0.00'
                    cell.font = account_font
                
            elif tipo_fila == 'consolidado_dia':
                # Fila de consolidado por día
                # Fecha
                fecha = row_data.get('date')
                if fecha:
                    cell = worksheet.cell(row=current_row, column=1, value=fecha)
                    cell.number_format = 'DD/MM/YYYY'
                    cell.font = detail_font  # Usar formato anterior como solicitado
                
                # Concepto - usar formato anterior
                concepto = row_data.get('concepto', '')
                cell = worksheet.cell(row=current_row, column=2, value=concepto)
                cell.font = detail_font  # Usar formato anterior
                
                # Referencia
                referencia = row_data.get('referencia', '')
                cell = worksheet.cell(row=current_row, column=3, value=referencia)
                cell.font = detail_font
                
                # Asiento - No mostrar nada según los requerimientos
                cell = worksheet.cell(row=current_row, column=4, value="")
                
                # Debe
                debe = float(row_data.get('debe_periodo', 0) or 0)
                if debe != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=debe)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Haber
                haber = float(row_data.get('haber_periodo', 0) or 0)
                if haber != 0:
                    cell = worksheet.cell(row=current_row, column=6, value=haber)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Saldo acumulado
                saldo_acum = float(row_data.get('saldo_acumulado', 0) or 0)
                if saldo_acum != 0:
                    cell = worksheet.cell(row=current_row, column=7, value=saldo_acum)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
            elif tipo_fila == 'total_cuenta':
                # Fila de totales de cuenta
                cell = worksheet.cell(row=current_row, column=1, value="")
                
                # Concepto - TOTAL en negrita
                cell = worksheet.cell(row=current_row, column=2, value=row_data.get('concepto', 'TOTAL'))
                cell.font = total_font
                
                # Debe total
                debe_total = float(row_data.get('debe_periodo', 0) or 0)
                if debe_total != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=debe_total)
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                
                # Haber total
                haber_total = float(row_data.get('haber_periodo', 0) or 0)
                if haber_total != 0:
                    cell = worksheet.cell(row=current_row, column=6, value=haber_total)
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                
                # Saldo final
                saldo_final = float(row_data.get('saldo_acumulado', 0) or 0)
                if saldo_final != 0:
                    cell = worksheet.cell(row=current_row, column=7, value=saldo_final)
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                
            else:
                # Fila de detalle de movimiento (lógica original)
                # Fecha
                fecha = row_data.get('date')
                if fecha:
                    cell = worksheet.cell(row=current_row, column=1, value=fecha)
                    cell.number_format = 'DD/MM/YYYY'
                    cell.font = detail_font
                
                # Concepto
                concepto = row_data.get('concepto', '')
                cell = worksheet.cell(row=current_row, column=2, value=concepto)
                cell.font = detail_font
                
                # Referencia
                referencia = row_data.get('referencia', '')
                cell = worksheet.cell(row=current_row, column=3, value=referencia)
                cell.font = detail_font
                
                # Asiento
                asiento = row_data.get('asiento_name', '')
                cell = worksheet.cell(row=current_row, column=4, value=asiento)
                cell.font = detail_font
                
                # Debe
                debe = float(row_data.get('debe_periodo', 0) or 0)
                if debe != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=debe)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Haber
                haber = float(row_data.get('haber_periodo', 0) or 0)
                if haber != 0:
                    cell = worksheet.cell(row=current_row, column=6, value=haber)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Saldo acumulado
                saldo_acum = float(row_data.get('saldo_acumulado', 0) or 0)
                if saldo_acum != 0:
                    cell = worksheet.cell(row=current_row, column=7, value=saldo_acum)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
            
            current_row += 1
        
        # Espacio antes de firmas
        current_row += 2
        
        # Sección de firmas
        self._add_signature_section_diario(worksheet, current_row, params)
        
        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 12  # Fecha
        worksheet.column_dimensions['B'].width = 40  # Concepto
        worksheet.column_dimensions['C'].width = 15  # Referencia
        worksheet.column_dimensions['D'].width = 20  # Asiento
        worksheet.column_dimensions['E'].width = 15  # Debe
        worksheet.column_dimensions['F'].width = 15  # Haber
        worksheet.column_dimensions['G'].width = 15  # Saldo
        worksheet.column_dimensions['H'].width = 15  # Cuenta
        
        # Congelar paneles
        worksheet.freeze_panes = 'A6'

    def _add_signature_section_diario(self, worksheet, start_row, params):
        """Agrega la sección de firmas para el libro diario"""
        
        signature_row = start_row
        
        representante = params.get('representante', 'Representante legal')
        contador = params.get('contador', 'Contador')
        auditor = params.get('auditor', 'Auditor')
        
        # Líneas de firma
        cell = worksheet.cell(row=signature_row, column=2, value="_" * 25)
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=signature_row, column=4, value="_" * 25)
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=signature_row, column=6, value="_" * 25)
        cell.alignment = Alignment(horizontal='center')
        
        # Nombres
        names_row = signature_row + 1
        
        cell = worksheet.cell(row=names_row, column=2, value=representante)
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=names_row, column=4, value=contador)
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=names_row, column=6, value=auditor)
        cell.alignment = Alignment(horizontal='center')
        
        # Títulos
        roles_row = names_row + 1
        
        cell = worksheet.cell(row=roles_row, column=2, value="Representante Legal")
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=roles_row, column=4, value="Contador")
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=roles_row, column=6, value="Auditor")
        cell.alignment = Alignment(horizontal='center')

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos del libro diario"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = [
                'tipo_fila', 'code', 'name', 'date', 'concepto', 'referencia', 
                'asiento_name', 'debe_periodo', 'haber_periodo', 'saldo_acumulado', 
                'previo', 'saldo_final', 'saldo_inicial', 'num_asientos'
            ]
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = [
                'Tipo Fila', 'Código', 'Nombre Cuenta', 'Fecha', 'Concepto', 
                'Referencia', 'Asiento', 'Debe', 'Haber', 'Saldo Acumulado', 
                'Saldo Previo', 'Saldo Final', 'Saldo Inicial', 'Num Asientos'
            ]
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')