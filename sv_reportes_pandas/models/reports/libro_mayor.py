# models/reports/libro_mayor.py

from .base_report import BaseReport, excel_streaming, ids_companias, nombre_companias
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

class LibroMayor(BaseReport):
    report_name = 'libro_mayor'
    report_title = 'Libro Mayor'
    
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
            'nivel_detalle': {
                'type': 'selection',
                'string': 'Nivel de Detalle',
                'selection': [
                    (1, 'Nivel 1 - Principales'),
                    (2, 'Nivel 2 - Grupos'),
                    (4, 'Nivel 3 - Subgrupos'),
                    (6, 'Nivel 4 - Cuentas'),
                    (8, 'Nivel 5 - Subcuentas'),
                    (10, 'Nivel 6 - Detalle'),
                    (12, 'Nivel 7 - Máximo Detalle')
                ],
                'default': 4,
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
        """
        Obtiene grupos de cuentas con movimientos agrupados por el nivel seleccionado
        Si el nivel es 4 (4 dígitos), agrupa TODOS los movimientos de cuentas hijas en la cuenta de 4 dígitos
        """
        company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
        move_status = params.get('move_status')
        date_from = params.get('date_from')
        date_to = params.get('date_to')
        cuenta_desde = params.get('cuenta_desde', '1')
        cuenta_hasta = params.get('cuenta_hasta', '9')
        nivel = params.get('nivel_detalle')
    
        # Convertir nivel a int si viene como string
        if isinstance(nivel, str):
            nivel = int(nivel)
    
        # Normalizar date_from
        date_from = date_from or None
        move_condition = 'posted' if move_status == 'posted' else False

        _logger.info("="*80)
        _logger.info("OBTENIENDO GRUPOS DE CUENTAS PARA LIBRO MAYOR (CON AGRUPACIÓN POR NIVEL)")
        _logger.info(f"Parámetros: company_id={company_id}, date_from={date_from}, date_to={date_to}")
        _logger.info(f"Rango cuentas: {cuenta_desde} a {cuenta_hasta}, nivel={nivel} dígitos")
        _logger.info("="*80)

        # Domain base para obtener TODAS las cuentas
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

        # Solo los apuntes del período se cargan con detalle. El saldo anterior se
        # suma en la base de datos por cuenta (antes se cargaba todo el historial
        # y se recorría apunte por apunte solo para sumarlo).
        # aml.date es la fecha de la partida (campo guardado e indexado en el apunte).
        periodo_domain = base_domain.copy()
        periodo_domain.append(('date', '<=', date_to))
        if date_from:
            periodo_domain.append(('date', '>=', date_from))

        AML = self.env['account.move.line']
        mostrar_detalle = params.get('mostrar_detalle', True)

        # PASO 1: Obtener todos los grupos del sistema
        all_account_groups = self.env['account.group'].search([], order="code_prefix_start asc")
        groups_dict = {g.id: g for g in all_account_groups}
        # Hijos por grupo, una sola vez (antes: un search por grupo y nivel)
        hijos = self._mapa_hijos_grupos(all_account_groups)

        # PASO 2: Agrupar movimientos por TODOS los grupos (sin filtrar todavía)
        grupos_con_movimientos = {}

        def datos_cuentas(ids):
            """{id: cuenta} con código y grupo de la compañía del reporte"""
            return {c.id: c for c in self.env['account.account'].with_company(ids_companias(company_id)[0]).browse(ids)}

        def entrada_grupo(grupo):
            if grupo.id not in grupos_con_movimientos:
                group_code = grupo.code_prefix_start or ''
                grupos_con_movimientos[grupo.id] = {
                    'grupo': grupo,
                    'code': group_code,
                    'name': grupo.name,
                    'code_length': len(group_code),
                    'debit_periodo': 0.0,
                    'credit_periodo': 0.0,
                    'debit_previo': 0.0,
                    'credit_previo': 0.0,
                    'movimientos': []
                }
            return grupos_con_movimientos[grupo.id]

        if params.get('solo_totales'):
            # Solo los totales del período por cuenta (el visor trae los
            # movimientos de cada cuenta por páginas al desplegarla).
            periodo = AML._read_group(periodo_domain, ['account_id'], ['debit:sum', 'credit:sum'])
            cuentas = datos_cuentas([cuenta.id for cuenta, *_resto in periodo])
            for cuenta, debe, haber in periodo:
                grupo = cuentas[cuenta.id].group_id
                if not grupo:
                    continue
                datos = entrada_grupo(grupo)
                datos['debit_periodo'] += debe or 0.0
                datos['credit_periodo'] += haber or 0.0
        elif mostrar_detalle:
            # Cada apunte del período, con solo los campos que se muestran y en una
            # sola consulta (mismo orden que el search de antes).
            lineas = AML.search_fetch(periodo_domain, [
                'date', 'move_name', 'name', 'ref', 'debit', 'credit', 'account_id', 'move_id'])
            _logger.info("Encontradas %s líneas de movimiento del período", len(lineas))
            cuentas = datos_cuentas(lineas.account_id.ids)
            for linea in lineas:
                cuenta = cuentas[linea.account_id.id]
                grupo = cuenta.group_id
                if not grupo:
                    continue
                datos = entrada_grupo(grupo)
                datos['debit_periodo'] += linea.debit
                datos['credit_periodo'] += linea.credit
                datos['movimientos'].append({
                    'date': linea.date,
                    'asiento_name': linea.move_name,
                    'move_id': linea.move_id.id,
                    'concepto': linea.name,
                    'referencia': linea.ref or '',
                    'debit': linea.debit,
                    'credit': linea.credit,
                    'account_code': cuenta.code,
                    'account_name': cuenta.name,
                    'group_id': grupo.id
                })
        else:
            # Consolidado por día: la base de datos suma por cuenta y día; solo se
            # traen los nombres de las partidas para contarlas.
            por_dia = AML._read_group(
                periodo_domain, ['account_id', 'date:day'],
                ['debit:sum', 'credit:sum', 'move_name:array_agg'])
            cuentas = datos_cuentas(list({cuenta.id for cuenta, *_resto in por_dia}))
            for cuenta, fecha, debe, haber, asientos in por_dia:
                cuenta = cuentas[cuenta.id]
                grupo = cuenta.group_id
                if not grupo:
                    continue
                datos = entrada_grupo(grupo)
                datos['debit_periodo'] += debe or 0.0
                datos['credit_periodo'] += haber or 0.0
                datos['movimientos'].append({
                    'date': fecha,
                    'asiento_name': '',
                    'asientos': set(asientos or []),
                    'debit': debe or 0.0,
                    'credit': haber or 0.0,
                    'account_code': cuenta.code,
                    'group_id': grupo.id
                })

        if date_from:
            # Saldo anterior: una consulta agrupada por cuenta
            previos = AML._read_group(
                base_domain + [('date', '<', date_from)],
                ['account_id'], ['debit:sum', 'credit:sum'])
            cuentas = datos_cuentas([cuenta.id for cuenta, *_resto in previos])
            for cuenta, debe_previo, haber_previo in previos:
                grupo = cuentas[cuenta.id].group_id
                if not grupo:
                    continue
                datos = entrada_grupo(grupo)
                datos['debit_previo'] += debe_previo or 0.0
                datos['credit_previo'] += haber_previo or 0.0

        _logger.info(f"Total de grupos con movimientos directos: {len(grupos_con_movimientos)}")
    
        # PASO 3: Identificar qué grupos del nivel solicitado necesitamos mostrar
        # Para cada grupo con movimientos, encontrar su ancestro del nivel solicitado
        grupos_nivel_solicitado = {}
        
        for grupo_id, grupo_data in grupos_con_movimientos.items():
            grupo = grupo_data['grupo']
            group_code = grupo_data['code']
            
            # Encontrar el ancestro del nivel solicitado
            ancestro_nivel = self._find_ancestor_at_level(grupo, nivel, groups_dict)
            
            if not ancestro_nivel:
                # Si no hay ancestro al nivel solicitado, verificar si este grupo cumple
                if len(group_code) <= nivel and self._is_in_range(group_code, cuenta_desde, cuenta_hasta):
                    ancestro_nivel = grupo
                else:
                    continue
            
            ancestro_code = ancestro_nivel.code_prefix_start or ''
            
            # Verificar rango de cuentas
            if not self._is_in_range(ancestro_code, cuenta_desde, cuenta_hasta):
                continue
            
            # Inicializar el grupo del nivel solicitado si no existe
            if ancestro_nivel.id not in grupos_nivel_solicitado:
                grupos_nivel_solicitado[ancestro_nivel.id] = {
                    'grupo': ancestro_nivel,
                    'code': ancestro_code,
                    'name': ancestro_nivel.name,
                    'code_length': len(ancestro_code),
                    'debit_periodo': 0.0,
                    'credit_periodo': 0.0,
                    'debit_previo': 0.0,
                    'credit_previo': 0.0,
                    'movimientos': [],
                    'grupos_hijos_ids': set()
                }
                _logger.debug("Creando grupo nivel %s: %s - %s", nivel, ancestro_code, ancestro_nivel.name)
            
            # Agregar este grupo hijo a la lista
            grupos_nivel_solicitado[ancestro_nivel.id]['grupos_hijos_ids'].add(grupo_id)

        _logger.info(f"Grupos del nivel {nivel} dígitos identificados: {len(grupos_nivel_solicitado)}")
        
        # PASO 4: Calcular sumatorias para cada grupo del nivel solicitado
        for nivel_grupo_id, nivel_grupo_data in grupos_nivel_solicitado.items():
            grupo_obj = nivel_grupo_data['grupo']
            
            # Obtener TODOS los descendientes de este grupo
            descendientes = self._get_descendant_groups(grupo_obj, hijos)
            
            # Sumar movimientos de todos los descendientes que tienen movimientos
            total_debit_periodo = 0.0
            total_credit_periodo = 0.0
            total_debit_previo = 0.0
            total_credit_previo = 0.0
            todos_movimientos = []
            grupos_procesados = set()
            
            for desc_grupo in descendientes:
                if desc_grupo.id in grupos_con_movimientos and desc_grupo.id not in grupos_procesados:
                    desc_data = grupos_con_movimientos[desc_grupo.id]
                    total_debit_periodo += desc_data['debit_periodo']
                    total_credit_periodo += desc_data['credit_periodo']
                    total_debit_previo += desc_data['debit_previo']
                    total_credit_previo += desc_data['credit_previo']
                    
                    # Incluir TODOS los movimientos de TODAS las subcuentas
                    todos_movimientos.extend(desc_data['movimientos'])
                    grupos_procesados.add(desc_grupo.id)
            
            # Actualizar el grupo del nivel solicitado con las sumatorias
            nivel_grupo_data['debit_periodo'] = total_debit_periodo
            nivel_grupo_data['credit_periodo'] = total_credit_periodo
            nivel_grupo_data['debit_previo'] = total_debit_previo
            nivel_grupo_data['credit_previo'] = total_credit_previo
            nivel_grupo_data['movimientos'] = sorted(todos_movimientos, key=lambda x: (x['date'], x['asiento_name']))
            
            _logger.debug("Grupo %s: Debe=%.2f, Haber=%.2f, Movimientos=%s, Subcuentas procesadas=%s",
                          nivel_grupo_data['code'], total_debit_periodo, total_credit_periodo,
                          len(todos_movimientos), len(grupos_procesados))

        # PASO 5: Filtrar para mostrar SOLO las cuentas del nivel exacto solicitado
        grupos_filtrados = {}
        for grupo_id, grupo_data in grupos_nivel_solicitado.items():
            code_length = grupo_data['code_length']
            
            # Solo incluir si tiene EXACTAMENTE el número de dígitos del nivel solicitado
            if code_length == nivel:
                grupos_filtrados[grupo_id] = grupo_data
                _logger.debug(f"✓ Incluido: {grupo_data['code']} (exactamente {nivel} dígitos)")
            else:
                _logger.debug(f"✗ Excluido: {grupo_data['code']} (tiene {code_length} dígitos, se requieren {nivel})")
        
        _logger.info(f"Grupos filtrados (nivel exacto {nivel}): {len(grupos_filtrados)}")
        _logger.info("="*80)
    
        return grupos_filtrados
    
    def _find_ancestor_at_level(self, group, target_level, groups_dict):
        """
        Encuentra el ancestro de un grupo que tenga exactamente target_level dígitos
        """
        current = group
        
        # Si el grupo actual ya es del nivel deseado o menor, retornarlo
        current_code = current.code_prefix_start or ''
        if len(current_code) <= target_level:
            return current
        
        # Subir en la jerarquía hasta encontrar un grupo del nivel deseado
        while current.parent_id:
            parent = current.parent_id
            parent_code = parent.code_prefix_start or ''
            
            if len(parent_code) <= target_level:
                return parent
            
            current = parent
        
        return None

    def _is_in_range(self, code, desde, hasta):
        """Verifica si un código está dentro del rango especificado"""
        if not code:
            return False
        
        # Normalizar longitudes para comparación
        max_len = max(len(code), len(desde), len(hasta))
        code_norm = code.ljust(max_len, '0')
        desde_norm = desde.ljust(max_len, '0')
        hasta_norm = hasta.ljust(max_len, '9')
        
        return desde_norm <= code_norm <= hasta_norm

    def _get_descendant_groups(self, group, hijos=None):
        """Obtiene un grupo y todos sus descendientes recursivamente"""
        if hijos is not None:
            return self._descendientes_en_mapa(group, hijos)
        descendants = [group]
        children = self.env['account.group'].search([('parent_id', '=', group.id)])
        
        for child in children:
            child_descendants = self._get_descendant_groups(child)
            descendants.extend(child_descendants)
        
        return descendants

    def execute_query(self, params):
        """Ejecuta la lógica usando ORM con agrupación de cuentas hijas"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Libro Mayor con agrupación de cuentas hijas")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
                
            nivel_detalle = params.get('nivel_detalle')
            if not isinstance(nivel_detalle, (int, str)):
                raise UserError(f"nivel_detalle debe ser un número entero")
            
            # Convertir fechas si son strings
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            
            if isinstance(date_from, str):
                date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
                params['date_from'] = date_from
                
            if isinstance(date_to, str):
                date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
                params['date_to'] = date_to
            
            # 1. Obtener grupos con movimientos (YA AGRUPADOS)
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
                    'group_id': grupo_data['grupo'].id,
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
                
                # Agregar movimientos detallados (solo del grupo, no de hijas)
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
                        'move_id': mov.get('move_id'),
                        'debe_periodo': mov_debe,
                        'haber_periodo': mov_haber,
                        'saldo_acumulado': saldo_acumulado,
                        'previo': 0,
                        'saldo_final': 0
                    }
                    combined_data.append(movement_data)
                
                # Agregar línea de totales
                if debe != 0 or haber != 0:  # Solo mostrar total si hay movimientos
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
                        'previo': previo,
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
                    'group_id': grupo_data['grupo'].id,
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
                    # el consolidado ya trae los nombres de las partidas de la cuenta y el día
                    movimientos_por_dia[fecha]['asientos'].update(mov.get('asientos') or [mov['asiento_name']])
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
                if debe != 0 or haber != 0:  # Solo mostrar total si hay movimientos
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
                        'previo': previo,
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
        """Genera un archivo Excel con formato del libro mayor"""
        
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Excel en streaming: las filas no quedan en memoria
            return excel_streaming(
                "Libro Mayor",
                lambda ws: self._create_libro_mayor(ws, data, params or {}))
            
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

    def _create_libro_mayor(self, worksheet, data, params):
        """Crea el libro mayor con formato detallado"""
        
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        info_font = Font(size=10, italic=True)
        header_font = Font(bold=True, size=10)
        account_font = Font(bold=True, size=11, color='000080')
        detail_font = Font(size=9)
        total_font = Font(bold=True, size=10)
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'), 
                           top=Side(style='thin'), bottom=Side(style='thin'))

        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 12  # Fecha
        worksheet.column_dimensions['B'].width = 50  # Concepto
        worksheet.column_dimensions['C'].width = 15  # Saldo Anterior
        worksheet.column_dimensions['D'].width = 15  # Debe
        worksheet.column_dimensions['E'].width = 15  # Haber
        worksheet.column_dimensions['F'].width = 15  # Saldo
        
        # Congelar paneles
        worksheet.freeze_panes = 'A7'
        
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
            report_title = f"Libro Mayor del {date_from_str} al {date_to_str}"
        except:
            report_title = f"Libro Mayor del {date_from} al {date_to}"
            
        worksheet.merge_cells('A2:F2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Texto adicional - VALORES EXPRESADOS EN DÓLARES
        worksheet.merge_cells('A3:G3')
        cell = worksheet['A3']
        cell.value = "VALORES EXPRESADOS EN DÓLARES DE LOS ESTADOS UNIDOS"
        cell.font = info_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Línea vacía
        current_row = 6
        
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
        
        # Calcular totales generales
        for row_data in data:
            tipo_fila = row_data.get('tipo_fila', 'cuenta')
            
            if tipo_fila == 'total_cuenta':
                saldo_previo_cuenta = float(row_data.get('previo', 0) or 0)
                saldo_previo_abs = abs(saldo_previo_cuenta)
                debe_cuenta = float(row_data.get('debe_periodo', 0) or 0)
                haber_cuenta = float(row_data.get('haber_periodo', 0) or 0)
                
                total_general_saldo_previo += saldo_previo_abs
                total_general_debe += debe_cuenta
                total_general_haber += haber_cuenta
        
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
                
                if saldo_inicial != 0:
                    saldo_inicial_abs = abs(saldo_inicial)
                    
                    # Línea sin fecha
                    cell = worksheet.cell(row=current_row, column=1, value="")
                    
                    # Concepto: SALDO INICIAL
                    cell = worksheet.cell(row=current_row, column=2, value="SALDO INICIAL")
                    cell.font = detail_font
                    
                    # Saldo Anterior (columna 3)
                    cell = worksheet.cell(row=current_row, column=3, value=saldo_inicial_abs)
                    cell.number_format = '$ #,##0.00'
                    cell.font = detail_font
                    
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
                
                # Saldo Anterior (columna 3)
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
        totals_headers = ['', '', '', 'Total Debe', 'Total Haber']
        for col, header in enumerate(totals_headers, 1):
            if header:
                cell = worksheet.cell(row=current_row, column=col, value=header)
                cell.font = Font(bold=True, size=10)
                cell.fill = PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid')
                cell.alignment = Alignment(horizontal='center', vertical='center')
                cell.border = border_thin
        
        current_row += 1
        
        # Valores de totales
        cell = worksheet.cell(row=current_row, column=4, value=total_general_debe)
        cell.number_format = '$ #,##0.00'
        cell.font = Font(bold=True, size=10)
        cell.border = border_thin
        
        cell = worksheet.cell(row=current_row, column=5, value=total_general_haber)
        cell.number_format = '$ #,##0.00'
        cell.font = Font(bold=True, size=10)
        cell.border = border_thin
        

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos del libro mayor"""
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