# models/reports/libro_diario.py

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

class LibroGeneral(BaseReport):
    report_name = 'libro_diario_general'
    report_title = 'Libro Diario General'
    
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
        }

    def get_query(self, params):
        """Método requerido por la clase base - ya no se usa"""
        return ""

    def _get_account_groups_with_movements(self, params):
        """Obtiene grupos de cuentas con movimientos usando ORM - adaptado de balance_general"""
        company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
        move_status = params.get('move_status')
        date_from = params.get('date_from')
        date_to = params.get('date_to')
        cuenta_desde = params.get('cuenta_desde', '1')
        cuenta_hasta = params.get('cuenta_hasta', '9')
        nivel = params.get('nivel', 3)
        
        # Normalizar date_from
        date_from = date_from or None
        move_condition = 'posted' if move_status == 'posted' else False

        _logger.info("="*80)
        _logger.info("OBTENIENDO GRUPOS DE CUENTAS PARA LIBRO DIARIO")
        _logger.info(f"Parámetros: company_id={company_id}, date_from={date_from}, date_to={date_to}")
        _logger.info(f"Rango cuentas: {cuenta_desde} a {cuenta_hasta}, nivel={nivel}")
        _logger.info("="*80)

        # Domain base
        base_domain = [
            ('account_id.account_type', 'in', [
                'asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable',
                'liability_current','liability_non_current','liability_payable','equity',
                'income','expense','expense_direct_cost'
            ]),
            ('move_id.company_id', 'in', company_id),
        ]
        
        if move_condition:
            base_domain.append(('move_id.state', '=', move_condition))

        # Convertir fechas
        if isinstance(date_to, str):
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
        if date_from and isinstance(date_from, str):
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()

        # Obtener TODOS los movimientos hasta date_to
        all_domain = base_domain.copy()
        all_domain.append(('move_id.date', '<=', date_to))
        
        all_lines = self.env['account.move.line'].search(all_domain)
        _logger.info(f"Encontradas {len(all_lines)} líneas de movimiento totales")

        # Procesar por grupo
        grupos_con_movimientos = {}
        
        for linea in all_lines:
            grupo = linea.account_id.group_id
            if not grupo:
                continue

            # Filtrar por código de grupo
            group_code = grupo.code_prefix_start or ''
            if group_code < cuenta_desde or group_code > cuenta_hasta:
                continue
            
            # Filtrar por nivel
            if len(group_code) > int(nivel):
                continue

            # Inicializar grupo si no existe
            if grupo.id not in grupos_con_movimientos:
                grupos_con_movimientos[grupo.id] = {
                    'grupo': grupo,
                    'code': group_code,
                    'name': grupo.name,
                    'debit_periodo': 0.0,
                    'credit_periodo': 0.0,
                    'debit_previo': 0.0,
                    'credit_previo': 0.0,
                    'movimientos': []
                }

            # Clasificar por fecha
            move_date = linea.move_id.date
            mov_data = {
                'date': move_date,
                'asiento_name': linea.move_id.name,
                'concepto': linea.name,
                'referencia': linea.move_id.ref or '',
                'debit': linea.debit,
                'credit': linea.credit,
                'account_code': linea.account_id.code,
                'account_name': linea.account_id.name
            }
            
            if date_from and move_date < date_from:
                # Movimiento previo
                grupos_con_movimientos[grupo.id]['debit_previo'] += linea.debit
                grupos_con_movimientos[grupo.id]['credit_previo'] += linea.credit
            elif date_from is None or move_date >= date_from:
                # Movimiento del período
                grupos_con_movimientos[grupo.id]['debit_periodo'] += linea.debit
                grupos_con_movimientos[grupo.id]['credit_periodo'] += linea.credit
                grupos_con_movimientos[grupo.id]['movimientos'].append(mov_data)

        _logger.info(f"Total de grupos con movimientos: {len(grupos_con_movimientos)}")
        return grupos_con_movimientos

    def execute_query(self, params):
        """Ejecuta la lógica usando ORM"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Libro Diario con account.group")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
                
            nivel = params.get('nivel')
            if not isinstance(nivel, (int, str)):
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
            
            # 1. Obtener grupos con movimientos
            grupos_data = self._get_account_groups_with_movements(params)
            
            if not grupos_data:
                _logger.warning("No se encontraron grupos con movimientos")
                return []
            
            # 2. Verificar si se debe mostrar detalle
            mostrar_detalle = params.get('mostrar_detalle', True)
            
            if mostrar_detalle:
                # 3a. Combinar con detalle de movimientos
                combined_data = self._combine_groups_and_movements_detailed(grupos_data, params)
            else:
                # 3b. Combinar con consolidado diario
                combined_data = self._combine_groups_and_daily_consolidated(grupos_data, params)
            
            return combined_data
            
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _combine_groups_and_movements_detailed(self, grupos_data, params):
        """Combina grupos con movimientos detallados"""
        try:
            _logger.info("Combinando grupos con movimientos detallados")
            
            combined_data = []
            acumulativo = params.get('acumulativo', True)
            
            # Ordenar grupos por código
            grupos_ordenados = sorted(grupos_data.values(), key=lambda x: x['code'])
            
            for grupo_data in grupos_ordenados:
                # Calcular saldos
                previo = grupo_data['debit_previo'] - grupo_data['credit_previo']
                debe = grupo_data['debit_periodo']
                haber = grupo_data['credit_periodo']
                saldo_final = previo + debe - haber
                
                # Agregar línea de cuenta mayor
                account_data = {
                    'tipo_fila': 'cuenta',
                    'code': grupo_data['code'],
                    'name': grupo_data['name'],
                    'account_type': 'group',
                    'previo': previo if acumulativo else 0,
                    'debe_periodo': 0,
                    'haber_periodo': 0,
                    'saldo_final': abs(saldo_final),
                    'saldo_inicial': previo if acumulativo else 0,
                    'date': None,
                    'concepto': None,
                    'referencia': None,
                    'asiento_name': None
                }
                combined_data.append(account_data)
                
                # Agregar movimientos detallados
                movimientos = grupo_data['movimientos']
                saldo_acumulado = previo if acumulativo else 0
                
                for mov in sorted(movimientos, key=lambda x: (x['date'], x['asiento_name'])):
                    mov_debe = float(mov['debit'])
                    mov_haber = float(mov['credit'])
                    saldo_acumulado += mov_debe - mov_haber
                    
                    # Incluir información de subcuenta en el concepto
                    concepto_detalle = f"[{mov['account_code']}] {mov['concepto']}"
                    
                    movement_data = {
                        'tipo_fila': 'movimiento',
                        'code': grupo_data['code'],
                        'name': grupo_data['name'],
                        'account_type': 'group',
                        'date': mov['date'],
                        'concepto': concepto_detalle,
                        'referencia': mov['referencia'],
                        'asiento_name': mov['asiento_name'],
                        'debe_periodo': mov_debe,
                        'haber_periodo': mov_haber,
                        'saldo_acumulado': saldo_acumulado,
                        'previo': 0,
                        'saldo_final': 0
                    }
                    combined_data.append(movement_data)
                
                # Agregar línea de totales
                if movimientos:
                    total_data_row = {
                        'tipo_fila': 'total_cuenta',
                        'code': grupo_data['code'],
                        'name': grupo_data['name'],
                        'account_type': 'group',
                        'date': None,
                        'concepto': 'TOTAL',
                        'referencia': '',
                        'asiento_name': '',
                        'debe_periodo': debe,
                        'haber_periodo': haber,
                        'saldo_acumulado': abs(saldo_final),
                        'previo': previo,  # CAMBIO: Agregar el saldo previo
                        'saldo_final': 0,
                        'num_asientos': None
                    }
                    combined_data.append(total_data_row)
            
            _logger.info(f"Datos combinados con detalle: {len(combined_data)} filas")
            return combined_data
            
        except Exception as e:
            _logger.error(f"Error combinando datos detallados: {str(e)}", exc_info=True)
            raise UserError(f"Error combinando datos detallados: {str(e)}")

    def _combine_groups_and_daily_consolidated(self, grupos_data, params):
        """Combina grupos con movimientos consolidados por día"""
        try:
            _logger.info("Combinando grupos con consolidado diario")
            
            combined_data = []
            acumulativo = params.get('acumulativo', True)
            
            # Ordenar grupos por código
            grupos_ordenados = sorted(grupos_data.values(), key=lambda x: x['code'])
            
            for grupo_data in grupos_ordenados:
                # Calcular saldos
                previo = grupo_data['debit_previo'] - grupo_data['credit_previo']
                debe = grupo_data['debit_periodo']
                haber = grupo_data['credit_periodo']
                saldo_final = previo + debe - haber
                
                # Agregar línea de cuenta mayor
                account_data = {
                    'tipo_fila': 'cuenta',
                    'code': grupo_data['code'],
                    'name': grupo_data['name'],
                    'account_type': 'group',
                    'previo': previo if acumulativo else 0,
                    'debe_periodo': 0,
                    'haber_periodo': 0,
                    'saldo_final': abs(saldo_final),
                    'saldo_inicial': previo if acumulativo else 0,
                    'date': None,
                    'concepto': None,
                    'referencia': None,
                    'asiento_name': None,
                    'num_asientos': None
                }
                combined_data.append(account_data)
                
                # Consolidar movimientos por día
                movimientos_por_dia = {}
                for mov in grupo_data['movimientos']:
                    fecha = mov['date']
                    if fecha not in movimientos_por_dia:
                        movimientos_por_dia[fecha] = {
                            'debit': 0.0,
                            'credit': 0.0,
                            'asientos': set(),
                            'subcuentas': set()
                        }
                    
                    movimientos_por_dia[fecha]['debit'] += mov['debit']
                    movimientos_por_dia[fecha]['credit'] += mov['credit']
                    movimientos_por_dia[fecha]['asientos'].add(mov['asiento_name'])
                    movimientos_por_dia[fecha]['subcuentas'].add(mov['account_code'])
                
                # Agregar líneas consolidadas por día
                saldo_acumulado = previo if acumulativo else 0
                
                for fecha in sorted(movimientos_por_dia.keys()):
                    dia_data = movimientos_por_dia[fecha]
                    cons_debe = dia_data['debit']
                    cons_haber = dia_data['credit']
                    num_asientos = len(dia_data['asientos'])
                    num_subcuentas = len(dia_data['subcuentas'])
                    
                    saldo_acumulado += cons_debe - cons_haber
                    
                    # Información sobre subcuentas y asientos
                    referencia = f"{num_asientos} asientos, {num_subcuentas} subcuentas"
                    
                    consolidated_data_row = {
                        'tipo_fila': 'consolidado_dia',
                        'code': grupo_data['code'],
                        'name': grupo_data['name'],
                        'account_type': 'group',
                        'date': fecha,
                        'concepto': 'Movimientos',
                        'referencia': referencia,
                        'asiento_name': '',
                        'debe_periodo': cons_debe,
                        'haber_periodo': cons_haber,
                        'saldo_acumulado': saldo_acumulado,
                        'previo': 0,
                        'saldo_final': 0,
                        'num_asientos': num_asientos
                    }
                    combined_data.append(consolidated_data_row)
                
                # Agregar línea de totales
                if movimientos_por_dia:
                    total_data_row = {
                        'tipo_fila': 'total_cuenta',
                        'code': grupo_data['code'],
                        'name': grupo_data['name'],
                        'account_type': 'group',
                        'date': None,
                        'concepto': 'TOTAL',
                        'referencia': '',
                        'asiento_name': '',
                        'debe_periodo': debe,
                        'haber_periodo': haber,
                        'saldo_acumulado': abs(saldo_final),
                        'previo': previo,  # CAMBIO: Agregar el saldo previo
                        'saldo_final': 0,
                        'num_asientos': None
                    }
                    combined_data.append(total_data_row)
            
            _logger.info(f"Datos consolidados: {len(combined_data)} filas")
            return combined_data
            
        except Exception as e:
            _logger.error(f"Error combinando datos consolidados: {str(e)}", exc_info=True)
            raise UserError(f"Error combinando datos consolidados: {str(e)}")

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato del libro diario"""
        
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Libro Diario General"
            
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
        param_info = f"Cuentas Mayores: {cuenta_desde} a {cuenta_hasta} (Nivel {nivel})"
        if mostrar_detalle:
            param_info += " - Con detalle de movimientos por subcuenta"
        else:
            param_info += " - Consolidado por día y subcuenta"
        cell.value = param_info
        cell.font = Font(size=10, italic=True)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Línea vacía
        current_row = 5
        
        # Encabezados de columnas
        headers = ['Fecha', 'Concepto', 'Saldo Anterior', 'Debe', 'Haber', 'Saldo']
        
        for col, header in enumerate(headers, 1):
            cell = worksheet.cell(row=current_row, column=col, value=header)
            cell.font = header_font
            cell.border = border_thin
            cell.fill = PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        current_row += 1
        
        # Variables para totales generales
        total_general_debe = 0.0
        total_general_haber = 0.0
        total_general_saldo_previo = 0.0
        
        # CAMBIO: Primero calculamos los totales generales recorriendo todos los datos
        _logger.info("="*80)
        _logger.info("CALCULANDO TOTALES GENERALES")
        _logger.info("="*80)
        
        for row_data in data:
            tipo_fila = row_data.get('tipo_fila', 'cuenta')
            
            if tipo_fila == 'total_cuenta':
                # Acumular saldo previo de cada cuenta EN VALOR ABSOLUTO
                saldo_previo_cuenta = float(row_data.get('previo', 0) or 0)
                saldo_previo_abs = abs(saldo_previo_cuenta)  # CAMBIO: Usar valor absoluto
                debe_cuenta = float(row_data.get('debe_periodo', 0) or 0)
                haber_cuenta = float(row_data.get('haber_periodo', 0) or 0)
                
                _logger.info(f"Cuenta: {row_data.get('code')} - {row_data.get('name')}")
                _logger.info(f"  Saldo Previo (original): {saldo_previo_cuenta}")
                _logger.info(f"  Saldo Previo (abs): {saldo_previo_abs}")
                _logger.info(f"  Debe: {debe_cuenta}")
                _logger.info(f"  Haber: {haber_cuenta}")
                
                total_general_saldo_previo += saldo_previo_abs  # CAMBIO: Sumar el valor absoluto
                total_general_debe += debe_cuenta
                total_general_haber += haber_cuenta
        
        _logger.info("="*80)
        _logger.info(f"TOTALES ACUMULADOS:")
        _logger.info(f"  Total Saldo Previo: {total_general_saldo_previo}")
        _logger.info(f"  Total Debe: {total_general_debe}")
        _logger.info(f"  Total Haber: {total_general_haber}")
        _logger.info("="*80)
        
        # Escribir datos
        for row_data in data:
            tipo_fila = row_data.get('tipo_fila', 'cuenta')
            
            if tipo_fila == 'cuenta':
                # Fila de encabezado de cuenta mayor
                cell = worksheet.cell(row=current_row, column=1, value="")
                
                # Nombre de cuenta mayor en columna 2 (Concepto)
                account_name = row_data.get('name', '')
                if isinstance(account_name, dict):
                    account_name = account_name.get('es_ES', str(account_name))
                
                account_display = f"{row_data.get('code', '')} - {account_name}"
                cell = worksheet.cell(row=current_row, column=2, value=account_display)
                cell.font = account_font
                
                current_row += 1
                
                # Si hay saldo inicial, agregar línea de SALDO INICIAL
                saldo_inicial = float(row_data.get('saldo_inicial', 0) or 0)
                saldo_inicial_original = saldo_inicial  # Guardar para usar en totales
                
                if saldo_inicial != 0:
                    saldo_inicial = abs(saldo_inicial)
                    
                    # Línea sin fecha
                    cell = worksheet.cell(row=current_row, column=1, value="")
                    
                    # Concepto: SALDO INICIAL
                    cell = worksheet.cell(row=current_row, column=2, value="SALDO INICIAL")
                    cell.font = detail_font
                    
                    # Saldo Anterior (columna 3)
                    cell = worksheet.cell(row=current_row, column=3, value=saldo_inicial)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                    
                    # Guardar el saldo inicial para esta cuenta
                    row_data['_saldo_inicial_para_total'] = saldo_inicial_original
                    
                    current_row += 1
                
                # Restar 1 porque se incrementará al final del loop
                current_row -= 1
                
            elif tipo_fila == 'consolidado_dia':
                # Fila de consolidado por día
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
                
                # Saldo Anterior (columna 3) - mostrar 0.0
                cell = worksheet.cell(row=current_row, column=3, value=0.0)
                cell.number_format = '$ #,##0.00'
                cell.font = detail_font
                
                # Debe (columna 4)
                debe = float(row_data.get('debe_periodo', 0) or 0)
                if debe != 0:
                    cell = worksheet.cell(row=current_row, column=4, value=debe)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Haber (columna 5)
                haber = float(row_data.get('haber_periodo', 0) or 0)
                if haber != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=haber)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Saldo acumulado (columna 6)
                saldo_acum = float(row_data.get('saldo_acumulado', 0) or 0) 
                if saldo_acum != 0:
                    saldo_acum = abs(saldo_acum)
                    cell = worksheet.cell(row=current_row, column=6, value=saldo_acum)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
            elif tipo_fila == 'total_cuenta':
                # Fila de totales de cuenta
                cell = worksheet.cell(row=current_row, column=1, value="")
                
                # Concepto - TOTAL en negrita
                cell = worksheet.cell(row=current_row, column=2, value=row_data.get('concepto', 'TOTAL'))
                cell.font = total_font
                
                # Saldo Anterior (columna 3) - mostrar el saldo previo de esta cuenta
                saldo_previo_cuenta = float(row_data.get('previo', 0) or 0)
                saldo_previo_mostrar = abs(saldo_previo_cuenta)
                
                cell = worksheet.cell(row=current_row, column=3, value=saldo_previo_mostrar)
                cell.number_format = '$ #,##0.00'
                cell.font = total_font
                
                # Debe total (columna 4)
                debe_total = float(row_data.get('debe_periodo', 0) or 0)
                if debe_total != 0:
                    cell = worksheet.cell(row=current_row, column=4, value=debe_total)
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                
                # Haber total (columna 5)
                haber_total = float(row_data.get('haber_periodo', 0) or 0)
                if haber_total != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=haber_total)
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                
                # Saldo final (columna 6)
                saldo_final = float(row_data.get('saldo_acumulado', 0) or 0)
                if saldo_final != 0:
                    saldo_final = abs(saldo_final)
                    cell = worksheet.cell(row=current_row, column=6, value=saldo_final)
                    cell.number_format = '$ #,##0.00'
                    cell.font = total_font
                
            else:
                # Fila de detalle de movimiento
                # Fecha
                fecha = row_data.get('date')
                if fecha:
                    cell = worksheet.cell(row=current_row, column=1, value=fecha)
                    cell.number_format = 'DD/MM/YYYY'
                    cell.font = detail_font
                
                # Concepto (incluye código de subcuenta)
                concepto = row_data.get('concepto', '')
                cell = worksheet.cell(row=current_row, column=2, value=concepto)
                cell.font = detail_font
                
                # Saldo Anterior (columna 3) - mostrar 0.0
                cell = worksheet.cell(row=current_row, column=3, value=0.0)
                cell.number_format = '$ #,##0.00'
                cell.font = detail_font
                
                # Debe (columna 4)
                debe = float(row_data.get('debe_periodo', 0) or 0)
                if debe != 0:
                    cell = worksheet.cell(row=current_row, column=4, value=debe)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Haber (columna 5)
                haber = float(row_data.get('haber_periodo', 0) or 0)
                if haber != 0:
                    cell = worksheet.cell(row=current_row, column=5, value=haber)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                
                # Saldo acumulado (columna 6)
                saldo_acum = float(row_data.get('saldo_acumulado', 0) or 0)
                if saldo_acum != 0:
                    saldo_acum = abs(saldo_acum)
                    cell = worksheet.cell(row=current_row, column=6, value=saldo_acum)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
            
            current_row += 1
        
        # Espacio antes de totales generales
        current_row += 2
        
        # Tabla de Totales Generales
        grand_total_font = Font(bold=True, size=12, color='FFFFFF')
        grand_total_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
        
        # Título de totales
        # worksheet.merge_cells(f'A{current_row}:F{current_row}')
        # cell = worksheet.cell(row=current_row, column=1, value="TOTALES GENERALES")
        # cell.font = grand_total_font
        # cell.fill = grand_total_fill
        # cell.alignment = Alignment(horizontal='center', vertical='center')
        # cell.border = border_thin
        
        current_row += 1
        
        # Encabezados de la tabla de totales
        totals_headers = ['', '', 'Saldo Anterior', 'Total Debe', 'Total Haber']
        for col, header in enumerate(totals_headers, 1):
            if header:  # Solo escribir si no está vacío
                cell = worksheet.cell(row=current_row, column=col, value=header)
                cell.font = Font(bold=True, size=10)
                cell.fill = PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid')
                cell.alignment = Alignment(horizontal='center', vertical='center')
                cell.border = border_thin
        
        current_row += 1
        
        # Valores de totales
        diferencia = total_general_debe - total_general_haber # + total_general_saldo_previo
        
        cell = worksheet.cell(row=current_row, column=2, value="Período:")
        cell.font = Font(bold=True, size=10)
        cell.alignment = Alignment(horizontal='right')
        
        # Saldo Anterior Total (columna 3) - Mostrar la suma de saldos previos en valor absoluto
        cell = worksheet.cell(row=current_row, column=3, value=total_general_saldo_previo)
        cell.number_format = '$ #,##0.00'
        cell.font = Font(bold=True, size=10)
        cell.border = border_thin
        
        cell = worksheet.cell(row=current_row, column=4, value=total_general_debe)
        cell.number_format = '$ #,##0.00'
        cell.font = Font(bold=True, size=10)
        cell.border = border_thin
        
        cell = worksheet.cell(row=current_row, column=5, value=total_general_haber)
        cell.number_format = '$ #,##0.00'
        cell.font = Font(bold=True, size=10)
        cell.border = border_thin
        
        # cell = worksheet.cell(row=current_row, column=6, value=abs(diferencia))
        # cell.number_format = '$ #,##0.00'
        # cell.font = Font(bold=True, size=10, color='006400' if diferencia >= 0 else '8B0000')
        # cell.border = border_thin
        
        current_row += 2
        
        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 12  # Fecha
        worksheet.column_dimensions['B'].width = 50  # Concepto
        worksheet.column_dimensions['C'].width = 15  # Saldo Anterior
        worksheet.column_dimensions['D'].width = 15  # Debe
        worksheet.column_dimensions['E'].width = 15  # Haber
        worksheet.column_dimensions['F'].width = 15  # Saldo
        
        # Congelar paneles
        worksheet.freeze_panes = 'A6'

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