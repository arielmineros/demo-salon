# models/reports/base_report.py

from abc import ABC, abstractmethod
import pandas as pd
from io import BytesIO
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.worksheet.cell_range import CellRange
from odoo.exceptions import UserError


class HojaStreaming:
    """Hoja de Excel que se escribe en streaming (openpyxl write_only) pero
    se usa como una hoja normal: cell(row, column, value), hoja['A1'],
    merge_cells(...), column_dimensions y freeze_panes.

    Las filas quedan en memoria solo dentro de una ventana de VENTANA filas
    detrás de la última fila tocada; las anteriores se escriben al archivo y
    ya no se pueden modificar. Así un reporte de cientos de miles de filas no
    agota la memoria del worker.

    Anchos de columna y paneles fijos deben definirse antes de que se escriba
    la primera fila (openpyxl los escribe al inicio de la hoja); las
    combinaciones de celdas pueden agregarse en cualquier momento.
    """

    VENTANA = 50

    def __init__(self, workbook, titulo):
        self._ws = workbook.create_sheet(titulo)
        self._pendientes = {}   # fila -> {columna: WriteOnlyCell}
        self._escritas = 0      # última fila ya escrita al archivo
        self.column_dimensions = self._ws.column_dimensions

    @property
    def freeze_panes(self):
        return self._ws.freeze_panes

    @freeze_panes.setter
    def freeze_panes(self, valor):
        if self._escritas:
            raise ValueError("freeze_panes debe definirse antes de escribir filas")
        self._ws.freeze_panes = valor

    def cell(self, row, column, value=None):
        if row <= self._escritas:
            raise ValueError(
                "La fila %s ya se escribió al archivo (ventana de %s filas)"
                % (row, self.VENTANA))
        fila = self._pendientes.setdefault(row, {})
        celda = fila.get(column)
        if celda is None:
            celda = fila[column] = WriteOnlyCell(self._ws)
        if value is not None:
            celda.value = value
        if row - self.VENTANA > self._escritas:
            self._vaciar(row - self.VENTANA)
        return celda

    def __getitem__(self, coordenada):
        row, column = coordinate_to_tuple(coordenada)
        return self.cell(row, column)

    def merge_cells(self, range_string=None, start_row=None, start_column=None,
                    end_row=None, end_column=None):
        rango = CellRange(range_string=range_string, min_col=start_column,
                          min_row=start_row, max_col=end_column, max_row=end_row)
        # Se agrega directo a la colección: MultiCellRange.add() busca
        # duplicados recorriendo todos los rangos (cuadrático con miles de
        # partidas). Aquí cada rango es de una fila nueva, no se repite.
        rangos = self._ws.merged_cells.ranges
        if isinstance(rangos, set):
            rangos.add(rango)
        else:  # openpyxl < 3.1 usa lista
            rangos.append(rango)

    def _vaciar(self, hasta):
        for numero in range(self._escritas + 1, hasta + 1):
            fila = self._pendientes.pop(numero, None)
            if fila:
                self._ws.append([fila.get(c) for c in range(1, max(fila) + 1)])
            else:
                self._ws.append([])
        self._escritas = hasta

    def cerrar(self):
        """Escribe las filas que quedan en la ventana."""
        if self._pendientes:
            self._vaciar(max(self._pendientes))


def excel_streaming(titulo, escribir):
    """Crea un libro write_only con una HojaStreaming, llama escribir(hoja)
    y devuelve el contenido .xlsx."""
    libro = Workbook(write_only=True)
    hoja = HojaStreaming(libro, titulo)
    escribir(hoja)
    hoja.cerrar()
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()

def dte_filtro_activo(env, company_id):
    """Indica si los reportes deben exigir dte_estado = 'PROCESADO'.

    Se lee el código del ambiente de facturación electrónica de la compañía
    (sv_fe.ambiente.codigo): '00' = test (no se filtra), '01' = producción.
    Si no hay ambiente configurado o sv_fe no está instalado, se mantiene el filtro.
    Con varias compañías se filtra si alguna está en producción.
    """
    companias = env['res.company'].sudo().browse(ids_companias(company_id) if company_id else ())
    if 'fe_ambiente_id' not in companias._fields or not companias:
        return True
    return any((c.fe_ambiente_id.codigo or '').strip() != '00' for c in companias)


def ids_companias(valor):
    """Compañías del reporte como tupla de ids, para usar `IN %(company_id)s` en SQL y 'in' en dominios.

    Acepta lo que llegue en params['company_id']: un id, una lista/tupla de ids o un recordset.
    """
    if hasattr(valor, 'ids'):
        valor = valor.ids
    elif isinstance(valor, (int, str)) and not isinstance(valor, bool):
        valor = [valor]
    try:
        ids = tuple(int(v) for v in (valor or []))
    except (TypeError, ValueError):
        raise UserError(f"Compañía no válida: {valor!r}")
    if not ids:
        raise UserError("Seleccione al menos una compañía.")
    return ids


