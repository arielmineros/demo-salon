# models/reports/balance_resultados.py

from .base_report import BaseReport, ids_companias, nombre_companias
# from .base_report import dte_filtro_activo, dte_dominio_emitidos  # filtro DTE desactivado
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

# Tipos de cuenta de resultado: los mismos que usa el Pérdidas y Ganancias nativo.
TIPOS_RESULTADO = ['income', 'income_other', 'expense', 'expense_depreciation', 'expense_direct_cost']

class BalanceResultados(BaseReport):
    report_name = 'balance_resultados'
    report_title = 'Estado de Resultados'
    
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
                'required': True,
                'default': 4,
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
            'cuentas_analiticas': {
                'type': 'many2many',
                'string': 'Cuentas Analíticas',
                'required': False,
                'relation': 'account.analytic.account',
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

    def _get_analytic_ids(self, params):
        """Normaliza el parámetro cuentas_analiticas a una lista de IDs"""
        value = params.get('cuentas_analiticas')
        if not value:
            return []
        if isinstance(value, int):
            return [value]
        if hasattr(value, 'ids'):
            return list(value.ids)
        return list(value)

    def get_query(self, params):
        """Esta función ya no se usa - ahora usamos cuentas_logs_resultados"""
        return ""

    def cuentas_logs_resultados(self, params):
        """Versión para cuentas de resultado - IGUAL a cuentas_logs pero filtra las cuentas de resultado
        (los mismos tipos que el Pérdidas y Ganancias nativo: income, income_other, expense,
        expense_depreciation, expense_direct_cost)"""
        company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
        move_status = params.get('move_status')
        date_from = params.get('date_from')
        date_to = params.get('date_to')
        acumulativo = params.get('acumulativo', False)
        
        # Normalizar date_from
        date_from = date_from or None
        
        move_condition = 'posted' if move_status == 'posted' else False
        analytic_ids = self._get_analytic_ids(params)
        analytic_set = set(analytic_ids)

        _logger.info("="*80)
        _logger.info("INICIANDO ESTADO DE RESULTADOS CON GRUPOS DE CUENTAS")
        _logger.info(f"Parámetros: company_id={company_id}, date_from={date_from}, date_to={date_to}")
        _logger.info(f"move_status={move_status}, acumulativo={acumulativo}")
        _logger.info("="*80)

        # Domain base - CAMBIO: filtrar por cuentas de resultado y excluir las que empiezan con 9
        base_domain = [
            ('account_id.account_type', 'in', TIPOS_RESULTADO),
            ('move_id.company_id', 'in', company_id),
        ]
        
        # Filtro DTE desactivado temporalmente (por si se necesita luego).
        # En ambiente de pruebas (código '00') se muestran todos los asientos.
        # En producción solo se exige DTE procesado a lo que la empresa emite
        # (ventas y sujeto excluido); compras con CCF/NC/ND y asientos entran siempre.
        # if dte_filtro_activo(self.env, company_id):
        #     base_domain += dte_dominio_emitidos()

        if move_condition:
            base_domain.append(('move_id.state', '=', move_condition))

        # Convertir fechas
        if isinstance(date_to, str):
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
        if date_from and isinstance(date_from, str):
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()

        _logger.info(f"Fechas procesadas: date_from={date_from}, date_to={date_to}")

        # 1. Obtener TODOS los movimientos hasta date_to
        all_domain = base_domain.copy()
        # aml.date es la fecha de la partida (campo guardado e indexado en el apunte)
        all_domain.append(('date', '<=', date_to))
        if date_from and not acumulativo:
            # Sin acumulativo el saldo anterior no se usa (_calculate_balance_with_dates*
            # lo deja en 0): no hace falta leer los apuntes anteriores al período.
            all_domain.append(('date', '>=', date_from))
        
        def categoria_de(acct_type):
            if acct_type in ('income', 'income_other'):
                return "INGRESOS"
            if acct_type in ('expense', 'expense_depreciation'):
                return "GASTOS"
            if acct_type == 'expense_direct_cost':
                return "COSTOS"
            return "OTRO"

        # 2. Sumas por grupo calculadas en la base de datos (antes se cargaba cada
        # apunte y se sumaba en Python). Se excluyen las cuentas que empiezan con 9.
        totales_por_grupo = self._sumas_por_grupo(
            # sin acumulativo all_domain ya empieza en date_from: todo es del período
            all_domain, company_id, date_from if acumulativo else None, categoria_de,
            excluir=lambda cuenta: (cuenta.code or '').startswith('9'))
        for datos in totales_por_grupo.values():
            datos['analiticas'] = {}

        # Por cuenta analítica seleccionada (según su % de distribución): esto sí
        # necesita cada apunte, así que solo se cargan cuando se filtra por analítica
        # y con los campos justos.
        if analytic_set:
            grupo_de_cuenta = {cuenta_id: grupo_id
                               for grupo_id, datos in totales_por_grupo.items()
                               for cuenta_id in datos['cuentas']}
            lineas = self.env['account.move.line'].search_fetch(
                all_domain + [('account_id', 'in', list(grupo_de_cuenta))],
                ['account_id', 'date', 'debit', 'credit', 'analytic_distribution'])
            for linea in lineas:
                if not linea.analytic_distribution:
                    continue
                analiticas = totales_por_grupo[grupo_de_cuenta[linea.account_id.id]]['analiticas']
                es_previo = bool(date_from and linea.date < date_from)
                sufijo = 'previo' if es_previo else 'periodo'
                for key, pct in linea.analytic_distribution.items():
                    factor = (pct or 0.0) / 100.0
                    for aid in {int(x) for x in key.split(',')} & analytic_set:
                        acc = analiticas.setdefault(aid, {
                            'debit_periodo': 0.0, 'credit_periodo': 0.0,
                            'debit_previo': 0.0, 'credit_previo': 0.0,
                        })
                        acc['debit_' + sufijo] += linea.debit * factor
                        acc['credit_' + sufijo] += linea.credit * factor

        _logger.info("PASO 2: Total de grupos con movimientos: %s", len(totales_por_grupo))

        # 3. Obtener TODOS los grupos
        all_groups = self.env['account.group'].search([], order="code_prefix_start asc")
        # Hijos por grupo, una sola vez (antes: un search por grupo y nivel)
        hijos = self._mapa_hijos_grupos(all_groups)
        _logger.info(f"PASO 3: Total de grupos en sistema: {len(all_groups)}")
        
        # 4. Calcular sumatorias
        sumatorias_por_grupo = {}
        for grupo in all_groups:
            if grupo.id in totales_por_grupo:
                data_directa = totales_por_grupo[grupo.id]
                saldo_directo = self._calculate_balance_with_dates_resultados({
                    'debit_periodo': data_directa['debit_periodo'],
                    'credit_periodo': data_directa['credit_periodo'],
                    'debit_previo': data_directa['debit_previo'],
                    'credit_previo': data_directa['credit_previo']
                }, data_directa['categoria'], params)['saldo']
                
                descendant_groups = self._get_descendant_groups(grupo, hijos)
                sumatoria_total = 0.0
                
                for desc_grupo in descendant_groups:
                    if desc_grupo.id in totales_por_grupo:
                        desc_data = totales_por_grupo[desc_grupo.id]
                        desc_saldo = self._calculate_balance_with_dates_resultados({
                            'debit_periodo': desc_data['debit_periodo'],
                            'credit_periodo': desc_data['credit_periodo'],
                            'debit_previo': desc_data['debit_previo'],
                            'credit_previo': desc_data['credit_previo']
                        }, desc_data['categoria'], params)['saldo']
                        sumatoria_total += desc_saldo
                
                sumatorias_por_grupo[grupo.id] = sumatoria_total
        
        # Funciones auxiliares
        def tiene_descendientes_con_movimientos(grupo):
            descendant_groups = self._get_descendant_groups(grupo, hijos)
            for desc_grupo in descendant_groups:
                if desc_grupo.id != grupo.id and desc_grupo.id in totales_por_grupo:
                    return True
            return False
        
        def obtener_categoria_de_descendientes(grupo):
            descendant_groups = self._get_descendant_groups(grupo, hijos)
            for desc_grupo in descendant_groups:
                if desc_grupo.id in totales_por_grupo:
                    return totales_por_grupo[desc_grupo.id]['categoria']
            return 'OTRO'
        
        # 5. Construir resultado
        resultado = []
        grupos_con_totales = 0
        
        for grupo in all_groups:
            if grupo.id in totales_por_grupo:
                data = totales_por_grupo[grupo.id]
                
                total_debit_periodo = data['debit_periodo']
                total_credit_periodo = data['credit_periodo']
                total_debit_previo = data['debit_previo']
                total_credit_previo = data['credit_previo']
                categoria = data['categoria']
                
                vals = {
                    'debit_periodo': total_debit_periodo,
                    'credit_periodo': total_credit_periodo,
                    'debit_previo': total_debit_previo,
                    'credit_previo': total_credit_previo
                }
                
                saldo_data = self._calculate_balance_with_dates_resultados(vals, categoria, params)
                saldo_directo = saldo_data['saldo']
                analiticas = {
                    aid: self._calculate_balance_with_dates_resultados(a_vals, categoria, params)['saldo']
                    for aid, a_vals in data['analiticas'].items()
                }
                sumatoria = sumatorias_por_grupo.get(grupo.id, 0.0)
                
                if saldo_directo != 0 or sumatoria != 0:
                    grupos_con_totales += 1
                    sumatoria = abs(sumatoria)
                    
                    resultado.append({
                        'group_id': grupo.id,
                        'name': grupo.name,
                        'code': grupo.code_prefix_start,
                        'code_prefix_start': grupo.code_prefix_start,
                        'total_debit': saldo_data['debe'],
                        'total_credit': saldo_data['haber'],
                        'balance': saldo_directo,
                        'sumatoria': sumatoria,
                        'previo': saldo_data['previo'],
                        'categoria': categoria,
                        'parent_id': grupo.parent_id.id if grupo.parent_id else None,
                        'nivel': self._calculate_nivel_from_code(grupo.code_prefix_start),
                        'movimientos_directos_periodo': data['count_periodo'],
                        'movimientos_directos_previo': data['count_previo'],
                        'es_padre_sin_movimientos': False,
                        'analiticas': analiticas
                    })
                    
            elif tiene_descendientes_con_movimientos(grupo):
                categoria = obtener_categoria_de_descendientes(grupo)
                sumatoria = sumatorias_por_grupo.get(grupo.id, 0.0)
                
                if sumatoria != 0:
                    grupos_con_totales += 1
                    
                    resultado.append({
                        'group_id': grupo.id,
                        'name': grupo.name,
                        'code': grupo.code_prefix_start,
                        'code_prefix_start': grupo.code_prefix_start,
                        'total_debit': 0.0,
                        'total_credit': 0.0,
                        'balance': 0.0,
                        'sumatoria': sumatoria,
                        'previo': 0.0,
                        'categoria': categoria,
                        'parent_id': grupo.parent_id.id if grupo.parent_id else None,
                        'nivel': self._calculate_nivel_from_code(grupo.code_prefix_start),
                        'movimientos_directos_periodo': 0,
                        'movimientos_directos_previo': 0,
                        'es_padre_sin_movimientos': True,
                        'analiticas': {}
                    })

        _logger.info(f"PASO 4: Grupos procesados: {len(all_groups)}, Grupos con totales: {grupos_con_totales}")
        _logger.info(f"RESULTADO FINAL: {len(resultado)} grupos en el estado de resultados")
        _logger.info("="*80)

        return resultado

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

    def _calculate_balance_with_dates_resultados(self, vals, categoria, params):
        """Aplica la lógica de cálculo de saldos para cuentas de resultado"""
        date_from = params.get('date_from')
        acumulativo = params.get('acumulativo', False)
        
        debe_periodo = vals['debit_periodo']
        haber_periodo = vals['credit_periodo']
        debe_previo = vals['debit_previo']
        haber_previo = vals['credit_previo']
        
        # Lógica de saldo previo
        if date_from and acumulativo:
            if categoria == 'INGRESOS':
                saldo_previo = haber_previo - debe_previo
            else:  # GASTOS y COSTOS
                saldo_previo = debe_previo - haber_previo
        else:
            saldo_previo = 0.0
        
        # Cálculo de saldo final
        if categoria == 'INGRESOS':
            saldo_final = saldo_previo + haber_periodo - debe_periodo
        else:  # GASTOS y COSTOS
            saldo_final = saldo_previo + debe_periodo - haber_periodo
        
        return {
            'previo': saldo_previo,
            'debe': debe_periodo,
            'haber': haber_periodo,
            'saldo': saldo_final
        }

    def _calculate_nivel_from_code(self, code):
        """Calcula el nivel basado en la longitud del código"""
        if not code:
            return 1
        return len(code)

    def execute_query(self, params):
        """Ejecuta la nueva lógica usando cuentas_logs_resultados"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Estado de Resultados with account groups")
            
            # Validar tipos de parámetros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # 1. Obtener datos de grupos usando cuentas_logs_resultados
            grupo_cuentas = self.cuentas_logs_resultados(params)
            
            _logger.info(f"Processed {len(grupo_cuentas)} account groups")
            
            if not grupo_cuentas:
                _logger.warning("No se encontraron grupos de cuentas con movimientos")
                return []
            
            # 2. Procesar datos y construir jerarquía
            processed_data = self._process_group_data(grupo_cuentas, params)
            
            # 3. Aplicar filtro de nivel
            if processed_data:
                nivel_detalle = params.get('nivel_detalle', 4)
                filtered_data = self._apply_level_filter(processed_data, nivel_detalle)
                return filtered_data
            
            return processed_data
            
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _process_group_data(self, grupo_cuentas, params):
        """Procesa los datos de grupos y construye la estructura jerárquica"""
        try:
            _logger.info(f"Processing {len(grupo_cuentas)} account groups")
            
            # Convertir datos a formato compatible
            processed_groups = []
            for grupo in grupo_cuentas:
                processed_group = {
                    'group_id': grupo.get('group_id'),
                    'code': grupo.get('code_prefix_start', ''),
                    'name': grupo.get('name', ''),
                    'categoria': grupo.get('categoria'),
                    'debe': grupo.get('total_debit', 0),
                    'haber': grupo.get('total_credit', 0),
                    'saldo': grupo.get('balance', 0),
                    'sumatoria': grupo.get('sumatoria', 0),
                    'previo': grupo.get('previo', 0),
                    'parent_id': grupo.get('parent_id'),
                    'nivel': grupo.get('nivel', 1),
                    'es_total': True,
                    'account_type': 'group',
                    'analiticas': grupo.get('analiticas', {})
                }
                processed_groups.append(processed_group)
            
            # Construir jerarquía
            hierarchical_data = self._build_hierarchy_from_groups(processed_groups)
            
            return hierarchical_data
            
        except Exception as e:
            _logger.error(f"Error processing group data: {str(e)}", exc_info=True)
            raise UserError(f"Error procesando datos de grupos: {str(e)}")
    
    def _is_descendant_of(self, child_group, ancestor_id, groups_dict):
        """Verifica si child_group es descendiente de ancestor_id"""
        current_group = child_group
        depth = 0
    
        while current_group and current_group.get('parent_id') and depth < 10:
            if current_group.get('parent_id') == ancestor_id:
                return True
            parent_id = current_group.get('parent_id')
            current_group = groups_dict.get(parent_id)
            depth += 1
    
        return False

    def _build_hierarchy_from_groups(self, groups):
        """Construye jerarquía completa asegurando que se incluyan todas las cuentas padre"""
        try:
            _logger.info(f"Building hierarchy from {len(groups)} groups")
        
            # Crear diccionario por group_id
            groups_dict = {group['group_id']: group for group in groups}
        
            # Obtener TODOS los grupos de cuenta
            all_account_groups = self.env['account.group'].search([], order="code_prefix_start asc")
            # {id: id del padre} para _is_ancestor_of (antes recorría la lista en cada llamada)
            padres = {g.id: g.parent_id.id for g in all_account_groups}
            
            # Identificar todos los parent_ids referenciados
            referenced_parent_ids = set()
            for group in groups:
                if group.get('parent_id'):
                    referenced_parent_ids.add(group['parent_id'])
        
            # Función recursiva para agregar ancestros
            def add_ancestors(group_id, processed_ids):
                if group_id in processed_ids or group_id in groups_dict:
                    return
                    
                try:
                    parent_group = self.env['account.group'].browse(group_id)
                    if parent_group.exists():
                        # Determinar categoría basada en descendientes
                        categoria = 'OTRO'
                        for group in groups:
                            if self._is_ancestor_of(group_id, group.get('group_id'), padres):
                                categoria = group.get('categoria', 'OTRO')
                                break
                        
                        ancestor_entry = {
                            'group_id': parent_group.id,
                            'code': parent_group.code_prefix_start,
                            'name': parent_group.name,
                            'categoria': categoria,
                            'debe': 0.0,
                            'haber': 0.0,
                            'saldo': 0.0,
                            'sumatoria': 0.0,
                            'previo': 0.0,
                            'parent_id': parent_group.parent_id.id if parent_group.parent_id else None,
                            'nivel': self._calculate_nivel_from_code(parent_group.code_prefix_start),
                            'es_total': True,
                            'account_type': 'group',
                            'es_padre_sin_movimientos': True
                        }
                        
                        groups_dict[group_id] = ancestor_entry
                        processed_ids.add(group_id)
                        
                        if parent_group.parent_id:
                            add_ancestors(parent_group.parent_id.id, processed_ids)
                            
                except Exception as e:
                    _logger.warning(f"Error al buscar grupo ancestro {group_id}: {str(e)}")
            
            # Agregar ancestros necesarios
            processed_ancestor_ids = set()
            for parent_id in referenced_parent_ids:
                add_ancestors(parent_id, processed_ancestor_ids)
            
            # Agregar cuentas de primer nivel
            for account_group in all_account_groups:
                if not account_group.parent_id:
                    has_descendants_in_data = False
                    categoria_descendiente = 'OTRO'
                    
                    for group in groups:
                        if self._is_ancestor_of(account_group.id, group.get('group_id'), padres):
                            has_descendants_in_data = True
                            categoria_descendiente = group.get('categoria', 'OTRO')
                            break
                    
                    if has_descendants_in_data and account_group.id not in groups_dict:
                        first_level_entry = {
                            'group_id': account_group.id,
                            'code': account_group.code_prefix_start,
                            'name': account_group.name,
                            'categoria': categoria_descendiente,
                            'debe': 0.0,
                            'haber': 0.0,
                            'saldo': 0.0,
                            'sumatoria': 0.0,
                            'previo': 0.0,
                            'parent_id': None,
                            'nivel': self._calculate_nivel_from_code(account_group.code_prefix_start),
                            'es_total': True,
                            'account_type': 'group',
                            'es_padre_sin_movimientos': True,
                            'es_cuenta_mayor': True
                        }
                        
                        groups_dict[account_group.id] = first_level_entry
            
            # Convertir a lista
            all_groups = list(groups_dict.values())
        
            # Recalcular sumatorias
            for group in all_groups:
                group_id = group['group_id']
                total_sumatoria = 0.0
            
                for other_group in all_groups:
                    if self._is_descendant_of(other_group, group_id, groups_dict):
                        total_sumatoria += other_group.get('saldo', 0.0)
            
                if group.get('saldo', 0.0) != 0:
                    total_sumatoria += group.get('saldo', 0.0)
            
                group['sumatoria'] = total_sumatoria

                # Sumatoria por cuenta analítica (grupo + descendientes)
                analiticas_sumatoria = {}
                for other_group in all_groups:
                    if other_group is group or self._is_descendant_of(other_group, group_id, groups_dict):
                        for aid, saldo in other_group.get('analiticas', {}).items():
                            analiticas_sumatoria[aid] = analiticas_sumatoria.get(aid, 0.0) + saldo
                group['analiticas_sumatoria'] = analiticas_sumatoria
        
            # Calcular nivel_display
            for group in all_groups:
                group['nivel_display'] = self._calculate_display_level(group, groups_dict)
        
            # Marcar cuentas con hijas
            self._mark_accounts_with_children(all_groups, groups_dict)
        
            # Separar por categoría
            ingresos = [g for g in all_groups if g['categoria'] == 'INGRESOS']
            gastos = [g for g in all_groups if g['categoria'] == 'GASTOS']
            costos = [g for g in all_groups if g['categoria'] == 'COSTOS']
        
            # Ordenar por código
            ingresos.sort(key=lambda x: x['code'])
            gastos.sort(key=lambda x: x['code'])
            costos.sort(key=lambda x: x['code'])
        
            # Combinar gastos y costos
            gastos_costos = gastos + costos
            for group in gastos_costos:
                group['categoria'] = 'GASTOS_COSTOS'
        
            # Combinar todo
            result = ingresos + gastos_costos
        
            _logger.info(f"Built hierarchy with {len(result)} items")
            return result
        
        except Exception as e:
            _logger.error(f"Error building hierarchy: {str(e)}", exc_info=True)
            return groups

    def _mark_accounts_with_children(self, groups, groups_dict):
        """Marca las cuentas que tienen hijas"""
        try:
            parent_ids = set()
            for group in groups:
                if group.get('parent_id'):
                    parent_ids.add(group['parent_id'])
            
            for group in groups:
                group_id = group.get('group_id')
                nivel_display = group.get('nivel_display', 0)
                
                if nivel_display == 2:
                    has_children = group_id in parent_ids
                    group['has_children'] = has_children
                    group['show_saldo'] = not has_children
                else:
                    group['has_children'] = group_id in parent_ids
                    group['show_saldo'] = True
                    
        except Exception as e:
            _logger.error(f"Error marking accounts with children: {str(e)}", exc_info=True)
            for group in groups:
                group['has_children'] = False
                group['show_saldo'] = True

    def _calculate_display_level(self, group, groups_dict):
        """Calcula el nivel de display basado en la jerarquía parent_id"""
        level = 0
        current_group = group
        
        while current_group and current_group.get('parent_id'):
            level += 1
            parent_id = current_group.get('parent_id')
            current_group = groups_dict.get(parent_id)
            if level > 10:
                break
        
        return level

    def _is_ancestor_of(self, ancestor_id, descendant_id, all_groups):
        """Verifica si ancestor_id es ancestro de descendant_id"""
        if ancestor_id == descendant_id:
            return False

        if isinstance(all_groups, dict):
            # all_groups = {id: id del padre}; mismo recorrido (hasta 10 niveles)
            if descendant_id not in all_groups:
                return False
            actual = descendant_id
            depth = 0
            while all_groups.get(actual) and depth < 10:
                if all_groups[actual] == ancestor_id:
                    return True
                actual = all_groups[actual]
                depth += 1
            return False

        try:
            descendant_group = None
            for group in all_groups:
                if group.id == descendant_id:
                    descendant_group = group
                    break
            
            if not descendant_group:
                return False
            
            current_group = descendant_group
            depth = 0
            
            while current_group and current_group.parent_id and depth < 10:
                if current_group.parent_id.id == ancestor_id:
                    return True
                current_group = current_group.parent_id
                depth += 1
                
            return False
        except Exception as e:
            _logger.error(f"Error checking ancestry: {str(e)}")
            return False

    def _apply_level_filter(self, data, nivel_detalle):
        """Aplica filtro de nivel basado en la longitud del código de cuenta"""
        try:
            _logger.info(f"Applying level filter: nivel_detalle={nivel_detalle} (tipo: {type(nivel_detalle)})")
        
            # Convertir nivel_detalle a int si viene como string
            if isinstance(nivel_detalle, str):
                nivel_detalle = int(nivel_detalle)
        
            _logger.info(f"Nivel detalle convertido: {nivel_detalle} dígitos")
        
            filtered_data = []
            for item in data:
                item_nivel = item.get('nivel', 1)
            
                # Incluir si el nivel del código es menor o igual al solicitado
                if item_nivel <= nivel_detalle:
                    filtered_data.append(item)
                    _logger.debug(f"✓ Including: {item.get('code')} (nivel {item_nivel} <= {nivel_detalle})")
                else:
                    _logger.debug(f"✗ Excluding: {item.get('code')} (nivel {item_nivel} > {nivel_detalle})")
        
            _logger.info(f"Filtered from {len(data)} to {len(filtered_data)} items for level {nivel_detalle}")
            _logger.info("="*80)
        
            return filtered_data
        
        except Exception as e:
            _logger.error(f"Error applying level filter: {str(e)}", exc_info=True)
            return data

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con formato jerárquico"""
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Estado de Resultados"
            
            # Separar datos por categoría
            ingresos_data = [row for row in data if row.get('categoria') in ['INGRESOS']]
            gastos_costos_data = [row for row in data if row.get('categoria') in ['GASTOS', 'COSTOS', 'GASTOS_COSTOS']]
            
            _logger.info(f"Ingresos: {len(ingresos_data)}, Gastos/Costos: {len(gastos_costos_data)}")
            
            # Crear estado de resultados en formato vertical
            self._create_vertical_balance(ws, ingresos_data, gastos_costos_data, params or {})
            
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

    def _create_vertical_balance(self, worksheet, ingresos_data, gastos_data, params):
        """Crea estado de resultados en formato VERTICAL - Ingresos arriba, Gastos/Costos abajo"""
        
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10)
        section_font = Font(bold=True, size=12)
        total_font = Font(bold=True, size=10)
        detail_font = Font(size=9)
        grand_total_font = Font(bold=True, size=11, color='000000')
        utilidad_font = Font(bold=True, size=10, color='006400')  # Verde para utilidad
        perdida_font = Font(bold=True, size=10, color='800000')   # Rojo oscuro para pérdida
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
        worksheet.merge_cells('A1:C1')
        cell = worksheet['A1']
        cell.value = company_name
        cell.font = title_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Título del reporte con fechas y nivel
        date_from = params.get('date_from')
        date_to = params.get('date_to', '')
        nivel_detalle = params.get('nivel_detalle', 4)
        
        if date_from and date_to:
            try:
                date_from_str = self._format_date_spanish(date_from)
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Estado de Resultados del {date_from_str} al {date_to_str}"
            except:
                report_title = f"Estado de Resultados del {date_from} al {date_to}"
        elif date_to:
            try:
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Estado de Resultados al {date_to_str} (Nivel {nivel_detalle})"
            except:
                report_title = f"Estado de Resultados al {date_to} (Nivel {nivel_detalle})"
        else:
            report_title = f"Estado de Resultados (Nivel {nivel_detalle})"
            
        worksheet.merge_cells('A2:C2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Línea vacía
        current_row = 4
        
        # Cuentas analíticas: una columna por cuenta, antes de Saldo y Total
        analytic_ids = self._get_analytic_ids(params)
        analytic_names = {a.id: a.name for a in self.env['account.analytic.account'].browse(analytic_ids)}
        analytic_ids = [aid for aid in analytic_ids if aid in analytic_names]
        n_analytic = len(analytic_ids)
        analytic_col = {aid: 2 + idx for idx, aid in enumerate(analytic_ids)}
        saldo_col = 2 + n_analytic
        total_col = 3 + n_analytic

        # Sin fila de encabezados (Cuenta / Saldo / Total), como el Estado de
        # Resultados formal. Solo si se eligen cuentas analíticas se muestra,
        # porque sin ella no se sabría a qué cuenta analítica es cada columna.
        if analytic_ids:
            headers = ['Cuenta'] + [analytic_names[aid] for aid in analytic_ids] + ['Saldo', 'Total']
            for col, header in enumerate(headers, 1):
                cell = worksheet.cell(row=current_row, column=col, value=header)
                cell.font = header_font
                cell.border = border_thin
                cell.fill = PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid')
            current_row += 1
        
        # ============== SECCIÓN INGRESOS ==============
        cell = worksheet.cell(row=current_row, column=1, value="INGRESOS")
        cell.font = section_font
        current_row += 1
        
        # Escribir datos de ingresos
        for account in ingresos_data:
            self._write_account_row_vertical(worksheet, account, current_row, total_font, detail_font,
                                             saldo_col, total_col, analytic_col)
            current_row += 1
        
        # Calcular total de ingresos
        total_ingresos = 0
        for item in ingresos_data:
            if item.get('nivel_display') == 0:
                total_ingresos = item.get('sumatoria', 0)
                break
        
        if total_ingresos == 0:
            total_ingresos = sum(item.get('sumatoria', 0) for item in ingresos_data if item.get('nivel_display') == 1)
        
        # Fila de total de ingresos
        cell = worksheet.cell(row=current_row, column=1, value="TOTAL INGRESOS")
        cell.font = grand_total_font
        
        cell = worksheet.cell(row=current_row, column=total_col, value=total_ingresos)
        cell.font = grand_total_font
        cell.number_format = '$ #,##0.00'

        total_ingresos_analitico = self._totales_analiticos(ingresos_data, analytic_ids)
        for aid, valor in total_ingresos_analitico.items():
            cell = worksheet.cell(row=current_row, column=analytic_col[aid], value=valor)
            cell.font = grand_total_font
            cell.number_format = '$ #,##0.00'
        
        current_row += 2  # Espacio entre secciones
        
        # ============== SECCIÓN COSTOS Y GASTOS ==============
        cell = worksheet.cell(row=current_row, column=1, value="COSTOS Y GASTOS")
        cell.font = section_font
        current_row += 1
        
        # Escribir datos de gastos y costos
        for account in gastos_data:
            self._write_account_row_vertical(worksheet, account, current_row, total_font, detail_font,
                                             saldo_col, total_col, analytic_col)
            current_row += 1
        
        # Calcular total de gastos y costos
        total_gastos_costos = 0
        for item in gastos_data:
            if item.get('nivel_display') == 0:
                total_gastos_costos = item.get('sumatoria', 0)
                break
        
        if total_gastos_costos == 0:
            total_gastos_costos = sum(item.get('sumatoria', 0) for item in gastos_data if item.get('nivel_display') == 1)
        
        # Fila de total de gastos y costos
        cell = worksheet.cell(row=current_row, column=1, value="TOTAL COSTOS Y GASTOS")
        cell.font = grand_total_font
        
        cell = worksheet.cell(row=current_row, column=total_col, value=total_gastos_costos)
        cell.font = grand_total_font
        cell.number_format = '$ #,##0.00'

        total_gastos_analitico = self._totales_analiticos(gastos_data, analytic_ids)
        for aid, valor in total_gastos_analitico.items():
            cell = worksheet.cell(row=current_row, column=analytic_col[aid], value=valor)
            cell.font = grand_total_font
            cell.number_format = '$ #,##0.00'
        
        current_row += 2  # Espacio antes de utilidad
        
        # ============== UTILIDAD/PÉRDIDA ==============
        utilidad_perdida = total_ingresos - total_gastos_costos
        _logger.info(f"Utilidad/Pérdida calculada: Ingresos={total_ingresos:.2f}, Gastos/Costos={total_gastos_costos:.2f}, Resultado={utilidad_perdida:.2f}")
        
        if utilidad_perdida >= 0:
            utilidad_text = "EXCEDENTE DEL PERÍODO"
            utilidad_value_font = utilidad_font
        else:
            utilidad_text = "DÉFICIT DEL PERÍODO"
            utilidad_value_font = perdida_font
        
        cell = worksheet.cell(row=current_row, column=1, value=utilidad_text)
        cell.font = utilidad_value_font
        
        cell = worksheet.cell(row=current_row, column=total_col, value=abs(utilidad_perdida))
        cell.font = utilidad_value_font
        cell.number_format = '$ #,##0.00'

        for aid in analytic_ids:
            utilidad_analitica = total_ingresos_analitico.get(aid, 0.0) - total_gastos_analitico.get(aid, 0.0)
            cell = worksheet.cell(row=current_row, column=analytic_col[aid], value=abs(utilidad_analitica))
            cell.font = utilidad_value_font if utilidad_analitica >= 0 else perdida_font
            cell.number_format = '$ #,##0.00'
        
        current_row += 3  # Espacio antes de firmas
        
        # Sección de firmas
        self._add_signature_section_vertical(worksheet, current_row, params)
        
        # Ajustar anchos de columna
        worksheet.column_dimensions['A'].width = 40  # Cuenta
        for col in range(2, total_col + 1):
            worksheet.column_dimensions[get_column_letter(col)].width = 18  # Analíticas, Saldo, Total
        
        # Congelar paneles (título, encabezados si los hay y fila INGRESOS)
        worksheet.freeze_panes = 'A6' if analytic_ids else 'A5'

    def _totales_analiticos(self, data, analytic_ids):
        """Total por cuenta analítica de una sección, con el mismo criterio del total general"""
        totales = {}
        for aid in analytic_ids:
            total = 0.0
            for item in data:
                if item.get('nivel_display') == 0:
                    total = item.get('analiticas_sumatoria', {}).get(aid, 0.0)
                    break
            if total == 0:
                total = sum(item.get('analiticas_sumatoria', {}).get(aid, 0.0)
                            for item in data if item.get('nivel_display') == 1)
            totales[aid] = total
        return totales

    def _write_account_row_vertical(self, worksheet, account, row, total_font, detail_font,
                                    saldo_col=2, total_col=3, analytic_col=None):
        """Escribe una fila de cuenta en formato vertical"""
        if not account:
            return

        nivel_display = account.get('nivel_display', 0)
        es_padre_sin_movimientos = account.get('es_padre_sin_movimientos', False)
        es_cuenta_mayor = account.get('es_cuenta_mayor', False)
        nivel = account.get('nivel', 1)

        # Lógica de formato
        if es_cuenta_mayor or nivel_display == 0:
            font = Font(bold=False, size=10, color='000000')
            show_amounts = False
        elif nivel_display <= 2:
            font = Font(bold=True, size=10, color='000000')
            show_amounts = True
        else:
            font = detail_font
            show_amounts = True

        # Indentación
        indent = "  " * nivel_display

        # Nombre de cuenta
        account_name = account.get('name', '')
        if isinstance(account_name, dict):
            account_name = account_name.get('es_ES', str(account_name))

        account_display = f"{indent}{account.get('code', '')} {account_name}"

        # Escribir nombre
        cell = worksheet.cell(row=row, column=1, value=account_display)
        cell.font = font

        if not show_amounts:
            return

        for aid, col in (analytic_col or {}).items():
            valor = account.get('analiticas_sumatoria', {}).get(aid, 0.0)
            if valor != 0:
                cell = worksheet.cell(row=row, column=col, value=valor)
                cell.number_format = '$ #,##0.00'
                cell.font = font

        saldo = float(account.get('saldo', 0) or 0)
        sumatoria = float(account.get('sumatoria', 0) or 0)
        has_children = account.get('has_children', False)

        # Lógica de mostrar saldo o sumatoria
        if nivel >= 3 and has_children:
            if sumatoria != 0:
                cell = worksheet.cell(row=row, column=saldo_col, value=sumatoria)
                cell.number_format = '$ #,##0.00'
                cell.font = font
        else:
            if saldo != 0:
                cell = worksheet.cell(row=row, column=saldo_col, value=saldo)
                cell.number_format = '$ #,##0.00'
                cell.font = font

        # Mostrar sumatoria en Total solo para nivel 2
        if nivel == 2 and sumatoria != 0:
            cell = worksheet.cell(row=row, column=total_col, value=sumatoria)
            cell.number_format = '$ #,##0.00'
            cell.font = Font(bold=True, size=10, color='000000')
    
    def _add_signature_section_vertical(self, worksheet, start_row, params):
        """Agrega la sección de firmas para formato vertical"""
        
        # Líneas de firma
        signature_row = start_row
        
        representante = params.get('representante', 'Representante legal')
        contador = params.get('contador', 'Contador')
        auditor = params.get('auditor', 'Auditor')
        
        # Las tres firmas en una sola fila (A, B, C)
        # Representante Legal
        cell = worksheet.cell(row=signature_row, column=1, value="_" * 25)
        cell.alignment = Alignment(horizontal='center')
        
        # Contador
        cell = worksheet.cell(row=signature_row, column=2, value="_" * 25)
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor
        cell = worksheet.cell(row=signature_row, column=3, value="_" * 25)
        cell.alignment = Alignment(horizontal='center')
        
        # Nombres debajo de las líneas
        names_row = signature_row + 1
        
        # Representante Legal
        cell = worksheet.cell(row=names_row, column=1, value=representante)
        cell.alignment = Alignment(horizontal='center')
        
        # Contador
        cell = worksheet.cell(row=names_row, column=2, value=contador)
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor
        cell = worksheet.cell(row=names_row, column=3, value=auditor)
        cell.alignment = Alignment(horizontal='center')
        
        # Títulos de los roles
        roles_row = names_row + 1
        
        # Representante Legal
        cell = worksheet.cell(row=roles_row, column=1, value="Representante Legal")
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(size=9)
        
        # Contador
        cell = worksheet.cell(row=roles_row, column=2, value="Contador")
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(size=9)
        
        # Auditor
        cell = worksheet.cell(row=roles_row, column=3, value="Auditor")
        cell.alignment = Alignment(horizontal='center')
        cell.font = Font(size=9)

    def generate_csv(self, data):
        """Genera CSV con datos del estado de resultados"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = ['categoria', 'code', 'name', 'nivel_display', 'es_total', 'debe', 'haber', 'saldo', 'previo']
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = ['Categoría', 'Código', 'Nombre', 'Nivel', 'Es Total', 'Debe', 'Haber', 'Saldo', 'Saldo Previo']
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')