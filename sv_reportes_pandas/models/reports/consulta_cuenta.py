# models/reports/libro_auxiliar.py

from .base_report import BaseReport, sql_saldos_cuentas, ids_companias, nombre_companias, raiz_companias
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

class ConsultaCuenta(BaseReport):
    report_name = 'consulta_cuenta'
    report_title = 'Consulta por Cuenta'
    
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
            'cuenta': {
                'type': 'many2many',
                'string': 'Cuentas',
                'required': True,
                'relation': 'account.account',
                'domain': [],
                'help': 'Seleccione las cuentas a mostrar en el libro auxiliar'
            },
            'mostrar_detalle': {
                'type': 'boolean',
                'string': 'Mostrar Apuntes Contables',
                'default': True,
                'help': 'Si está marcado, muestra los apuntes contables del asiento (solo de las cuentas seleccionadas) justo debajo de cada movimiento.'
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
        """Método abstracto requerido - usar get_accounts_query para compatibilidad"""
        return self.get_accounts_query(params)

    def get_accounts_query(self, params):
        """Consulta para obtener las cuentas principales con sus totales"""
        # Una sola pasada agrupada por cuenta (antes: tres subconsultas por cuenta)
        return sql_saldos_cuentas("aa.id = ANY(%(cuenta_ids)s)",
                                  params.get('move_status') == 'posted')
    
    def get_movements_query(self, params):
        """Consulta para obtener el detalle de movimientos por cuenta"""
        
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"
            
        movements_query = f"""
        SELECT
            aa.code_store->>%(root_company_id)s as cuenta_code,
            aa.id as cuenta_id,
            am.id as move_id,
            am.date,
            am.name as asiento_name,
            aml.name as concepto,
            am.ref as referencia,
            sum(aml.debit) as debit,
            sum(aml.credit) as credit
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aa.id = aml.account_id
        WHERE aa.id = ANY(%(cuenta_ids)s)
          AND am.date >= %(date_from)s
          AND am.date <= %(date_to)s
          AND am.company_id IN %(company_id)s
          {move_status_condition}
        GROUP BY aa.code_store->>%(root_company_id)s, aa.id, am.id, am.date, am.name, aml.name, am.ref
        ORDER BY aa.code_store->>%(root_company_id)s, am.date, am.id
        """

        return movements_query

    def get_apuntes_query(self, params):
        """Consulta para obtener todas las líneas de los asientos que tocan las cuentas seleccionadas"""

        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"

        apuntes_query = f"""
        SELECT
            am.id as move_id,
            aa.code_store->>%(root_company_id)s as cuenta_code,
            aa.name as cuenta_name,
            '' as concepto,
            SUM(aml.debit) as debit,
            SUM(aml.credit) as credit
        FROM account_move am
        INNER JOIN account_move_line aml ON aml.move_id = am.id
        INNER JOIN account_account aa ON aa.id = aml.account_id
        WHERE am.id IN (
            SELECT DISTINCT aml2.move_id
            FROM account_move_line aml2
            WHERE aml2.account_id = ANY(%(cuenta_ids)s)
        )
          AND am.date >= %(date_from)s
          AND am.date <= %(date_to)s
          AND am.company_id IN %(company_id)s
          {move_status_condition}
        -- Una fila por cuenta de la partida (debe y haber sumados): las partidas
        -- del POS tienen cientos de líneas y cada una se escribía en el Excel.
        GROUP BY am.id, aa.id
        ORDER BY am.id, aa.code_store->>%(root_company_id)s
        """

        return apuntes_query

    def execute_query(self, params):
        """Ejecuta las consultas y procesa los datos"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Libro Auxiliar queries")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # code_store es JSONB con llave = id de la compañía raíz (root_id)
            params['root_company_id'] = raiz_companias(self.env, company_id)
            
            # Procesar parámetro cuenta (many2many)
            cuenta_param = params.get('cuenta')
            if not cuenta_param:
                raise UserError("Debe seleccionar al menos una cuenta")
            
            # Si cuenta_param es una lista de IDs (desde el wizard)
            if isinstance(cuenta_param, (list, tuple)):
                cuenta_ids = list(cuenta_param)
            # Si es un recordset (objeto de Odoo)
            elif hasattr(cuenta_param, 'ids'):
                cuenta_ids = cuenta_param.ids
            # Si es un entero (una sola cuenta)
            elif isinstance(cuenta_param, int):
                cuenta_ids = [cuenta_param]
            else:
                raise UserError(f"Formato de cuentas inválido: {type(cuenta_param)}")
            
            if not cuenta_ids:
                raise UserError("Debe seleccionar al menos una cuenta")
            
            # Agregar cuenta_ids a los parámetros
            params['cuenta_ids'] = cuenta_ids
            _logger.info(f"Processing {len(cuenta_ids)} accounts: {cuenta_ids}")
            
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
            
            if params.get('solo_cuentas'):
                # Solo saldos por cuenta: el visor trae los movimientos de cada
                # cuenta por páginas al desplegarla.
                return accounts_data
            
            # 2. Obtener movimientos detallados
            movements_query = self.get_movements_query(params)
            _logger.info("Getting detailed movements...")
            self.env.cr.execute(movements_query, params)
            movements_data = self.env.cr.dictfetchall()
            _logger.info(f"Found {len(movements_data)} movements")

            # 3. Obtener apuntes contables si se solicita detalle
            mostrar_detalle = params.get('mostrar_detalle', True)
            apuntes_data = []
            if mostrar_detalle:
                apuntes_query = self.get_apuntes_query(params)
                _logger.info("Getting accounting entry lines (apuntes) for selected accounts...")
                self.env.cr.execute(apuntes_query, params)
                apuntes_data = self.env.cr.dictfetchall()
                _logger.info(f"Found {len(apuntes_data)} apunte lines")

            # 4. Combinar datos
            combined_data = self._combine_accounts_and_movements(accounts_data, movements_data, params, apuntes_data)
            
            return combined_data
            
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _combine_accounts_and_movements(self, accounts_data, movements_data, params, apuntes_data=None):
        """Combina las cuentas con sus movimientos detallados"""
        try:
            _logger.info("Combining accounts and movements data")

            # Crear diccionario de apuntes por move_id (solo de cuentas seleccionadas)
            apuntes_by_move = {}
            for apunte in (apuntes_data or []):
                move_id = apunte.get('move_id')
                if move_id not in apuntes_by_move:
                    apuntes_by_move[move_id] = []
                apuntes_by_move[move_id].append(apunte)

            # Crear diccionario de movimientos por cuenta
            movements_by_account = {}
            for movement in movements_data:
                cuenta_code = movement.get('cuenta_code', '')
                if cuenta_code not in movements_by_account:
                    movements_by_account[cuenta_code] = []
                movements_by_account[cuenta_code].append(movement)
            
            combined_data = []
            
            # Procesar cada cuenta
            for account in accounts_data:
                account_code = account.get('code', '')
                
                # Calcular saldo final
                previo = float(account.get('previo', 0) or 0)
                debe = float(account.get('debe', 0) or 0)
                haber = float(account.get('haber', 0) or 0)
                saldo_final = previo + debe - haber
                
                # Agregar datos de la cuenta principal - NO mostrar debe y haber en la línea de cuenta
                account_data = {
                    'tipo_fila': 'cuenta',
                    'code': account_code,
                    'name': account.get('name', ''),
                    'account_type': account.get('type', ''),
                    'previo': previo,
                    'debe_periodo': 0,  # No mostrar debe y haber en la línea de cuenta
                    'haber_periodo': 0,  # No mostrar debe y haber en la línea de cuenta
                    'saldo_final': saldo_final,
                    'saldo_inicial': previo,  # Para mostrar en la columna saldo
                    'date': None,
                    'concepto': None,
                    'referencia': None,
                    'asiento_name': None
                }
                combined_data.append(account_data)
                
                # Agregar movimientos de la cuenta si existen
                account_movements = movements_by_account.get(account_code, [])
                
                # Agregar saldo inicial como primer movimiento si existe
                if previo != 0:
                    saldo_inicial = {
                        'tipo_fila': 'movimiento',
                        'code': account_code,
                        'name': account.get('name', ''),
                        'account_type': account.get('type', ''),
                        'date': params.get('date_from'),
                        'concepto': 'SALDO INICIAL',
                        'referencia': '',
                        'asiento_name': '',
                        'debe_periodo': previo if previo > 0 else 0,
                        'haber_periodo': abs(previo) if previo < 0 else 0,
                        'saldo_acumulado': previo,
                        'previo': 0,
                        'saldo_final': 0
                    }
                    combined_data.append(saldo_inicial)
                
                # Agregar movimientos ordenados cronológicamente
                saldo_acumulado = previo
                movimientos_ordenados = sorted(account_movements, key=lambda x: (x.get('date', ''), x.get('asiento_name', '')))
                partidas_con_apuntes = set()
                for indice, movement in enumerate(movimientos_ordenados):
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
                        'move_id': movement.get('move_id'),
                        'debe_periodo': mov_debe,
                        'haber_periodo': mov_haber,
                        'saldo_acumulado': saldo_acumulado,
                        'previo': 0,
                        'saldo_final': 0
                    }
                    combined_data.append(movement_data)

                    # Apuntes contables del asiento (solo líneas de la cuenta actualmente mostrada)
                    move_id = movement.get('move_id')
                    # Los apuntes de la partida van una sola vez, después de su
                    # último movimiento en esta cuenta (antes se repetían debajo de
                    # cada movimiento de la misma partida).
                    siguiente = movimientos_ordenados[indice + 1].get('move_id') \
                        if indice + 1 < len(movimientos_ordenados) else None
                    if move_id == siguiente or move_id in partidas_con_apuntes:
                        continue
                    partidas_con_apuntes.add(move_id)
                    for apunte in apuntes_by_move.get(move_id, []):
                        if apunte.get('cuenta_code') != account_code:
                            continue
                        apunte_name = apunte.get('cuenta_name', '')
                        if isinstance(apunte_name, dict):
                            apunte_name = apunte_name.get('es_ES', str(apunte_name))
                        apunte_row = {
                            'tipo_fila': 'apunte',
                            'code': account_code,
                            'name': account.get('name', ''),
                            'account_type': account.get('type', ''),
                            'date': None,
                            'concepto': f"{apunte.get('cuenta_code', '')} - {apunte_name}",
                            'referencia': apunte.get('concepto', ''),
                            'asiento_name': None,
                            'debe_periodo': float(apunte.get('debit', 0) or 0),
                            'haber_periodo': float(apunte.get('credit', 0) or 0),
                            'saldo_acumulado': 0,
                            'previo': 0,
                            'saldo_final': 0,
                        }
                        combined_data.append(apunte_row)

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
            
            _logger.info(f"Combined data has {len(combined_data)} total rows")
            return combined_data
            
        except Exception as e:
            _logger.error(f"Error combining data: {str(e)}", exc_info=True)
            raise UserError(f"Error combinando datos: {str(e)}")
    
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
        """Genera un archivo Excel con formato del libro auxiliar"""
        
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Consulta por Cuenta"
            
            # Crear libro auxiliar
            self._create_libro_auxiliar(ws, data, params or {})
            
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

    def _create_libro_auxiliar(self, worksheet, data, params):
        """Crea el libro auxiliar con formato detallado"""
        
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10)
        account_font = Font(bold=True, size=11, color='000080')
        detail_font = Font(size=9)
        apunte_font = Font(size=8, italic=True, color='595959')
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
            report_title = f"Consulta por Cuenta del {date_from_str} al {date_to_str}"
        except:
            report_title = f"Consulta por Cuenta del {date_from} al {date_to}"
            
        worksheet.merge_cells('A2:H2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Información de cuentas seleccionadas
        cuenta_ids = params.get('cuenta_ids', [])
        if cuenta_ids:
            try:
                # Obtener nombres de las cuentas seleccionadas
                accounts = self.env['account.account'].browse(cuenta_ids)
                cuentas_info = ', '.join([f"{acc.code} - {acc.name}" for acc in accounts])
                if len(cuentas_info) > 100:  # Truncar si es muy largo
                    cuentas_info = cuentas_info[:100] + "..."
            except:
                cuentas_info = f"IDs: {cuenta_ids}"
        else:
            cuentas_info = "Todas las cuentas"
        
        worksheet.merge_cells('A3:H3')
        cell = worksheet['A3']
        cell.value = f"Cuentas: {cuentas_info}"
        cell.font = Font(size=10, italic=True)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Línea vacía
        current_row = 5
        
        # Encabezados de columnas
        headers = ['Fecha', 'Concepto', 'Referencia', 'Asiento', 'Debe', 'Haber', 'Saldo']
        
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
                
                # No mostrar debe y haber en la línea de cuenta - Solo mostrar saldo inicial
                saldo_inicial = float(row_data.get('saldo_inicial', 0) or 0)
                if saldo_inicial != 0:
                    cell = worksheet.cell(row=current_row, column=7, value=saldo_inicial)
                    cell.number_format = '$ #,##0.00'
                    cell.font = account_font
                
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
                
            elif tipo_fila == 'apunte':
                # Fila de apunte contable (línea de asiento, solo cuentas seleccionadas)
                concepto = row_data.get('concepto', '')
                cell = worksheet.cell(row=current_row, column=2, value=f"    {concepto}")
                cell.font = apunte_font

                referencia = row_data.get('referencia', '')
                cell = worksheet.cell(row=current_row, column=3, value=referencia)
                cell.font = apunte_font

                debe = float(row_data.get('debe_periodo', 0) or 0)
                if debe != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=debe)
                    cell.number_format = '$ #,##0.00'
                    cell.font = apunte_font

                haber = float(row_data.get('haber_periodo', 0) or 0)
                if haber != 0:
                    cell = worksheet.cell(row=current_row, column=6, value=haber)
                    cell.number_format = '$ #,##0.00'
                    cell.font = apunte_font

            else:
                # Fila de detalle de movimiento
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
        
        # Sección de firmas (comentada como en libro_diario)
        self._add_signature_section_auxiliar(worksheet, current_row, params)
        
        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 12  # Fecha
        worksheet.column_dimensions['B'].width = 40  # Concepto
        worksheet.column_dimensions['C'].width = 15  # Referencia
        worksheet.column_dimensions['D'].width = 20  # Asiento
        worksheet.column_dimensions['E'].width = 15  # Debe
        worksheet.column_dimensions['F'].width = 15  # Haber
        worksheet.column_dimensions['G'].width = 15  # Saldo
        # worksheet.column_dimensions['H'].width = 15  # Cuenta
        
        # Congelar paneles
        worksheet.freeze_panes = 'A6'

    def _add_signature_section_auxiliar(self, worksheet, start_row, params):
        """Agrega la sección de firmas para el libro auxiliar (comentada como en libro_diario)"""
        
        # signature_row = start_row
        
        # Firmas comentadas como en libro_diario.py
        # representante = params.get('representante', 'Representante legal')
        # contador = params.get('contador', 'Contador')
        # auditor = params.get('auditor', 'Auditor')
        
        # # Líneas de firma
        # cell = worksheet.cell(row=signature_row, column=2, value="_" * 25)
        # cell.alignment = Alignment(horizontal='center')
        
        # cell = worksheet.cell(row=signature_row, column=4, value="_" * 25)
        # cell.alignment = Alignment(horizontal='center')
        
        # cell = worksheet.cell(row=signature_row, column=6, value="_" * 25)
        # cell.alignment = Alignment(horizontal='center')

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos del libro auxiliar"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = [
                'tipo_fila', 'code', 'name', 'date', 'concepto', 'referencia', 
                'asiento_name', 'debe_periodo', 'haber_periodo', 'saldo_acumulado', 
                'previo', 'saldo_final', 'saldo_inicial'
            ]
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = [
                'Tipo Fila', 'Código', 'Nombre Cuenta', 'Fecha', 'Concepto', 
                'Referencia', 'Asiento', 'Debe', 'Haber', 'Saldo Acumulado', 
                'Saldo Previo', 'Saldo Final', 'Saldo Inicial'
            ]
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')
