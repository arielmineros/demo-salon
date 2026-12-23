# models/reports/anexos_balance.py

from .base_report import BaseReport, ids_companias, nombre_companias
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

class AnexosBalance(BaseReport):
    report_name = 'anexos_balance'
    report_title = 'Anexos al Balance'
    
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
            }
        }

    def get_query(self, params):
        """Esta función ya no se usa"""
        return ""

    def get_cuentas_detalle(self, params):
        """Obtiene movimientos de cuentas individuales (account.account)"""
        company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
        move_status = params.get('move_status')
        date_from = params.get('date_from')
        date_to = params.get('date_to')
        acumulativo = params.get('acumulativo', False)
        
        date_from = date_from or None
        move_condition = 'posted' if move_status == 'posted' else False

        _logger.info("="*80)
        _logger.info("OBTENIENDO CUENTAS DE DETALLE (account.account)")
        _logger.info("="*80)

        # Domain base - todas las cuentas
        base_domain = [
            ('move_id.company_id', 'in', company_id),
        ]
        
        if move_condition:
            base_domain.append(('move_id.state', '=', move_condition))

        # Convertir fechas
        if isinstance(date_to, str):
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
        if date_from and isinstance(date_from, str):
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()

        # 1. Obtener TODOS los movimientos hasta date_to
        all_domain = base_domain.copy()
        all_domain.append(('move_id.date', '<=', date_to))
        
        all_lines = self.env['account.move.line'].search(all_domain)
        _logger.info(f"Encontradas {len(all_lines)} líneas de movimiento totales")

        # 2. Procesar por cuenta individual
        totales_por_cuenta = {}
        
        for linea in all_lines:
            cuenta = linea.account_id
            if not cuenta:
                continue

            # Determinar categoría según account_type
            acct_type = cuenta.account_type
            if acct_type in ('asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable'):
                categoria = "ACTIVO"
            elif acct_type in ('liability_current','liability_non_current','liability_payable'):
                categoria = "PASIVO"
            elif acct_type == 'equity':
                categoria = "CAPITAL"
            elif acct_type == 'income':
                categoria = "INGRESOS"
            elif acct_type == 'expense':
                categoria = "GASTOS"
            elif acct_type == 'expense_direct_cost':
                categoria = "COSTOS"
            else:
                categoria = "OTRO"

            # Inicializar cuenta si no existe
            if cuenta.id not in totales_por_cuenta:
                totales_por_cuenta[cuenta.id] = {
                    'debit_periodo': 0.0, 'credit_periodo': 0.0,
                    'debit_previo': 0.0, 'credit_previo': 0.0,
                    'categoria': categoria,
                    'cuenta': cuenta,
                    'group_id': cuenta.group_id.id if cuenta.group_id else None,
                }

            # Clasificar por fecha
            move_date = linea.move_id.date
            if date_from and move_date < date_from:
                totales_por_cuenta[cuenta.id]['debit_previo'] += linea.debit
                totales_por_cuenta[cuenta.id]['credit_previo'] += linea.credit
            elif date_from is None or move_date >= date_from:
                totales_por_cuenta[cuenta.id]['debit_periodo'] += linea.debit
                totales_por_cuenta[cuenta.id]['credit_periodo'] += linea.credit

        _logger.info(f"Procesadas {len(totales_por_cuenta)} cuentas con movimientos")

        # 3. Construir resultado
        resultado = []
        
        for cuenta_id, data in totales_por_cuenta.items():
            cuenta = data['cuenta']
            categoria = data['categoria']
            
            vals = {
                'debit_periodo': data['debit_periodo'],
                'credit_periodo': data['credit_periodo'],
                'debit_previo': data['debit_previo'],
                'credit_previo': data['credit_previo']
            }
            
            saldo_data = self._calculate_balance_with_dates(vals, categoria, params)
            saldo = saldo_data['saldo']
            
            # Solo incluir si tiene saldo
            if abs(saldo) > 0.01:
                resultado.append({
                    'account_id': cuenta.id,
                    'group_id': data['group_id'],
                    'code': cuenta.code,
                    'name': cuenta.name,
                    'debe': saldo_data['debe'],
                    'haber': saldo_data['haber'],
                    'saldo': saldo,
                    'previo': saldo_data['previo'],
                    'categoria': categoria,
                    'tipo': 'account',  # Marcar como cuenta de detalle
                })

        _logger.info(f"Resultado: {len(resultado)} cuentas con movimientos")
        return resultado

    def get_cuentas_mayores(self, params):
        """Obtiene grupos de cuentas (account.group) - SIN calcular saldo directo, solo estructura"""
        company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
        
        _logger.info("="*80)
        _logger.info("OBTENIENDO ESTRUCTURA DE GRUPOS (account.group)")
        _logger.info("="*80)

        # Obtener TODOS los grupos del sistema
        all_groups = self.env['account.group'].search([], order="code_prefix_start asc")
        
        resultado = []
        
        for grupo in all_groups:
            # Solo agregar estructura, sin calcular saldos aún
            resultado.append({
                'group_id': grupo.id,
                'code': grupo.code_prefix_start,
                'name': grupo.name,
                'parent_id': grupo.parent_id.id if grupo.parent_id else None,
                'nivel': grupo.nivel if hasattr(grupo, 'nivel') and grupo.nivel else len(grupo.code_prefix_start),
                'tipo': 'group',
            })

        _logger.info(f"Estructura: {len(resultado)} grupos totales")
        return resultado

    def _calculate_balance_with_dates(self, vals, categoria, params):
        """Calcula saldos según la categoría de cuenta"""
        date_from = params.get('date_from')
        acumulativo = params.get('acumulativo', False)
        
        debe_periodo = vals['debit_periodo']
        haber_periodo = vals['credit_periodo']
        debe_previo = vals['debit_previo']
        haber_previo = vals['credit_previo']
        
        # Lógica de saldo previo
        if date_from and acumulativo:
            if categoria in ['ACTIVO', 'GASTOS', 'COSTOS']:
                saldo_previo = debe_previo - haber_previo
            else:  # PASIVO, CAPITAL, INGRESOS
                saldo_previo = haber_previo - debe_previo
        else:
            saldo_previo = 0.0
        
        # Cálculo de saldo final
        if categoria in ['ACTIVO', 'GASTOS', 'COSTOS']:
            saldo_final = saldo_previo + debe_periodo - haber_periodo
        else:  # PASIVO, CAPITAL, INGRESOS
            saldo_final = saldo_previo - debe_periodo + haber_periodo
        
        return {
            'previo': saldo_previo,
            'debe': debe_periodo,
            'haber': haber_periodo,
            'saldo': saldo_final
        }

    def execute_query(self, params):
        """Ejecuta la consulta combinando grupos y cuentas de detalle"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Anexos al Balance")
            
            # Validar parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # 1. Obtener grupos (cuentas mayores)
            grupos = self.get_cuentas_mayores(params)
            _logger.info(f"Obtenidos {len(grupos)} grupos")
            
            # 2. Obtener cuentas de detalle
            cuentas = self.get_cuentas_detalle(params)
            _logger.info(f"Obtenidas {len(cuentas)} cuentas de detalle")
            
            # 3. Combinar y construir jerarquía
            combined_data = self._build_combined_hierarchy(grupos, cuentas, params)
            
            return combined_data
            
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")

    def _build_combined_hierarchy(self, grupos, cuentas, params):
        """Construye jerarquía combinada - Sumatorias basadas SOLO en cuentas de detalle"""
        try:
            _logger.info("="*80)
            _logger.info("CONSTRUYENDO JERARQUÍA COMBINADA")
            _logger.info(f"Grupos estructura: {len(grupos)}, Cuentas detalle: {len(cuentas)}")
            _logger.info("="*80)
            
            # Crear diccionarios
            grupos_dict = {g['group_id']: g for g in grupos}
            cuentas_por_grupo = {}
            
            # Determinar categoría de cada cuenta y agrupar por grupo
            for cuenta in cuentas:
                group_id = cuenta.get('group_id')
                if group_id:
                    if group_id not in cuentas_por_grupo:
                        cuentas_por_grupo[group_id] = []
                    cuentas_por_grupo[group_id].append(cuenta)
            
            # Determinar categoría de cada grupo basándose en sus cuentas
            for group_id, grupo in grupos_dict.items():
                categoria = None
                
                # Buscar en cuentas directas
                if group_id in cuentas_por_grupo:
                    for cuenta in cuentas_por_grupo[group_id]:
                        categoria = cuenta.get('categoria')
                        if categoria:
                            break
                
                # Si no tiene cuentas directas, buscar en descendientes
                if not categoria:
                    for cuenta in cuentas:
                        cuenta_group_id = cuenta.get('group_id')
                        if cuenta_group_id and cuenta_group_id in grupos_dict:
                            if self._is_descendant_of_dict(grupos_dict[cuenta_group_id], group_id, grupos_dict):
                                categoria = cuenta.get('categoria')
                                if categoria:
                                    break
                
                grupo['categoria'] = categoria or 'OTRO'
            
            # Calcular nivel_display
            for grupo in grupos_dict.values():
                grupo['nivel_display'] = self._calculate_display_level_for_group(grupo, grupos_dict)
            
            # CALCULAR SUMATORIAS: Sumar SOLO cuentas de detalle
            for group_id, grupo in grupos_dict.items():
                sumatoria = 0.0
                
                # Recorrer TODAS las cuentas de detalle
                for cuenta in cuentas:
                    cuenta_group_id = cuenta.get('group_id')
                    
                    if cuenta_group_id == group_id:
                        # Cuenta pertenece directamente a este grupo
                        sumatoria += cuenta.get('saldo', 0.0)
                    elif cuenta_group_id in grupos_dict:
                        # Verificar si la cuenta pertenece a un grupo descendiente
                        if self._is_descendant_of_dict(grupos_dict[cuenta_group_id], group_id, grupos_dict):
                            sumatoria += cuenta.get('saldo', 0.0)
                
                grupo['sumatoria'] = sumatoria
            
            # Filtrar grupos que no tienen movimientos (sumatoria = 0) ni cuentas
            grupos_con_datos = []
            for grupo in grupos_dict.values():
                group_id = grupo['group_id']
                tiene_cuentas = group_id in cuentas_por_grupo and len(cuentas_por_grupo[group_id]) > 0
                tiene_sumatoria = abs(grupo.get('sumatoria', 0.0)) > 0.01
    
                # Incluir si tiene cuentas directas CON SALDO o sumatoria diferente de cero
                if tiene_cuentas or tiene_sumatoria:
                    grupos_con_datos.append(grupo)
            
            _logger.info(f"Grupos con datos: {len(grupos_con_datos)} de {len(grupos_dict)}")
            
            # Ordenar por código
            grupos_con_datos.sort(key=lambda x: x['code'])
            
            # Construir resultado final
            resultado = []
            
            for grupo in grupos_con_datos:
                # Agregar el grupo
                grupo_item = {
                    'code': grupo['code'],
                    'name': grupo['name'],
                    'saldo': grupo.get('sumatoria', 0),  # Mostrar sumatoria en columna saldo
                    'categoria': grupo['categoria'],
                    'nivel': grupo['nivel'],
                    'nivel_display': grupo['nivel_display'],
                    'tipo': 'group',
                    'es_total': True
                }
                resultado.append(grupo_item)
                
                # Agregar cuentas de detalle que pertenecen directamente a este grupo
                group_id = grupo['group_id']
                if group_id in cuentas_por_grupo:
                    cuentas_del_grupo = sorted(cuentas_por_grupo[group_id], key=lambda x: x['code'])
                    
                    for cuenta in cuentas_del_grupo:
                        cuenta_item = {
                            'code': cuenta['code'],
                            'name': cuenta['name'],
                            'saldo': cuenta['saldo'],  # Saldo propio de la cuenta
                            'categoria': cuenta['categoria'],
                            'nivel': len(cuenta['code']),
                            'nivel_display': grupo['nivel_display'] + 1,
                            'tipo': 'account',
                            'es_total': False
                        }
                        resultado.append(cuenta_item)
            
            _logger.info(f"Jerarquía final: {len(resultado)} items")
            return resultado
            
        except Exception as e:
            _logger.error(f"Error building hierarchy: {str(e)}", exc_info=True)
            return []
    
    def _is_descendant_of_dict(self, child_group, ancestor_id, groups_dict):
        """Verifica si child_group es descendiente de ancestor_id usando diccionario"""
        current_group = child_group
        depth = 0
    
        while current_group and current_group.get('parent_id') and depth < 10:
            if current_group.get('parent_id') == ancestor_id:
                return True
            parent_id = current_group.get('parent_id')
            current_group = groups_dict.get(parent_id)
            depth += 1
    
        return False

    def _calculate_display_level_for_group(self, group, groups_dict):
        """Calcula el nivel de display basado en la jerarquía parent_id"""
        level = 0
        parent_id = group.get('parent_id')
        
        while parent_id and level < 10:
            level += 1
            parent_group = groups_dict.get(parent_id)
            if parent_group:
                parent_id = parent_group.get('parent_id')
            else:
                break
        
        return level

    def generate_excel(self, data, params=None):
        """Genera Excel con formato de anexos al balance"""
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            wb = Workbook()
            ws = wb.active
            ws.title = "Anexos al Balance"
            
            # Separar por categoría
            activo_data = [row for row in data if row.get('categoria') == 'ACTIVO']
            pasivo_data = [row for row in data if row.get('categoria') == 'PASIVO']
            capital_data = [row for row in data if row.get('categoria') == 'CAPITAL']
            ingresos_data = [row for row in data if row.get('categoria') == 'INGRESOS']
            gastos_data = [row for row in data if row.get('categoria') == 'GASTOS']
            costos_data = [row for row in data if row.get('categoria') == 'COSTOS']
            
            # Crear reporte
            self._create_anexos_report(ws, activo_data, pasivo_data, capital_data, 
                                      ingresos_data, gastos_data, costos_data, params or {})
            
            # Guardar
            output = BytesIO()
            wb.save(output)
            output.seek(0)
            
            return output.getvalue()
            
        except Exception as e:
            _logger.error(f"Error generating Excel: {str(e)}", exc_info=True)
            raise UserError(f"Error al generar el archivo Excel: {str(e)}")

    def execute_query_with_params(self, params):
        """Ejecuta la consulta y guarda parámetros"""
        self._params = params
        return self.execute_query(params)

    def generate_excel_with_params(self, data):
        """Wrapper que pasa parámetros guardados"""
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

    def _create_anexos_report(self, worksheet, activo_data, pasivo_data, capital_data,
                             ingresos_data, gastos_data, costos_data, params):
        """Crea el reporte de anexos con formato vertical - 5 COLUMNAS (A-E)"""
        
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10)
        group_font = Font(bold=True, size=10)
        account_font = Font(size=9)
        section_font = Font(bold=True, size=12)
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'), 
                           top=Side(style='thin'), bottom=Side(style='thin'))
        
        # Obtener información de la empresa
        company_name = "Empresa"
        if params.get('company_id'):
            try:
                company_name = nombre_companias(self.env, params['company_id'])
            except:
                pass
        
        # Encabezado
        worksheet.merge_cells('A1:E1')
        cell = worksheet['A1']
        cell.value = company_name
        cell.font = title_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Título del reporte
        date_from = params.get('date_from')
        date_to = params.get('date_to', '')
        
        if date_from and date_to:
            try:
                date_from_str = self._format_date_spanish(date_from)
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Anexos al Balance al {date_to_str}"
            except:
                report_title = f"Anexos al Balance al {date_to}"
        elif date_to:
            try:
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Anexos al Balance al {date_to_str}"
            except:
                report_title = f"Anexos al Balance al {date_to}"
        else:
            report_title = "Anexos al Balance"
            
        worksheet.merge_cells('A2:E2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        current_row = 4
        
        # === SECCIÓN ACTIVO + GASTOS ===
        total_activos = 0.0
        
        # ACTIVO
        if activo_data:
            cell = worksheet.cell(row=current_row, column=1, value="ACTIVO")
            cell.font = section_font
            current_row += 1
            
            for item in activo_data:
                self._write_anexo_row(worksheet, item, current_row, group_font, account_font)
                # Sumar solo cuentas de nivel 1 (grupos)
                if item.get('tipo') == 'group' and item.get('nivel') == 1:
                    total_activos += abs(float(item.get('saldo', 0) or 0))
                current_row += 1
            
            current_row += 1  # Espacio
        
        # GASTOS
        if gastos_data:
            cell = worksheet.cell(row=current_row, column=1, value="GASTOS")
            cell.font = section_font
            current_row += 1
            
            for item in gastos_data:
                self._write_anexo_row(worksheet, item, current_row, group_font, account_font)
                # Sumar solo cuentas de nivel 1 (grupos)
                if item.get('tipo') == 'group' and item.get('nivel') == 1:
                    total_activos += abs(float(item.get('saldo', 0) or 0))
                current_row += 1
            
            current_row += 1  # Espacio
        
        # COSTOS
        if costos_data:
            cell = worksheet.cell(row=current_row, column=1, value="COSTOS")
            cell.font = section_font
            current_row += 1
            
            for item in costos_data:
                self._write_anexo_row(worksheet, item, current_row, group_font, account_font)
                # Sumar solo cuentas de nivel 1 (grupos)
                if item.get('tipo') == 'group' and item.get('nivel') == 1:
                    total_activos += abs(float(item.get('saldo', 0) or 0))
                current_row += 1
            
            current_row += 1  # Espacio
        
        # TOTAL ACTIVOS
        if total_activos > 0:
            cell = worksheet.cell(row=current_row, column=1, value="TOTALES ACTIVOS")
            cell.font = Font(bold=True, size=11, color='000000')
            
            cell = worksheet.cell(row=current_row, column=5, value=total_activos)  # Columna E
            cell.font = Font(bold=True, size=11, color='000000')
            cell.number_format = '$ #,##0.00'
            
            current_row += 2  # Espacio adicional
        
        # === SECCIÓN PASIVO + CAPITAL + INGRESOS ===
        total_pasivos = 0.0
        
        # PASIVO
        if pasivo_data:
            cell = worksheet.cell(row=current_row, column=1, value="PASIVO")
            cell.font = section_font
            current_row += 1
            
            for item in pasivo_data:
                self._write_anexo_row(worksheet, item, current_row, group_font, account_font)
                # Sumar solo cuentas de nivel 1 (grupos)
                if item.get('tipo') == 'group' and item.get('nivel') == 1:
                    total_pasivos += abs(float(item.get('saldo', 0) or 0))
                current_row += 1
            
            current_row += 1  # Espacio
        
        # CAPITAL
        if capital_data:
            cell = worksheet.cell(row=current_row, column=1, value="CAPITAL")
            cell.font = section_font
            current_row += 1
            
            for item in capital_data:
                self._write_anexo_row(worksheet, item, current_row, group_font, account_font)
                # Sumar solo cuentas de nivel 1 (grupos)
                if item.get('tipo') == 'group' and item.get('nivel') == 1:
                    total_pasivos += abs(float(item.get('saldo', 0) or 0))
                current_row += 1
            
            current_row += 1  # Espacio
        
        # INGRESOS
        if ingresos_data:
            cell = worksheet.cell(row=current_row, column=1, value="INGRESOS")
            cell.font = section_font
            current_row += 1
            
            for item in ingresos_data:
                self._write_anexo_row(worksheet, item, current_row, group_font, account_font)
                # Sumar solo cuentas de nivel 1 (grupos)
                if item.get('tipo') == 'group' and item.get('nivel') == 1:
                    total_pasivos += abs(float(item.get('saldo', 0) or 0))
                current_row += 1
            
            current_row += 1  # Espacio
        
        # TOTAL PASIVOS
        if total_pasivos > 0:
            cell = worksheet.cell(row=current_row, column=1, value="TOTALES PASIVOS")
            cell.font = Font(bold=True, size=11, color='000000')
            
            cell = worksheet.cell(row=current_row, column=5, value=total_pasivos)  # Columna E
            cell.font = Font(bold=True, size=11, color='000000')
            cell.number_format = '$ #,##0.00'
            
            current_row += 2  # Espacio adicional
        
        
        # Ajustar anchos - 5 columnas
        worksheet.column_dimensions['A'].width = 50  # Cuenta (más ancha)
        worksheet.column_dimensions['B'].width = 18  # Detalle
        worksheet.column_dimensions['C'].width = 18  # Nivel 3-4
        worksheet.column_dimensions['D'].width = 18  # Nivel 2
        worksheet.column_dimensions['E'].width = 18  # Nivel 1
        
        worksheet.freeze_panes = 'A4'

    def _write_anexo_row(self, worksheet, item, row, group_font, account_font):
        """Escribe una fila del anexo - 5 COLUMNAS con saldos según nivel"""
        if not item:
            return
    
        tipo = item.get('tipo', 'account')
        nivel_display = item.get('nivel_display', 0)
        nivel = item.get('nivel', 0)  # Nivel basado en longitud del código
        saldo = float(item.get('saldo', 0) or 0)
    
        # NO ESCRIBIR si es una cuenta (no grupo) con saldo cero
        if tipo == 'account' and abs(saldo) < 0.01:
            return
    
        # Determinar font y formato
        if tipo == 'group':
            font = group_font
            indent = "  " * nivel_display
        else:  # account
            font = account_font
            indent = "    " * nivel_display  # Más indentación para cuentas
    
        # Nombre de cuenta/grupo
        name = item.get('name', '')
        if isinstance(name, dict):
            name = name.get('es_ES', str(name))
    
        display_name = f"{indent}{item.get('code', '')} {name}"
    
        # Escribir nombre (columna 1)
        cell = worksheet.cell(row=row, column=1, value=display_name)
        cell.font = font
    
        # Determinar en qué columna escribir el saldo según el tipo y nivel
        if abs(saldo) > 0.01:  # Solo mostrar si el saldo es significativo
            if tipo == 'group':
                # Para grupos, usar el nivel del campo 'nivel'
                if nivel == 1:
                    saldo_col = 5  # Columna E - Nivel 1
                elif nivel == 2:
                    saldo_col = 4  # Columna D - Nivel 2
                elif nivel in [3, 4]:
                    saldo_col = 3  # Columna C - Nivel 3-4
                else:
                    saldo_col = 2  # Columna B - Otros niveles
            else:  # tipo == 'account'
                # Las cuentas de detalle siempre van en columna B
                saldo_col = 2  # Columna B - Detalle
            
            cell = worksheet.cell(row=row, column=saldo_col, value=abs(saldo))
            cell.number_format = '$ #,##0.00'
            cell.font = font

    def generate_csv(self, data):
        """Genera CSV con datos de anexos"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = ['categoria', 'code', 'name', 'tipo', 'nivel', 'nivel_display', 'saldo']
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = ['Categoría', 'Código', 'Nombre', 'Tipo', 'Nivel', 'Nivel Display', 'Saldo']
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')