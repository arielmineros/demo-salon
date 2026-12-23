# models/reports/balance_general.py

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

class BalanceGeneral(BaseReport):
    report_name = 'balance_general'
    report_title = 'Balance General'
    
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
        """Esta funciÃ³n ya no se usa - ahora usamos cuentas_logs con lÃ³gica de fechas"""
        return ""

    def _calculate_utilidad_perdida(self, params):
        """Calcula la utilidad/pérdida usando la misma lógica que balance_resultados.py"""
        try:
            _logger.info("Calculating utilidad/perdida for balance general")
            
            company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
            move_status = params.get('move_status')
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            acumulativo = params.get('acumulativo', False)
            
            # Normalizar date_from
            date_from = date_from or None
            
            move_condition = 'posted' if move_status == 'posted' else False
            
            # code_store es JSONB con llave = id de la compañía raíz (root_id)
            root_company_id = raiz_companias(self.env, company_id)
            
            # 1. Obtener cuentas de resultado (igual que balance_resultados.py)
            accounts_query = """
            SELECT DISTINCT
                aa.code_store->>%(root_company_id)s as code,
                aa.name,
                aa.account_type,
                CASE 
                    WHEN aa.account_type IN ('income', 'income_other') THEN 'INGRESOS'
                    WHEN aa.account_type IN ('expense', 'expense_depreciation') THEN 'GASTOS'
                    WHEN aa.account_type = 'expense_direct_cost' THEN 'COSTOS'
                    ELSE 'OTROS'
                END as categoria
            FROM account_account aa
            WHERE aa.account_type IN ('income', 'income_other', 'expense', 'expense_depreciation', 'expense_direct_cost') 
            AND not (aa.code_store->>%(root_company_id)s) ~ '^[9]'
            ORDER BY aa.account_type DESC, aa.code_store->>%(root_company_id)s
            """
            
            self.env.cr.execute(accounts_query, {'root_company_id': root_company_id})
            accounts_data = self.env.cr.dictfetchall()
            
            if not accounts_data:
                _logger.warning("No se encontraron cuentas de resultado")
                return 0.0
            
            # 2. Obtener movimientos (igual que balance_resultados.py)
            move_status_condition = ""
            if move_condition:
                move_status_condition = "AND am.state = 'posted'"
            
            movements_query = """
            SELECT 
                aa.code_store->>%(root_company_id)s as code,
                aml.debit,
                aml.credit,
                am.date
            FROM account_move_line aml
            INNER JOIN account_move am ON aml.move_id = am.id
            INNER JOIN account_account aa ON aml.account_id = aa.id
            WHERE aa.account_type IN ('income', 'income_other', 'expense', 'expense_depreciation', 'expense_direct_cost') 
            AND not (aa.code_store->>%(root_company_id)s) ~ '^[9]'
            AND am.company_id IN %(company_id)s
            {move_status_condition}
            """.format(move_status_condition=move_status_condition)
            
            self.env.cr.execute(movements_query, {'company_id': company_id, 'root_company_id': root_company_id})
            movements_data = self.env.cr.dictfetchall()
            
            # 3. Procesar datos (igual que balance_resultados.py)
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
            
            # Convertir fechas
            if isinstance(date_to, str):
                date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
            if date_from and isinstance(date_from, str):
                date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
            
            # Procesar movimientos
            for movement in movements_data:
                code = movement.get('code', '')
                if code not in accounts_dict:
                    continue
                
                move_date = movement.get('date')
                debit = float(movement.get('debit', 0) or 0)
                credit = float(movement.get('credit', 0) or 0)
                
                if move_date and (debit > 0 or credit > 0):
                    try:
                        if isinstance(move_date, str):
                            move_date = datetime.strptime(move_date, '%Y-%m-%d').date()
                        
                        if date_from:
                            if move_date < date_from:
                                accounts_dict[code]['debe_previo'] += debit
                                accounts_dict[code]['haber_previo'] += credit
                            elif date_from <= move_date <= date_to:
                                accounts_dict[code]['debe_periodo'] += debit
                                accounts_dict[code]['haber_periodo'] += credit
                        else:
                            if move_date <= date_to:
                                accounts_dict[code]['debe_periodo'] += debit
                                accounts_dict[code]['haber_periodo'] += credit
                                
                    except Exception as date_error:
                        _logger.warning(f"Error processing date for account {code}: {date_error}")
                        accounts_dict[code]['debe_periodo'] += debit
                        accounts_dict[code]['haber_periodo'] += credit
            
            # 4. Calcular saldos (igual que balance_resultados.py)
            total_ingresos = 0.0
            total_gastos_costos = 0.0
            
            for code, data in accounts_dict.items():
                categoria = data['categoria']
                
                # Lógica de saldo previo
                if date_from and acumulativo:
                    if categoria == 'INGRESOS':
                        saldo_previo = data['haber_previo'] - data['debe_previo']
                    else:
                        saldo_previo = data['debe_previo'] - data['haber_previo']
                else:
                    saldo_previo = 0.0
                
                # Cálculo de saldo final
                if categoria == 'INGRESOS':
                    saldo_final = saldo_previo + data['haber_periodo'] - data['debe_periodo']
                    total_ingresos += saldo_final
                else:  # GASTOS y COSTOS
                    saldo_final = saldo_previo + data['debe_periodo'] - data['haber_periodo']
                    total_gastos_costos += saldo_final
            
            # 5. Calcular utilidad/pérdida
            utilidad_perdida = total_ingresos - total_gastos_costos
            
            _logger.info(f"Calculated utilidad/perdida: Ingresos={total_ingresos:.2f}, "
                        f"Gastos/Costos={total_gastos_costos:.2f}, Utilidad/Perdida={utilidad_perdida:.2f}")
            
            return utilidad_perdida
            
        except Exception as e:
            _logger.error(f"Error calculating utilidad/perdida: {str(e)}", exc_info=True)
            return 0.0

    def cuentas_logs(self, params):
        """VersiÃ³n simplificada que evita recursiÃ³n problemÃ¡tica - CON LOGS DETALLADOS"""
        company_id = ids_companias(params.get('company_id'))  # acepta un id (sv_reportes_eh) o varios
        move_status = params.get('move_status')
        date_from = params.get('date_from')
        date_to = params.get('date_to')
        acumulativo = params.get('acumulativo', False)
        
        # Normalizar date_from como sugiriÃ³ el usuario
        date_from = date_from or None
        
        move_condition = 'posted' if move_status == 'posted' else False

        _logger.info("="*80)
        _logger.info("INICIANDO BALANCE GENERAL CON LOGS DETALLADOS")
        _logger.info(f"ParÃ¡metros: company_id={company_id}, date_from={date_from}, date_to={date_to}")
        _logger.info(f"move_status={move_status}, acumulativo={acumulativo}")
        _logger.info("="*80)

        # Domain base
        base_domain = [
            ('account_id.account_type', 'in', [
                'asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable',
                'liability_current','liability_non_current','liability_payable','equity'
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
            if acct_type in ('asset_fixed','asset_cash','asset_current','asset_non_current','asset_receivable'):
                return "ACTIVO"
            if acct_type in ('liability_current','liability_non_current','liability_payable'):
                return "PASIVO"
            if acct_type == 'equity':
                return "CAPITAL"
            return "OTRO"

        # 2. Sumas por grupo calculadas en la base de datos (antes se cargaba cada
        # apunte hasta date_to y se sumaba en Python).
        # Sin acumulativo all_domain ya empieza en date_from: todo es del período.
        totales_por_grupo = self._sumas_por_grupo(
            all_domain, company_id, date_from if acumulativo else None, categoria_de)
        _logger.info("PASO 2: Total de grupos con movimientos: %s", len(totales_por_grupo))

        # 3. Obtener TODOS los grupos (incluso padres sin movimientos directos)
        all_groups = self.env['account.group'].search([], order="code_prefix_start asc")
        # Hijos por grupo, una sola vez (antes: un search por grupo y nivel)
        hijos = self._mapa_hijos_grupos(all_groups)
        _logger.info(f"PASO 3: Total de grupos en sistema: {len(all_groups)}")
        
        # 4. Mostrar movimientos directos + incluir padres necesarios para jerarquÃ­a
        # PERO calcular sumatoria (grupo + hijas) para la nueva columna
        resultado = []
        grupos_procesados = 0
        grupos_con_totales = 0
        
        # Primero, calcular sumatorias para todos los grupos
        sumatorias_por_grupo = {}
        for grupo in all_groups:
            if grupo.id in totales_por_grupo:
                # Obtener movimientos directos
                data_directa = totales_por_grupo[grupo.id]
                saldo_directo = self._calculate_balance_with_dates({
                    'debit_periodo': data_directa['debit_periodo'],
                    'credit_periodo': data_directa['credit_periodo'],
                    'debit_previo': data_directa['debit_previo'],
                    'credit_previo': data_directa['credit_previo']
                }, data_directa['categoria'], params)['saldo']
                
                # Calcular sumatoria (grupo + todas sus hijas)
                descendant_groups = self._get_descendant_groups(grupo, hijos)
                sumatoria_total = 0.0
                
                for desc_grupo in descendant_groups:
                    if desc_grupo.id in totales_por_grupo:
                        desc_data = totales_por_grupo[desc_grupo.id]
                        desc_saldo = self._calculate_balance_with_dates({
                            'debit_periodo': desc_data['debit_periodo'],
                            'credit_periodo': desc_data['credit_periodo'],
                            'debit_previo': desc_data['debit_previo'],
                            'credit_previo': desc_data['credit_previo']
                        }, desc_data['categoria'], params)['saldo']
                        sumatoria_total += desc_saldo
                
                sumatorias_por_grupo[grupo.id] = sumatoria_total
                _logger.debug(f"Grupo {grupo.code_prefix_start}: saldo_directo={saldo_directo:.2f}, sumatoria={sumatoria_total:.2f}")
        
        # FunciÃ³n para verificar si un grupo tiene descendientes con movimientos
        def tiene_descendientes_con_movimientos(grupo):
            descendant_groups = self._get_descendant_groups(grupo, hijos)
            for desc_grupo in descendant_groups:
                if desc_grupo.id != grupo.id and desc_grupo.id in totales_por_grupo:
                    return True
            return False
        
        # FunciÃ³n para obtener la categorÃ­a de un grupo sin movimientos directos
        def obtener_categoria_de_descendientes(grupo):
            descendant_groups = self._get_descendant_groups(grupo, hijos)
            for desc_grupo in descendant_groups:
                if desc_grupo.id in totales_por_grupo:
                    return totales_por_grupo[desc_grupo.id]['categoria']
            return 'OTRO'
        
        for grupo in all_groups:
            grupos_procesados += 1
            
            # LÃ"GICA EXPANDIDA: Incluir grupo si:
            # 1. Tiene movimientos directos, O
            # 2. No tiene movimientos directos PERO tiene descendientes con movimientos (para mostrar jerarquÃ­a)
            
            if grupo.id in totales_por_grupo:
                # Caso 1: Grupo con movimientos directos
                data = totales_por_grupo[grupo.id]
                
                total_debit_periodo = data['debit_periodo']
                total_credit_periodo = data['credit_periodo']
                total_debit_previo = data['debit_previo']
                total_credit_previo = data['credit_previo']
                categoria = data['categoria']
                
                # Calcular saldo usando la misma lÃ³gica
                vals = {
                    'debit_periodo': total_debit_periodo,
                    'credit_periodo': total_credit_periodo,
                    'debit_previo': total_debit_previo,
                    'credit_previo': total_credit_previo
                }
                
                saldo_data = self._calculate_balance_with_dates(vals, categoria, params)
                saldo_directo = saldo_data['saldo']
                sumatoria = sumatorias_por_grupo.get(grupo.id, 0.0)
                
                # FILTRO: Solo incluir si el saldo directo != 0 O si la sumatoria != 0
                if saldo_directo != 0 or sumatoria != 0:
                    grupos_con_totales += 1
                    sumatoria = abs(sumatoria)
                    
                    _logger.debug(f"GRUPO CON MOVIMIENTOS: {grupo.code_prefix_start} - {grupo.name}")
                    _logger.debug(f"  Saldo directo: {saldo_directo:.2f}, Sumatoria: {sumatoria:.2f}")
                    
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
                        'es_padre_sin_movimientos': False  # Tiene movimientos directos
                    })
                else:
                    _logger.debug(f"Grupo FILTRADO (sin saldo ni sumatoria): {grupo.code_prefix_start}")
                    
            elif tiene_descendientes_con_movimientos(grupo):
                # Caso 2: Grupo SIN movimientos directos PERO con descendientes que sÃ­ tienen
                categoria = obtener_categoria_de_descendientes(grupo)
                sumatoria = sumatorias_por_grupo.get(grupo.id, 0.0)
                
                if sumatoria != 0:  # Solo incluir si la sumatoria de descendientes != 0
                    grupos_con_totales += 1
                    
                    _logger.debug(f"GRUPO PADRE SIN MOVIMIENTOS (para jerarquÃ­a): {grupo.code_prefix_start} - {grupo.name}")
                    _logger.debug(f"  Saldo directo: 0.00, Sumatoria: {sumatoria:.2f}")
                    
                    resultado.append({
                        'group_id': grupo.id,
                        'name': grupo.name,
                        'code': grupo.code_prefix_start,
                        'code_prefix_start': grupo.code_prefix_start,
                        'total_debit': 0.0,
                        'total_credit': 0.0,
                        'balance': 0.0,  # Sin movimientos directos
                        'sumatoria': sumatoria,  # Pero sÃ­ tiene sumatoria de descendientes
                        'previo': 0.0,
                        'categoria': categoria,
                        'parent_id': grupo.parent_id.id if grupo.parent_id else None,
                        'nivel': self._calculate_nivel_from_code(grupo.code_prefix_start),
                        'movimientos_directos_periodo': 0,
                        'movimientos_directos_previo': 0,
                        'es_padre_sin_movimientos': True  # Marcador para formato especial
                    })
                else:
                    _logger.debug(f"Grupo padre sin sumatoria: {grupo.code_prefix_start}")
            else:
                # Caso 3: Grupo sin movimientos directos ni descendientes con movimientos
                _logger.debug(f"Grupo SIN movimientos ni descendientes: {grupo.code_prefix_start}")

        _logger.info(f"PASO 4: Grupos procesados: {grupos_procesados}, Grupos con totales: {grupos_con_totales}")
        _logger.info(f"RESULTADO FINAL: {len(resultado)} grupos en el balance")
        _logger.info("="*80)

        return resultado

    def _get_descendant_groups(self, group, hijos=None):
        """Obtiene un grupo y todos sus descendientes recursivamente - CON LOGS"""
        if hijos is not None:
            return self._descendientes_en_mapa(group, hijos)
        descendants = [group]
        children = self.env['account.group'].search([('parent_id', '=', group.id)])
        
        _logger.debug(f"Grupo {group.code_prefix_start} tiene {len(children)} hijos directos")
        
        for child in children:
            _logger.debug(f"  Procesando hijo: {child.code_prefix_start}")
            child_descendants = self._get_descendant_groups(child)
            descendants.extend(child_descendants)
            _logger.debug(f"  Hijo {child.code_prefix_start} agregÃ³ {len(child_descendants)} descendientes")
        
        total_descendants = len(descendants)
        if total_descendants > 10:  # Solo log detallado para grupos grandes
            descendant_codes = [d.code_prefix_start for d in descendants]
            _logger.debug(f"TOTAL descendientes de {group.code_prefix_start}: {total_descendants} -> {descendant_codes}")
        
        return descendants

    def _calculate_balance_with_dates(self, vals, categoria, params):
        """Aplica la lÃ³gica de cÃ¡lculo de saldos de la primera versiÃ³n"""
        date_from = params.get('date_from')
        acumulativo = params.get('acumulativo', False)
        
        debe_periodo = vals['debit_periodo']
        haber_periodo = vals['credit_periodo']
        debe_previo = vals['debit_previo']
        haber_previo = vals['credit_previo']
        
        # LÃ³gica de saldo previo (de la primera versiÃ³n)
        if date_from and acumulativo:
            # Solo calcular saldo previo si hay fecha de inicio y estÃ¡ activado acumulativo
            if categoria == 'ACTIVO':
                saldo_previo = debe_previo - haber_previo
            else:
                saldo_previo = haber_previo - debe_previo
        else:
            # Sin fecha de inicio o sin acumulativo, saldo previo es 0
            saldo_previo = 0.0
        
        # CÃ¡lculo de saldo final (de la primera versiÃ³n)
        if categoria == 'ACTIVO':
            saldo_final = saldo_previo + debe_periodo - haber_periodo
        else:
            saldo_final = saldo_previo - debe_periodo + haber_periodo
        
        return {
            'previo': saldo_previo,
            'debe': debe_periodo,
            'haber': haber_periodo,
            'saldo': saldo_final
        }

    def _calculate_nivel_from_code(self, code):
        """Calcula el nivel basado en la longitud del cÃ³digo"""
        if not code:
            return 1
        return len(code)

    def execute_query(self, params):
        """Ejecuta la nueva lÃ³gica usando cuentas_logs con operaciones de la primera versiÃ³n"""
        self.validate_parameters(params)
        
        try:
            _logger.info("Executing Balance General with simplified logic (no recursion)")
            
            # Validar tipos de parÃ¡metros
            company_id = params['company_id'] = ids_companias(params.get('company_id'))
            
            # 1. Obtener datos de grupos usando cuentas_logs simplificado
            grupo_cuentas = self.cuentas_logs(params)
            
            _logger.info('***************************** GRUPO DE CUENTAS SIMPLIFICADO ****************************')
            _logger.info(f"Processed {len(grupo_cuentas)} account groups with simplified logic")
            
            if not grupo_cuentas:
                _logger.warning("No se encontraron grupos de cuentas con movimientos")
                return []
            
            # 2. Procesar datos y construir jerarquÃ­a
            processed_data = self._process_group_data(grupo_cuentas, params)
            
            # 3. Aplicar filtro de nivel
            if processed_data:
                nivel_detalle = params.get('nivel_detalle', 3)
                filtered_data = self._apply_level_filter(processed_data, nivel_detalle)
                return filtered_data
            
            return processed_data
            
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
    
    def _process_group_data(self, grupo_cuentas, params):
        """Procesa los datos de grupos y construye la estructura jerÃ¡rquica"""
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
                    'saldo': grupo.get('balance', 0),  # Saldo directo
                    'sumatoria': grupo.get('sumatoria', 0),  # â† AGREGADO: pasar sumatoria
                    'previo': grupo.get('previo', 0),
                    'parent_id': grupo.get('parent_id'),
                    'nivel': grupo.get('nivel', 1),
                    'es_total': True,
                    'account_type': 'group'
                }
                processed_groups.append(processed_group)
            
            # Construir jerarquÃ­a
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
        """VERSIÃ"N CORREGIDA: Construye jerarquÃ­a completa asegurando que se incluyan todas las cuentas padre"""
        try:
            _logger.info(f"Building hierarchy from {len(groups)} groups")
        
            # Crear diccionario por group_id para bÃºsqueda rÃ¡pida
            groups_dict = {group['group_id']: group for group in groups}
        
            # Obtener TODOS los grupos de cuenta para asegurar jerarquÃ­a completa
            all_account_groups = self.env['account.group'].search([], order="code_prefix_start asc")
            # {id: id del padre} para _is_ancestor_of (antes recorría la lista en cada llamada)
            padres = {g.id: g.parent_id.id for g in all_account_groups}
            
            # Identificar todos los parent_ids que se referencian
            referenced_parent_ids = set()
            for group in groups:
                if group.get('parent_id'):
                    referenced_parent_ids.add(group['parent_id'])
        
            # FunciÃ³n recursiva para agregar todos los ancestros necesarios
            def add_ancestors(group_id, processed_ids):
                if group_id in processed_ids or group_id in groups_dict:
                    return
                    
                try:
                    parent_group = self.env['account.group'].browse(group_id)
                    if parent_group.exists():
                        # Determinar categorÃ­a basada en los descendientes
                        categoria = 'OTRO'
                        for group in groups:
                            if self._is_ancestor_of(group_id, group.get('group_id'), padres):
                                categoria = group.get('categoria', 'OTRO')
                                break
                        
                        # Crear entrada para el ancestro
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
                        _logger.debug(f"Agregando ancestro faltante: {parent_group.code_prefix_start} - {parent_group.name}")
                        
                        # Recursivamente agregar sus ancestros
                        if parent_group.parent_id:
                            add_ancestors(parent_group.parent_id.id, processed_ids)
                            
                except Exception as e:
                    _logger.warning(f"Error al buscar grupo ancestro {group_id}: {str(e)}")
            
            # Agregar todos los ancestros necesarios
            processed_ancestor_ids = set()
            for parent_id in referenced_parent_ids:
                add_ancestors(parent_id, processed_ancestor_ids)
            
            # TambiÃ©n agregar cuentas de primer nivel siempre
            for account_group in all_account_groups:
                # Si es cuenta de primer nivel (sin padre) y de las categorÃ­as principales
                if not account_group.parent_id:
                    # Determinar si pertenece a nuestras categorÃ­as principales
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
                            'es_cuenta_mayor': True  # Marcador especial para cuentas mayores
                        }
                        
                        groups_dict[account_group.id] = first_level_entry
                        _logger.debug(f"Agregando cuenta mayor de primer nivel: {account_group.code_prefix_start} - {account_group.name}")
            
            # Convertir diccionario de vuelta a lista
            all_groups = list(groups_dict.values())
        
            # Recalcular sumatorias para todos los grupos
            for group in all_groups:
                group_id = group['group_id']
                total_sumatoria = 0.0
            
                for other_group in all_groups:
                    if self._is_descendant_of(other_group, group_id, groups_dict):
                        total_sumatoria += other_group.get('saldo', 0.0)
            
                # Si el grupo tiene saldo propio, incluirlo
                if group.get('saldo', 0.0) != 0:
                    total_sumatoria += group.get('saldo', 0.0)
            
                group['sumatoria'] = total_sumatoria
        
            # Calcular nivel_display basado en la jerarquÃ­a
            for group in all_groups:
                group['nivel_display'] = self._calculate_display_level(group, groups_dict)
        
            # Determinar quÃ© cuentas tienen hijas
            self._mark_accounts_with_children(all_groups, groups_dict)
        
            # Separar por categorÃ­a y ordenar
            activos = [g for g in all_groups if g['categoria'] == 'ACTIVO']
            pasivos = [g for g in all_groups if g['categoria'] == 'PASIVO']
            capital = [g for g in all_groups if g['categoria'] == 'CAPITAL']
        
            # Ordenar cada categorÃ­a por cÃ³digo
            activos.sort(key=lambda x: x['code'])
            pasivos.sort(key=lambda x: x['code'])
            capital.sort(key=lambda x: x['code'])
        
            # Combinar pasivos y capital
            pasivos_capital = pasivos + capital
            for group in pasivos_capital:
                group['categoria'] = 'PASIVO_CAPITAL'
        
            # Combinar todo
            result = activos + pasivos_capital
        
            # _logger.info(f"Built hierarchy with {len(result)} items")
            _logger.info("="*80)
            _logger.info("VERIFICACIÓN DE NIVELES EN LA JERARQUÍA")
            nivel_counts = {}
            for item in result:
                nivel = item.get('nivel', 0)
                nivel_counts[nivel] = nivel_counts.get(nivel, 0) + 1

            for nivel in sorted(nivel_counts.keys()):
                _logger.info(f"Nivel {nivel} dígitos: {nivel_counts[nivel]} cuentas")
            _logger.info("="*80)

            _logger.info(f"Built hierarchy with {len(result)} items")
            return result
        
        except Exception as e:
            _logger.error(f"Error building hierarchy: {str(e)}", exc_info=True)
            return groups

    def _mark_accounts_with_children(self, groups, groups_dict):
        """Marca las cuentas que tienen hijas para controlar si mostrar saldo o no"""
        try:
            # Crear set de parent_ids para identificar quÃ© cuentas tienen hijas
            parent_ids = set()
            for group in groups:
                if group.get('parent_id'):
                    parent_ids.add(group['parent_id'])
            
            # Marcar cuentas que tienen hijas
            for group in groups:
                group_id = group.get('group_id')
                nivel_display = group.get('nivel_display', 0)
                
                # Para cuentas de nivel 3 (nivel_display = 2), verificar si tienen hijas
                if nivel_display == 2:  # Nivel 3
                    has_children = group_id in parent_ids
                    group['has_children'] = has_children
                    group['show_saldo'] = not has_children  # Solo mostrar saldo si NO tiene hijas
                    
                    _logger.debug(f"Cuenta nivel 3: {group.get('code')} - Tiene hijas: {has_children} - Mostrar saldo: {group['show_saldo']}")
                else:
                    # Para otros niveles, usar la lÃ³gica normal
                    group['has_children'] = group_id in parent_ids
                    group['show_saldo'] = True
                    
        except Exception as e:
            _logger.error(f"Error marking accounts with children: {str(e)}", exc_info=True)
            # En caso de error, marcar todas como que deben mostrar saldo
            for group in groups:
                group['has_children'] = False
                group['show_saldo'] = True

    def _calculate_display_level(self, group, groups_dict):
        """Calcula el nivel de display basado en la jerarquÃ­a parent_id"""
        level = 0
        current_group = group
        
        while current_group and current_group.get('parent_id'):
            level += 1
            parent_id = current_group.get('parent_id')
            current_group = groups_dict.get(parent_id)
            if level > 10:  # Prevenir bucles infinitos
                break
        
        return level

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
                item_nivel = item.get('nivel', 1)  # nivel = longitud del código
            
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
        """Genera un archivo Excel con formato jerÃ¡rquico"""
        try:
            _logger.info(f"Generating Excel with {len(data)} records")
            
            # Crear workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Balance General"
            
            # Separar datos por categorÃ­a
            activo_data = [row for row in data if row.get('categoria') in ['ACTIVO']]
            pasivo_capital_data = [row for row in data if row.get('categoria') in ['PASIVO', 'CAPITAL', 'PASIVO_CAPITAL']]
            
            _logger.info(f"Activos: {len(activo_data)}, Pasivos/Capital: {len(pasivo_capital_data)}")
            
            # Crear balance en formato jerÃ¡rquico
            self._create_hierarchical_balance(ws, activo_data, pasivo_capital_data, params or {})
            
            # Guardar en BytesIO
            output = BytesIO()
            wb.save(output)
            output.seek(0)
            
            return output.getvalue()
            
        except Exception as e:
            _logger.error(f"Error generating Excel: {str(e)}", exc_info=True)
            raise UserError(f"Error al generar el archivo Excel: {str(e)}")

    def execute_query_with_params(self, params):
        """Ejecuta la consulta y guarda los parÃ¡metros para usar en generate_excel"""
        self._params = params
        return self.execute_query(params)

    def generate_excel_with_params(self, data):
        """Wrapper que pasa los parÃ¡metros guardados a generate_excel"""
        return self.generate_excel(data, getattr(self, '_params', {}))

    def _format_date_spanish(self, date_obj):
        """Convierte fecha a formato espaÃ±ol"""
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

    def _create_hierarchical_balance(self, worksheet, activo_data, pasivo_data, params):
        """Crea balance general en formato de dos columnas lado a lado con totales - VERSIÃ"N ACTUALIZADA CON UTILIDAD/PÃ‰RDIDA"""
    
        # Configurar estilos
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10)
        total_font = Font(bold=True, size=10)
        detail_font = Font(size=9)
        grand_total_font = Font(bold=True, size=11, color='000000')
        utilidad_font = Font(bold=True, size=10, color='006400')  # Verde para utilidad
        perdida_font = Font(bold=True, size=10, color='800000')   # Rojo oscuro para pérdida
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'), 
                        top=Side(style='thin'), bottom=Side(style='thin'))
    
        # Obtener informaciÃ³n de la empresa
        company_name = "Empresa"
        if params.get('company_id'):
            try:
                company_name = nombre_companias(self.env, params['company_id'])
            except:
                pass
    
        # Encabezado - Nombre de la empresa
        worksheet.merge_cells('A1:I1')
        cell = worksheet['A1']
        cell.value = company_name
        cell.font = title_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
    
        # TÃ­tulo del reporte con fechas y nivel
        date_from = params.get('date_from')
        date_to = params.get('date_to', '')
        nivel_detalle = params.get('nivel_detalle', 3)
    
        if date_from and date_to:
            try:
                date_from_str = self._format_date_spanish(date_from)
                date_to_str = self._format_date_spanish(date_to)
                # report_title = f"Balance General del {date_from_str} al {date_to_str} (Nivel {nivel_detalle})"
                report_title = f"Balance General al {date_to_str}"
            except:
                report_title = f"Balance General al {date_to_str}"
        elif date_to:
            try:
                date_to_str = self._format_date_spanish(date_to)
                report_title = f"Balance General al {date_to_str}"
            except:
                report_title = f"Balance General al {date_to}"
        else:
            report_title = f"Balance General (Nivel {nivel_detalle})"
        
        worksheet.merge_cells('A2:I2')
        cell = worksheet['A2']
        cell.value = report_title
        cell.font = subtitle_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
    
        # LÃ­nea vacÃ­a
        current_row = 4
    
        # Sin fila de encabezados (Cuenta / Saldo / Total), como el Balance
        # General formal: se pasa directo a los títulos de sección.

        # TÃ­tulos de secciones
        # ACTIVO
        cell = worksheet.cell(row=current_row, column=1, value="ACTIVOS")
        cell.font = Font(bold=True, size=12)
    
        # PASIVO+CAPITAL
        cell = worksheet.cell(row=current_row, column=5, value="PASIVOS Y CAPITAL")
        cell.font = Font(bold=True, size=12)
    
        current_row += 1
    
        # Calcular totales principales usando sumatoria de cuentas de nivel mÃ¡s alto
        total_activos = 0
        for item in activo_data:
            if item.get('nivel_display') == 0:
                total_activos = item.get('sumatoria', 0)
                break
    
        # Buscar la cuenta principal de PASIVOS+CAPITAL (nivel_display = 0)
        total_pasivos_capital_original = 0
        for item in pasivo_data:
            if item.get('nivel_display') == 0:
                total_pasivos_capital_original = item.get('sumatoria', 0)
                break
    
        # Si no encontramos cuentas de nivel 0, usar la suma de nivel 1
        if total_activos == 0:
            total_activos = sum(item.get('sumatoria', 0) for item in activo_data if item.get('nivel_display') == 1)
    
        if total_pasivos_capital_original == 0:
            total_pasivos_capital_original = sum(item.get('sumatoria', 0) for item in pasivo_data if item.get('nivel_display') == 1)
    
        # NUEVO: Calcular utilidad/pérdida usando la misma lógica que balance_resultados.py
        utilidad_perdida = self._calculate_utilidad_perdida(params)
        _logger.info(f"Utilidad/Pérdida calculada: {utilidad_perdida:.2f}")
    
        # Escribir datos en paralelo
        max_rows = max(len(activo_data), len(pasivo_data))
    
        for i in range(max_rows):
            # Columna ACTIVO (A-C)
            if i < len(activo_data):
                account = activo_data[i]
                self._write_account_row_simplified(worksheet, account, current_row, 1, total_font, detail_font)
        
            # Columna PASIVO+CAPITAL (E-G)
            if i < len(pasivo_data):
                account = pasivo_data[i]
                self._write_account_row_simplified(worksheet, account, current_row, 5, total_font, detail_font)
        
            current_row += 1
    
        # NUEVO: Agregar utilidad/pérdida antes del total final
        if utilidad_perdida >= 0:
            utilidad_text = "EXCEDENTE DEL EJERCICIO"
            utilidad_value_font = utilidad_font
        else:
            utilidad_text = "EXCEDENTE DEL EJERCICIO"
            utilidad_value_font = perdida_font
    
        # Mostrar utilidad/pérdida en la columna de pasivos
        cell = worksheet.cell(row=current_row, column=5, value=utilidad_text)
        cell.font = utilidad_value_font
    
        cell = worksheet.cell(row=current_row, column=7, value=abs(utilidad_perdida))
        cell.font = utilidad_value_font
        cell.number_format = '$ #,##0.00'
    
        current_row += 1
    
        # Calcular total final incluyendo utilidad/pérdida
        total_pasivos_capital_final = total_pasivos_capital_original + utilidad_perdida
    
        # Agregar filas de totales generales
        # Total ACTIVOS
        cell = worksheet.cell(row=current_row, column=1, value="TOTAL ACTIVOS")
        cell.font = grand_total_font
    
        cell = worksheet.cell(row=current_row, column=3, value=total_activos)
        cell.font = grand_total_font
        cell.number_format = '$ #,##0.00'
    
        # Total PASIVOS Y CAPITAL (modificado para incluir utilidad/pérdida)
        cell = worksheet.cell(row=current_row, column=5, value="TOTAL PASIVOS Y CAPITAL")
        cell.font = grand_total_font
    
        cell = worksheet.cell(row=current_row, column=7, value=total_pasivos_capital_final)
        cell.font = grand_total_font
        cell.number_format = '$ #,##0.00'
    
        current_row += 1
    
        # Espacio antes de firmas
        current_row += 3
    
        # SecciÃ³n de firmas
        self._add_signature_section_simplified(worksheet, current_row, params)
    
        # Ajustar anchos de columna - MODIFICADO para nueva estructura
        worksheet.column_dimensions['A'].width = 35  # Cuenta ACTIVO
        worksheet.column_dimensions['B'].width = 15  # Saldo ACTIVO
        worksheet.column_dimensions['C'].width = 15  # Total ACTIVO
        worksheet.column_dimensions['D'].width = 3   # Separador
        worksheet.column_dimensions['E'].width = 35  # Cuenta PASIVO
        worksheet.column_dimensions['F'].width = 15  # Saldo PASIVO
        worksheet.column_dimensions['G'].width = 15  # Total PASIVO
    
        # Congelar paneles (título y fila ACTIVOS / PASIVOS Y CAPITAL)
        worksheet.freeze_panes = 'A5'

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
            _logger.error(f"Error checking if {ancestor_id} is ancestor of {descendant_id}: {str(e)}")
            return False

    def _write_account_row_simplified(self, worksheet, account, row, start_col, total_font, detail_font):
        """Escribe una fila de cuenta con la nueva lógica simplificada y formato corregido"""
        if not account:
            return

        nivel_display = account.get('nivel_display', 0)
        es_padre_sin_movimientos = account.get('es_padre_sin_movimientos', False)
        es_cuenta_mayor = account.get('es_cuenta_mayor', False)
        nivel = account.get('nivel', 1)  # Nivel basado en longitud del código

        # LÓGICA DE FORMATO:
        # - Cuentas mayores (primer nivel): Sin saldo/total, formato normal
        # - Cuentas de nivel 2 y 3: Negrita
        # - Cuentas de nivel 4 en adelante: Formato normal
    
        if es_cuenta_mayor or nivel_display == 0:
            # Cuenta mayor de primer nivel
            font = Font(bold=False, size=10, color='000000')
            show_amounts = False
        elif nivel_display <= 2:  # Niveles 2 y 3
            font = Font(bold=True, size=10, color='000000')
            show_amounts = True
        else:  # Nivel 4 en adelante
            font = detail_font
            show_amounts = True

        # Indentación basada en nivel_display
        indent = "  " * nivel_display

        # Nombre de cuenta
        account_name = account.get('name', '')
        if isinstance(account_name, dict):
            account_name = account_name.get('es_ES', str(account_name))

        account_display = f"{indent}{account.get('code', '')} {account_name}"

        # Escribir nombre de cuenta
        cell = worksheet.cell(row=row, column=start_col, value=account_display)
        cell.font = font

        if not show_amounts:
            # Para cuentas mayores, no mostrar montos
            return

        saldo = float(account.get('saldo', 0) or 0)
        sumatoria = float(account.get('sumatoria', 0) or 0)
        has_children = account.get('has_children', False)

        # NUEVA LÓGICA: Desde nivel 3 (4 dígitos) en adelante
        # Si la cuenta tiene hijas, mostrar sumatoria en lugar de saldo individual
        if nivel >= 3 and has_children:
            # Mostrar sumatoria en columna "Saldo" para cuentas con hijas
            if sumatoria != 0:
                cell = worksheet.cell(row=row, column=start_col + 1, value=sumatoria)
                cell.number_format = '$ #,##0.00'
                cell.font = font
        else:
            # Mostrar saldo individual si existe (para cuentas sin hijas o nivel < 3)
            if saldo != 0:
                cell = worksheet.cell(row=row, column=start_col + 1, value=saldo)
                cell.number_format = '$ #,##0.00'
                cell.font = font

        # Mostrar sumatoria en la columna Total SOLO para cuentas de segundo nivel (2 dígitos)
        if nivel == 2 and sumatoria != 0:
            cell = worksheet.cell(row=row, column=start_col + 2, value=sumatoria)
            cell.number_format = '$ #,##0.00'
            cell.font = Font(bold=True, size=10, color='000000')

        # Log para debug del formato aplicado
        _logger.debug(f"Formato aplicado: {account.get('code')} - Nivel: {nivel}, "
                    f"Nivel display: {nivel_display}, Has children: {has_children}, "
                    f"Es cuenta mayor: {es_cuenta_mayor}, Show amounts: {show_amounts}, "
                    f"Saldo: {saldo:.2f}, Sumatoria: {sumatoria:.2f}")
    
    def _add_signature_section_simplified(self, worksheet, start_row, params):
        """Agrega la secciÃ³n de firmas ajustada para la estructura simplificada"""
        
        # LÃ­neas de firma
        signature_row = start_row
        
        # Representante Legal - Fusionar columnas A y B
        worksheet.merge_cells(f'A{signature_row}:B{signature_row}')
        cell = worksheet.cell(row=signature_row, column=1, value="_" * 35)
        cell.alignment = Alignment(horizontal='center')
        
        # Contador - Columnas C y D
        worksheet.merge_cells(f'C{signature_row}:D{signature_row}')
        cell = worksheet.cell(row=signature_row, column=3, value="_" * 35)
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor - Columnas E y F
        worksheet.merge_cells(f'E{signature_row}:F{signature_row}')
        cell = worksheet.cell(row=signature_row, column=5, value="_" * 35)
        cell.alignment = Alignment(horizontal='center')
        
        # Nombres/tÃ­tulos debajo de las lÃ­neas
        names_row = signature_row + 1
        
        representante = params.get('representante', 'Representante legal')
        contador = params.get('contador', 'Contador')
        auditor = params.get('auditor', 'Auditor')
        
        # Representante Legal
        worksheet.merge_cells(f'A{names_row}:B{names_row}')
        cell = worksheet.cell(row=names_row, column=1, value=representante)
        cell.alignment = Alignment(horizontal='center')
        
        # Contador
        worksheet.merge_cells(f'C{names_row}:D{names_row}')
        cell = worksheet.cell(row=names_row, column=3, value=contador)
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor
        worksheet.merge_cells(f'E{names_row}:F{names_row}')
        cell = worksheet.cell(row=names_row, column=5, value=auditor)
        cell.alignment = Alignment(horizontal='center')
        
        # TÃ­tulos de los roles
        roles_row = names_row + 1
        
        # Representante Legal
        worksheet.merge_cells(f'A{roles_row}:B{roles_row}')
        cell = worksheet.cell(row=roles_row, column=1, value="Representante Legal")
        cell.alignment = Alignment(horizontal='center')
        
        # Contador
        worksheet.merge_cells(f'C{roles_row}:D{roles_row}')
        cell = worksheet.cell(row=roles_row, column=3, value="Contador")
        cell.alignment = Alignment(horizontal='center')
        
        # Auditor
        worksheet.merge_cells(f'E{roles_row}:F{roles_row}')
        cell = worksheet.cell(row=roles_row, column=5, value="Auditor")
        cell.alignment = Alignment(horizontal='center')

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos del balance"""
        df = pd.DataFrame(data)
        if not df.empty:
            columns_order = ['categoria', 'code', 'name', 'nivel_display', 'es_total', 'debe', 'haber', 'saldo', 'previo']
            existing_columns = [col for col in columns_order if col in df.columns]
            df = df[existing_columns]
            
            column_names = ['CategorÃ­a', 'CÃ³digo', 'Nombre Cuenta', 'Nivel', 'Es Total', 'Debe', 'Haber', 'Saldo', 'Saldo Previo']
            df.columns = column_names[:len(existing_columns)]
        
        return df.to_csv(index=False).encode('utf-8')