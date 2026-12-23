# models/reports/balance_comprobacion.py

from .base_report import BaseReport, ids_companias, nombre_companias, raiz_companias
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

class BalanceComprobacion(BaseReport):
    report_name = 'balance_comprobacion'
    report_title = 'Balance de Comprobación'
    
    @property
    def parameters(self):
        return {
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
            'company_id': {
                'type': 'many2one',
                'string': 'Compañía',
                'required': True,
                'relation': 'res.company',
                'domain': [],
            },
            'acumulativo': {
                'type': 'boolean',
                'string': 'Incluir Saldos Previos',
                'default': False,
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
        """Consulta SQL para obtener todas las cuentas (activo, pasivo, capital, ingresos, costos, gastos)"""
        accounts_query = """
        SELECT DISTINCT
            aa.code_store->>%(root_company_id)s as code,
            aa.name,
            aa.account_type,
            CASE 
                WHEN aa.account_type in ('asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable') then 'ACTIVO' 
                WHEN aa.account_type in ('liability_current','liability_non_current','liability_payable') then 'PASIVO' 
                WHEN aa.account_type in ('equity') then 'CAPITAL' 
                WHEN aa.account_type in ('income', 'income_other') then 'INGRESOS'
                WHEN aa.account_type in ('expense') then 'GASTOS'
                WHEN aa.account_type in ('expense_direct_cost') then 'COSTOS'
            END as categoria
        FROM account_account aa
        WHERE aa.code_store ? %(root_company_id)s
        --AND (aa.code_store->>%(root_company_id)s) ~ '^[12345678]'
        AND aa.account_type IN (
            'asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable',
            'liability_current','liability_non_current','liability_payable',
            'equity',
            'income', 'income_other',
            'expense', 'expense_direct_cost'
        )
        --AND not (aa.code_store->>%(root_company_id)s) ~ '^[9]'
        ORDER BY aa.code_store->>%(root_company_id)s"""
        
        return accounts_query
    
    def get_movements_query(self, params):
        """Consulta separada para movimientos de todas las cuentas"""
        move_status_condition = ""
        if params.get('move_status') == 'posted':
            move_status_condition = "AND am.state = 'posted'"
        
        # Solo los apuntes que _process_combined_data usa: hasta date_to y, si no es
        # acumulativo, desde date_from (el saldo anterior se descarta en ese caso).
        date_condition = "AND aml.date <= %(date_to)s"
        if params.get('date_from') and not params.get('acumulativo'):
            date_condition += " AND aml.date >= %(date_from)s"

        # Una fila por cuenta con las sumas del período y del saldo anterior,
        # calculadas en la base de datos (antes venía una fila por cada apunte).
        # Sin date_from todo lo que llega hasta date_to es del período.
        movements_query = """
        SELECT 
            aa.code_store->>%(root_company_id)s as code,
            COALESCE(SUM(aml.debit) FILTER (WHERE %(date_from)s::date IS NULL OR am.date >= %(date_from)s::date), 0) as debe_periodo,
            COALESCE(SUM(aml.credit) FILTER (WHERE %(date_from)s::date IS NULL OR am.date >= %(date_from)s::date), 0) as haber_periodo,
            COALESCE(SUM(aml.debit) FILTER (WHERE am.date < %(date_from)s::date), 0) as debe_previo,
            COALESCE(SUM(aml.credit) FILTER (WHERE am.date < %(date_from)s::date), 0) as haber_previo
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aml.account_id = aa.id
        WHERE aa.account_type IN (
            'asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable',
            'liability_current','liability_non_current','liability_payable',
            'equity',
            'income', 'income_other',
            'expense', 'expense_direct_cost'
        )
        --AND not (aa.code_store->>%(root_company_id)s) ~ '^[9]'
        AND am.company_id IN %(company_id)s
        AND am.date IS NOT NULL
        {move_status_condition}
        {date_condition}
        GROUP BY aa.code_store->>%(root_company_id)s""".format(move_status_condition=move_status_condition,
                                   date_condition=date_condition)
        
        return movements_query

    def execute_query(self, params):
        """Ejecuta consultas separadas y procesa los datos con Python"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Balance de Comprobación with separate queries")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # code_store es JSONB con llave = id de la compañía raíz (root_id)
            root_company_id = raiz_companias(self.env, company_id)
            
            # 1. Obtener cuentas
            accounts_query = self.get_query(params)
            _logger.info("Getting accounts...")
            self.env.cr.execute(accounts_query, {'root_company_id': root_company_id})
            accounts_data = self.env.cr.dictfetchall()
            _logger.info(f"Found {len(accounts_data)} accounts")
            
            if not accounts_data:
                _logger.warning("No se encontraron cuentas")
                return []
            
            # 2. Obtener movimientos
            movements_query = self.get_movements_query(params)
            _logger.info("Getting movements...")
            self.env.cr.execute(movements_query, {
                'company_id': company_id, 'root_company_id': root_company_id,
                'date_from': params.get('date_from') or None, 'date_to': params.get('date_to'),
            })
            movements_data = self.env.cr.dictfetchall()
            _logger.info(f"Found {len(movements_data)} movements")
            
            # 3. Combinar y procesar datos
            processed_data = self._process_combined_data(accounts_data, movements_data, params)
            
            return processed_data
            
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _process_combined_data(self, accounts_data, movements_data, params):
        """Combina cuentas y movimientos, luego procesa"""
        try:
            _logger.info("Processing combined data")
            
            # Crear diccionario de cuentas
            accounts_dict = {}
            for account in accounts_data:
                code = account.get('code', '')
                if code:
                    accounts_dict[code] = {
                        'code': code,
                        'name': account.get('name', ''),
                        'account_type': account.get('account_type', ''),
                        'categoria': account.get('categoria', ''),
                        'debe_periodo': 0.0,
                        'haber_periodo': 0.0,
                        'debe_previo': 0.0,
                        'haber_previo': 0.0,
                    }
            
            # Obtener fechas de parámetros
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            acumulativo = params.get('acumulativo', False)
            
            # Convertir date_to a objeto date si es string
            if isinstance(date_to, str):
                from datetime import datetime
                date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
            
            # Convertir date_from a objeto date si existe y es string
            if date_from and isinstance(date_from, str):
                from datetime import datetime
                date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
            
            _logger.info(f"Date range: {date_from} to {date_to}")
            
            # Sumar los movimientos: cada fila ya trae los totales de una cuenta
            for movement in movements_data:
                code = movement.get('code', '')
                if code not in accounts_dict:
                    continue
                for campo in ('debe_periodo', 'haber_periodo', 'debe_previo', 'haber_previo'):
                    accounts_dict[code][campo] += float(movement.get(campo) or 0)
            
            # Calcular saldos finales
            for code, data in accounts_dict.items():
                categoria = data['categoria']
                
                # Lógica de saldo previo
                if date_from and acumulativo:
                    # Solo calcular saldo previo si hay fecha de inicio y está activado acumulativo
                    if categoria in ['ACTIVO', 'GASTOS', 'COSTOS']:
                        saldo_previo = data['debe_previo'] - data['haber_previo']
                    else:  # PASIVO, CAPITAL, INGRESOS
                        saldo_previo = data['haber_previo'] - data['debe_previo']
                else:
                    # Sin fecha de inicio o sin acumulativo, saldo previo es 0
                    saldo_previo = 0.0
                
                # Cálculo de saldo final
                if categoria in ['ACTIVO', 'GASTOS', 'COSTOS']:
                    saldo_final = saldo_previo + data['debe_periodo'] - data['haber_periodo']
                else:  # PASIVO, CAPITAL, INGRESOS
                    saldo_final = saldo_previo - data['debe_periodo'] + data['haber_periodo']
                
                data['previo'] = saldo_previo
                data['debe'] = data['debe_periodo']
                data['haber'] = data['haber_periodo']
                data['saldo'] = saldo_final
            
            # Filtrar cuentas con movimientos
            filtered_accounts = [
                data for data in accounts_dict.values()
                if (data['debe'] != 0 or data['haber'] != 0 or data['saldo'] != 0)
            ]
            
            _logger.info(f"Filtered to {len(filtered_accounts)} accounts with movements")
            
            # Crear jerarquía
            if filtered_accounts:
                hierarchical_data = self._build_python_hierarchy(filtered_accounts)
                return hierarchical_data
            else:
                _logger.warning("No accounts with movements found")
                return []
                
        except Exception as e:
            _logger.error(f"Error processing combined data: {str(e)}", exc_info=True)
            raise UserError(f"Error procesando datos combinados: {str(e)}")

    def _build_python_hierarchy(self, accounts):
        """Construye la jerarquía usando Python puro para todas las categorías"""
        try:
            _logger.info(f"Building Python hierarchy for {len(accounts)} accounts")
            
            # Ordenar cuentas por código
            accounts.sort(key=lambda x: x['code'])
            
            # Separar por categoría en el orden deseado
            activos = [acc for acc in accounts if acc['categoria'] == 'ACTIVO']
            pasivos = [acc for acc in accounts if acc['categoria'] == 'PASIVO']
            capital = [acc for acc in accounts if acc['categoria'] == 'CAPITAL']
            ingresos = [acc for acc in accounts if acc['categoria'] == 'INGRESOS']
            costos = [acc for acc in accounts if acc['categoria'] == 'COSTOS']
            gastos = [acc for acc in accounts if acc['categoria'] == 'GASTOS']
            
            result = []
            
            # Procesar cada categoría en orden
            categories = [
                (activos, 'ACTIVO'),
                (pasivos, 'PASIVO'),
                (capital, 'CAPITAL'),
                (ingresos, 'INGRESOS'),
                (costos, 'COSTOS'),
                (gastos, 'GASTOS')
            ]
            
            for category_accounts, category_name in categories:
                if category_accounts:
                    category_hierarchy = self._create_category_hierarchy(category_accounts, category_name)
                    result.extend(category_hierarchy)
            
            _logger.info(f"Final hierarchy has {len(result)} items")
            return result
            
        except Exception as e:
            _logger.error(f"Error building Python hierarchy: {str(e)}", exc_info=True)
            # En caso de error, devolver cuentas planas
            for acc in accounts:
                acc['nivel_display'] = 0
                acc['es_total'] = False
            return accounts

    def _create_category_hierarchy(self, accounts, category_name):
        """Crea jerarquía para una categoría específica"""
        hierarchy = []
        
        # Obtener códigos únicos de diferentes niveles
        level_1_codes = set()
        level_2_codes = set()
        level_3_codes = set()
        
        for acc in accounts:
            code = acc['code']
            if len(code) >= 1:
                level_1_codes.add(code[0])
            if len(code) >= 2:
                level_2_codes.add(code[:2])
            if len(code) >= 3:
                level_3_codes.add(code[:3])
        
        # Procesar nivel 1 (cuentas principales)
        for l1_code in sorted(level_1_codes):
            l1_accounts = [acc for acc in accounts if acc['code'].startswith(l1_code)]
            
            if l1_accounts:
                # Crear cuenta principal de nivel 1
                l1_total = self._calculate_level_total(l1_accounts)
                l1_account = self._get_or_create_parent_account(l1_code, l1_accounts[0], l1_total)
                l1_account['nivel_display'] = 0
                l1_account['es_total'] = True
                hierarchy.append(l1_account)
                
                # Procesar nivel 2
                l2_codes_for_l1 = sorted([code for code in level_2_codes if code.startswith(l1_code) and len(code) == 2])
                
                for l2_code in l2_codes_for_l1:
                    l2_accounts = [acc for acc in l1_accounts if acc['code'].startswith(l2_code)]
                    
                    if l2_accounts:
                        # Verificar si hay cuentas de nivel 3
                        has_level_3 = any(len(acc['code']) > 2 for acc in l2_accounts)
                        
                        if has_level_3:
                            # Crear cuenta padre de nivel 2
                            l2_total = self._calculate_level_total(l2_accounts)
                            l2_account = self._get_or_create_parent_account(l2_code, l2_accounts[0], l2_total)
                            l2_account['nivel_display'] = 1
                            l2_account['es_total'] = True
                            hierarchy.append(l2_account)
                            
                            # Agregar cuentas de detalle de nivel 3+
                            detail_accounts = [acc for acc in l2_accounts if len(acc['code']) > 2]
                            for acc in sorted(detail_accounts, key=lambda x: x['code']):
                                acc['nivel_display'] = 2
                                acc['es_total'] = False
                                hierarchy.append(acc)
                        else:
                            # Solo hay cuentas de nivel 2, agregar como detalle
                            for acc in sorted(l2_accounts, key=lambda x: x['code']):
                                acc['nivel_display'] = 1
                                acc['es_total'] = False
                                hierarchy.append(acc)
                
                # Agregar cuentas de nivel 1 que no tienen subcuentas
                l1_direct = [acc for acc in l1_accounts if len(acc['code']) == 1]
                for acc in sorted(l1_direct, key=lambda x: x['code']):
                    acc['nivel_display'] = 1
                    acc['es_total'] = False
                    hierarchy.append(acc)
        
        return hierarchy

    def _calculate_level_total(self, accounts):
        """Calcula el total para un grupo de cuentas"""
        total_data = {
            'debe': sum(float(acc.get('debe', 0)) for acc in accounts),
            'haber': sum(float(acc.get('haber', 0)) for acc in accounts),
            'saldo': sum(float(acc.get('saldo', 0)) for acc in accounts),
            'previo': sum(float(acc.get('previo', 0)) for acc in accounts)
        }
        return total_data

    def _get_or_create_parent_account(self, code, sample_account, totals):
        """Crea una cuenta padre basada en una cuenta de muestra"""
        parent_account = {
            'code': code,
            'name': self._get_parent_name(code, sample_account),
            'account_type': sample_account.get('account_type', ''),
            'categoria': sample_account.get('categoria', ''),
            'debe': totals['debe'],
            'haber': totals['haber'],
            'saldo': totals['saldo'],
            'previo': totals['previo']
        }
        return parent_account

    def _get_parent_name(self, code, sample_account):
        """Obtiene el nombre de la cuenta padre desde account_group"""
        try:
            # Buscar el grupo de cuenta que coincida con el código
            query = """
            SELECT name 
            FROM account_group 
            WHERE code_prefix_start = %s 
            ORDER BY code_prefix_start 
            LIMIT 1
            """
            self.env.cr.execute(query, (code,))
            result = self.env.cr.fetchone()
            
            if result and result[0]:
                group_name = result[0]
                # Si el nombre es un diccionario (traducido), extraer el valor
                if isinstance(group_name, dict):
                    return group_name.get('es_ES', str(group_name))
                return str(group_name)
        
        except Exception as e:
            _logger.warning(f"Error getting group name for code {code}: {str(e)}")
        
        # Si no se encuentra en account_group, usar el nombre de la cuenta de muestra
        sample_name = sample_account.get('name', '')
        if isinstance(sample_name, dict):
            return sample_name.get('es_ES', str(sample_name))
        return str(sample_name)

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato vertical jerárquico"""
        
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Balance de Comprobación"
            
            # Crear balance en formato vertical
            self._create_vertical_balance(ws, data, params or {})
            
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

    def _create_vertical_balance(self, worksheet, data, params):
        """Crea balance de comprobación en formato vertical"""
        
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10, color='FFFFFF')
        total_font = Font(bold=True, size=10)
        detail_font = Font(size=9)
        category_font = Font(bold=True, size=11)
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
        worksheet.merge_cells('A1:G1')
        cell = worksheet['A1']
        cell.value = company_name
        cell.font = title_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Título del reporte con fechas
        date_from = params.get('date_from')
        date_to = params.get('date_to', '')
        
        if date_from and date_to:
            try:
                date_from_str = self._format_date_spanish(date_from)
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Balance de Comprobación del {date_from_str} al {date_to_str}"
            except:
                report_title = f"Balance de Comprobación del {date_from} al {date_to}"
        elif date_to:
            try:
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Balance de Comprobación al {date_to_str}"
            except:
                report_title = f"Balance de Comprobación al {date_to}"
        else:
            report_title = "Balance de Comprobación"
            
        worksheet.merge_cells('A2:G2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        current_row = 4
        
        # Encabezados de columnas
        headers = ['Código', 'Cuenta', 'Saldo Anterior', 'Debe', 'Haber', 'Saldo Actual', 'Categoría']
        for col, header in enumerate(headers, 1):
            cell = worksheet.cell(row=current_row, column=col, value=header)
            cell.font = header_font
            cell.border = border_thin
            cell.fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        current_row += 1
        
        # Separar datos por categoría y escribir en orden
        categories_order = ['ACTIVO', 'PASIVO', 'CAPITAL', 'INGRESOS', 'COSTOS', 'GASTOS']
        category_totals = {}
        
        for category in categories_order:
            category_data = [row for row in data if row.get('categoria') == category]
            
            if category_data:
                # Escribir título de categoría
                cell = worksheet.cell(row=current_row, column=1, value=f"--- {category} ---")
                cell.font = category_font
                worksheet.merge_cells(f'A{current_row}:G{current_row}')
                current_row += 1
                
                # Escribir cuentas de la categoría
                category_total_debe = 0
                category_total_haber = 0
                category_total_saldo = 0
                category_total_previo = 0
                
                for account in category_data:
                    self._write_account_row_vertical(worksheet, account, current_row, total_font, detail_font)
                    
                    # Acumular totales de categoría
                    try:
                        nivel_display = account.get('nivel_display', 0)
                        es_total = account.get('es_total', False)
                        
                        # Solo sumar las cuentas padre de nivel 1 (1 dígito)
                        if nivel_display == 0 and es_total:
                            category_total_debe += float(account.get('debe', 0) or 0)
                            category_total_haber += float(account.get('haber', 0) or 0)
                            category_total_saldo += float(account.get('saldo', 0) or 0)
                            category_total_previo += float(account.get('previo', 0) or 0)
                    except:
                        pass
                    
                    current_row += 1
                
                # Escribir total de categoría
                cell = worksheet.cell(row=current_row, column=2, value=f"TOTAL {category}")
                cell.font = Font(bold=True, size=10)
                
                cell = worksheet.cell(row=current_row, column=3, value=category_total_previo)
                cell.font = Font(bold=True, size=10)
                cell.number_format = '$ #,##0.00'
                
                cell = worksheet.cell(row=current_row, column=4, value=category_total_debe)
                cell.font = Font(bold=True, size=10)
                cell.number_format = '$ #,##0.00'
                
                cell = worksheet.cell(row=current_row, column=5, value=category_total_haber)
                cell.font = Font(bold=True, size=10)
                cell.number_format = '$ #,##0.00'
                
                cell = worksheet.cell(row=current_row, column=6, value=category_total_saldo)
                cell.font = Font(bold=True, size=10)
                cell.number_format = '$ #,##0.00'
                
                # Guardar totales para el gran total
                category_totals[category] = {
                    'debe': category_total_debe,
                    'haber': category_total_haber,
                    'saldo': category_total_saldo,
                    'previo': category_total_previo
                }
                
                current_row += 2  # Espacio entre categorías
        
        # Gran total
        current_row += 1
        cell = worksheet.cell(row=current_row, column=2, value="GRAN TOTAL")
        cell.font = Font(bold=True, size=12)
        
        grand_total_previo = sum(cat['previo'] for cat in category_totals.values())
        grand_total_debe = sum(cat['debe'] for cat in category_totals.values())
        grand_total_haber = sum(cat['haber'] for cat in category_totals.values())
        grand_total_saldo = sum(cat['saldo'] for cat in category_totals.values())
        
        cell = worksheet.cell(row=current_row, column=3, value=grand_total_previo)
        cell.font = Font(bold=True, size=12)
        cell.number_format = '$ #,##0.00'
        
        cell = worksheet.cell(row=current_row, column=4, value=grand_total_debe)
        cell.font = Font(bold=True, size=12)
        cell.number_format = '$ #,##0.00'
        
        cell = worksheet.cell(row=current_row, column=5, value=grand_total_haber)
        cell.font = Font(bold=True, size=12)
        cell.number_format = '$ #,##0.00'
        
        cell = worksheet.cell(row=current_row, column=6, value=grand_total_saldo)
        cell.font = Font(bold=True, size=12)
        cell.number_format = '$ #,##0.00'
        
        # Espacio antes de firmas
        current_row += 3
        
        # Sección de firmas
        self._add_signature_section_vertical(worksheet, current_row, params)
        
        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 12  # Código
        worksheet.column_dimensions['B'].width = 40  # Cuenta
        worksheet.column_dimensions['C'].width = 15  # Saldo Anterior
        worksheet.column_dimensions['D'].width = 15  # Debe
        worksheet.column_dimensions['E'].width = 15  # Haber
        worksheet.column_dimensions['F'].width = 15  # Saldo Actual
        worksheet.column_dimensions['G'].width = 12  # Categoría
        
        # Congelar paneles
        worksheet.freeze_panes = 'A5'
    
    def _write_account_row_vertical(self, worksheet, account, row, total_font, detail_font):
        """Escribe una fila de cuenta en formato vertical"""
        if not account:
            return
            
        nivel = account.get('nivel_display', 0)
        es_total = account.get('es_total', False)
        
        # Indentación basada en nivel
        indent = "  " * nivel
        
        # Nombre de cuenta
        account_name = account.get('name', '')
        if isinstance(account_name, dict):
            account_name = account_name.get('es_ES', str(account_name))
        
        account_display = f"{indent}{account_name}"
        
        # Aplicar formato según el tipo
        font = total_font if es_total else detail_font
        
        # Escribir datos
        try:
            code = account.get('code', '')
            previo = float(account.get('previo', 0) or 0)
            debe = float(account.get('debe', 0) or 0)
            haber = float(account.get('haber', 0) or 0)
            saldo = float(account.get('saldo', 0) or 0)
            categoria = account.get('categoria', '')
        except:
            code = account.get('code', '')
            previo = debe = haber = saldo = 0.0
            categoria = account.get('categoria', '')
        
        # Código
        cell = worksheet.cell(row=row, column=1, value=code)
        cell.font = font
        
        # Nombre
        cell = worksheet.cell(row=row, column=2, value=account_display)
        cell.font = font
        
        # Saldo Anterior
        if previo != 0:
            cell = worksheet.cell(row=row, column=3, value=previo)
            cell.number_format = '$ #,##0.00'
            cell.font = font
        
        # Debe
        if debe != 0:
            cell = worksheet.cell(row=row, column=4, value=debe)
            cell.number_format = '$ #,##0.00'
            cell.font = font
        
        # Haber
        if haber != 0:
            cell = worksheet.cell(row=row, column=5, value=haber)
            cell.number_format = '$ #,##0.00'
            cell.font = font
        
        # Saldo Actual
        if saldo != 0:
            cell = worksheet.cell(row=row, column=6, value=saldo)
            cell.number_format = '$ #,##0.00'
            cell.font = font
        
        # Categoría
        cell = worksheet.cell(row=row, column=7, value=categoria)
        cell.font = Font(size=8)
    
    def _add_signature_section_vertical(self, worksheet, start_row, params):
        """Agrega la sección de firmas en formato vertical"""
        
        # Líneas de firma
        signature_row = start_row
        
        # Representante Legal
        cell = worksheet.cell(row=signature_row, column=2, value="_" * 30)
        cell.alignment = Alignment(horizontal='center')
        
        # Contador
        cell = worksheet.cell(row=signature_row, column=4, value="_" * 30)
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor
        cell = worksheet.cell(row=signature_row, column=6, value="_" * 30)
        cell.alignment = Alignment(horizontal='center')
        
        # Nombres/títulos debajo de las líneas
        names_row = signature_row + 1
        
        representante = params.get('representante', 'Representante Legal')
        contador = params.get('contador', 'Contador')
        auditor = params.get('auditor', 'Auditor')
        
        cell = worksheet.cell(row=names_row, column=2, value=representante)
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=names_row, column=4, value=contador)
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=names_row, column=6, value=auditor)
        cell.alignment = Alignment(horizontal='center')
        
        # Títulos de los roles
        roles_row = names_row + 1
        
        cell = worksheet.cell(row=roles_row, column=2, value="Representante Legal")
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=roles_row, column=4, value="Contador")
        cell.alignment = Alignment(horizontal='center')
        
        cell = worksheet.cell(row=roles_row, column=6, value="Auditor")
        cell.alignment = Alignment(horizontal='center')

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos del balance de comprobación"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = ['categoria', 'code', 'name', 'account_type', 'nivel_display', 'es_total', 'previo', 'debe', 'haber', 'saldo']
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = ['Categoría', 'Código', 'Nombre Cuenta', 'Tipo Cuenta', 'Nivel', 'Es Total', 'Saldo Anterior', 'Debe', 'Haber', 'Saldo Actual']
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')