def nombre_companias(env, company_id):
    """Nombre de la compañía o, si son varias, sus nombres separados por coma."""
    return ', '.join(env['res.company'].browse(ids_companias(company_id)).mapped('name'))


def raiz_companias(env, company_id):
    """Id (texto) de la compañía raíz, que es la llave del código de cuenta (code_store).

    Las compañías elegidas deben compartir la raíz (la principal y sus sucursales), porque
    usan el mismo plan de cuentas.
    """
    raices = env['res.company'].browse(ids_companias(company_id)).root_id
    if len(raices) > 1:
        raise UserError("Las compañías seleccionadas deben ser de la misma empresa (la principal "
                        "y sus sucursales), porque los reportes contables usan un solo plan de cuentas.")
    return str(raices.id)


# Documentos de compra que la empresa emite y transmite a Hacienda
# (sv_fe.tipo_doc.codigo): factura de sujeto excluido.
DTE_COMPRAS_EMITIDOS = ('14',)


def dte_dominio_emitidos(prefijo='move_id.'):
    """Dominio de apuntes que exige dte_estado = 'PROCESADO' solo a los
    documentos que la empresa transmite a Hacienda: ventas (out_invoice,
    out_refund) y compras a sujeto excluido (código 14).

    El resto entra sin importar dte_estado, porque nunca se transmite:
    CCF, notas de crédito y notas de débito de proveedor (ya vienen emitidos por
    el proveedor) y los asientos contables (planilla, depreciación, ajustes...).
    `prefijo` es la ruta al account.move ('move_id.' desde account.move.line,
    '' desde account.move).
    """
    p = prefijo
    return [
        '|', (p + 'dte_estado', '=', 'PROCESADO'),
        '&', (p + 'move_type', 'not in', ['out_invoice', 'out_refund']),
             '|', (p + 'fe_codigo', '=', False),
                  (p + 'fe_codigo', 'not in', list(DTE_COMPRAS_EMITIDOS)),
    ]


def sql_saldos_cuentas(filtro_cuentas, solo_publicados):
    """Consulta de saldos por cuenta del Mayor Auxiliar y la Consulta de cuenta.

    Devuelve las columnas que daban las tres subconsultas por cuenta (code, id,
    name, type, previo, debe, haber) con un solo recorrido agrupado de los
    apuntes de la compañía hasta date_to. Solo cuentas con algún valor.
    `filtro_cuentas` es la condición SQL sobre `aa` (p. ej. "aa.id = ANY(...)").
    Parámetros: company_id, root_company_id, date_from, date_to.
    """
    estado = "AND am.state = 'posted'" if solo_publicados else ""
    periodo = "am.date >= %(date_from)s AND am.date <= %(date_to)s"
    return f"""
        SELECT
            aa.code_store->>%(root_company_id)s as code,
            aa.id,
            aa.name,
            aa.account_type as type,
            COALESCE(SUM(aml.debit) FILTER (WHERE am.date < %(date_from)s), 0)
              - COALESCE(SUM(aml.credit) FILTER (WHERE am.date < %(date_from)s), 0) as previo,
            COALESCE(SUM(aml.debit) FILTER (WHERE {periodo}), 0) as debe,
            COALESCE(SUM(aml.credit) FILTER (WHERE {periodo}), 0) as haber
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        INNER JOIN account_account aa ON aa.id = aml.account_id
        WHERE am.company_id IN %(company_id)s
          AND (am.date <= %(date_to)s OR am.date < %(date_from)s)
          AND {filtro_cuentas}
          {estado}
        GROUP BY aa.id
        HAVING COALESCE(SUM(aml.debit) FILTER (WHERE am.date < %(date_from)s), 0)
                 - COALESCE(SUM(aml.credit) FILTER (WHERE am.date < %(date_from)s), 0) != 0
            OR COALESCE(SUM(aml.debit) FILTER (WHERE {periodo}), 0) != 0
            OR COALESCE(SUM(aml.credit) FILTER (WHERE {periodo}), 0) != 0
        ORDER BY aa.code_store->>%(root_company_id)s, aa.id
    """


class BaseReport(ABC):
    """Abstract base class for all reports"""
    
    # Estos atributos deben ser definidos en las clases hijas
    report_name = None
    report_title = None
    
    def __init__(self, env):
        if not self.report_name or not self.report_title:
            raise ValueError("report_name and report_title must be defined in child class")
        self.env = env
        
    @property
    @abstractmethod
    def parameters(self):
        """Define los parámetros que acepta el reporte"""
        pass

    @abstractmethod
    def get_query(self, params):
        """Define la consulta SQL para el reporte"""
        pass

    @staticmethod
    def _mapa_hijos_grupos(grupos):
        """{parent_id: [hijos]} a partir de un recordset de account.group.

        Los hijos quedan en el orden del recordset; con el orden estándar de
        account.group (code_prefix_start, id) es el mismo que devolvería
        search([('parent_id', '=', id)])."""
        hijos = {}
        for grupo in grupos:
            hijos.setdefault(grupo.parent_id.id, []).append(grupo)
        return hijos

    @staticmethod
    def _descendientes_en_mapa(grupo, hijos):
        """El grupo y todos sus descendientes (preorden), usando el mapa de
        _mapa_hijos_grupos en lugar de un search por cada nivel."""
        resultado = []
        pendientes = [grupo]
        while pendientes:
            actual = pendientes.pop()
            resultado.append(actual)
            # al revés para que el primer hijo salga primero (igual que la recursión)
            pendientes.extend(reversed(hijos.get(actual.id, [])))
        return resultado

    def _sumas_por_grupo(self, domain, company_id, date_from, categoria_de, excluir=None):
        """Sumas de debe/haber por grupo de cuentas, calculadas en la base de datos.

        Reemplaza el recorrido apunte por apunte de Balance General y Estado de
        Resultados: un _read_group por cuenta (dos si hay saldo anterior que
        separar) y luego se reparte cada cuenta a su grupo. El resultado es el
        mismo diccionario que armaban esos ciclos:
        {group_id: {debit_periodo, credit_periodo, debit_previo, credit_previo,
                    count_periodo, count_previo, categoria, grupo, cuentas}}

        - `domain`: dominio completo de los apuntes (incluye fechas y filtros).
        - `date_from`: los apuntes con fecha anterior van a *_previo.
        - `categoria_de(account_type)`: categoría de la cuenta.
        - `excluir(cuenta)`: True para saltar la cuenta (p. ej. códigos 9).
        El código y el grupo de cada cuenta se leen con la compañía del reporte.
        """
        AML = self.env['account.move.line']
        sumas = {}

        def acumular(dominio, sufijo):
            for cuenta, debe, haber, cantidad in AML._read_group(
                    dominio, ['account_id'], ['debit:sum', 'credit:sum', '__count']):
                fila = sumas.setdefault(cuenta.id, {
                    'debit_periodo': 0.0, 'credit_periodo': 0.0,
                    'debit_previo': 0.0, 'credit_previo': 0.0,
                    'count_periodo': 0, 'count_previo': 0,
                })
                fila['debit_' + sufijo] += debe or 0.0
                fila['credit_' + sufijo] += haber or 0.0
                fila['count_' + sufijo] += cantidad

        if date_from:
            acumular(domain + [('date', '>=', date_from)], 'periodo')
            acumular(domain + [('date', '<', date_from)], 'previo')
        else:
            acumular(domain, 'periodo')

        cuentas = self.env['account.account'].with_company(ids_companias(company_id)[0]).browse(list(sumas))
        totales = {}
        for cuenta in cuentas.sorted(lambda c: c.id):
            if excluir and excluir(cuenta):
                continue
            grupo = cuenta.group_id
            if not grupo:
                continue
            datos = totales.setdefault(grupo.id, {
                'debit_periodo': 0.0, 'credit_periodo': 0.0,
                'debit_previo': 0.0, 'credit_previo': 0.0,
                'count_periodo': 0, 'count_previo': 0,
                'grupo': grupo, 'cuentas': [], 'categorias': set(),
            })
            for campo, valor in sumas[cuenta.id].items():
                datos[campo] += valor
            datos['cuentas'].append(cuenta.id)
            datos['categorias'].add(categoria_de(cuenta.account_type))

        # La categoría del grupo era la de la cuenta del primer apunte que se
        # recorría (orden estándar de account.move.line). Si todas las cuentas
        # del grupo tienen la misma, no hace falta buscarlo.
        for datos in totales.values():
            categorias = datos.pop('categorias')
            if len(categorias) == 1:
                datos['categoria'] = categorias.pop()
            else:
                primero = AML.search(domain + [('account_id', 'in', datos['cuentas'])], limit=1)
                datos['categoria'] = categoria_de(primero.account_id.account_type)
        return totales

    def _set_filtro_dte(self, params):
        """Agrega a params el flag que usan las consultas: %(filtrar_dte)s"""
        params['filtrar_dte'] = dte_filtro_activo(self.env, params.get('company_id'))

    def validate_parameters(self, params):
        """Valida que todos los parámetros requeridos estén presentes"""
        required_params = {k for k, v in self.parameters.items() if v.get('required')}
        provided_params = set(params.keys())
        
        missing_params = required_params - provided_params
        if missing_params:
            raise ValueError(f"Missing required parameters: {missing_params}")

    def execute_query(self, params):
        """Ejecuta la consulta SQL con los parámetros proporcionados"""
        self.validate_parameters(params)
        query = self.get_query(params)
        self.env.cr.execute(query, params)
        return self.env.cr.dictfetchall()

    def generate_excel(self, data, params=None):
        """Genera un archivo Excel con los datos"""
        df = pd.DataFrame(data)
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False)
        return output.getvalue()

    def generate_csv(self, data):
        """Genera un archivo CSV con los datos"""
        df = pd.DataFrame(data)
        return df.to_csv(index=False).encode('utf-8')