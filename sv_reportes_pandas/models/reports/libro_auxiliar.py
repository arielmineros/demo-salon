# models/reports/libro_auxiliar.py
"""Libro Auxiliar: apuntes contables de las cuentas elegidas.

Mismo formato que el Mayor Auxiliar (encabezado de cuenta con saldo inicial,
detalle, TOTAL por cuenta), pero el detalle es cada apunte contable
(account.move.line) de la cuenta, con su saldo acumulado.
"""

from .base_report import BaseReport
from datetime import datetime
from odoo.exceptions import UserError
import psycopg2
import logging
import pandas as pd
from io import BytesIO
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

_logger = logging.getLogger(__name__)


def _lista_ids(valor):
    """Ids como lista de enteros: acepta un id, una lista/tupla de ids o un recordset."""
    if hasattr(valor, 'ids'):
        return list(valor.ids)
    if not valor:
        return []
    if isinstance(valor, (list, tuple, set)):
        return [int(v) for v in valor]
    return [int(valor)]


class LibroAuxiliar(BaseReport):
    report_name = 'libro_auxiliar'
    report_title = 'Libro Auxiliar'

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
            # Una o varias compañías (campo company_ids del asistente)
            'company_ids': {
                'type': 'many2many',
                'string': 'Compañías',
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
                'help': 'Cuentas cuyos apuntes contables se muestran en el libro auxiliar',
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

    # ------------------------------------------------------------------
    # Consultas
    # ------------------------------------------------------------------
    def get_query(self, params):
        """Método abstracto requerido: la consulta de apuntes."""
        return self.get_apuntes_query(params)

    def _condicion_estado(self, params):
        return "AND am.state = 'posted'" if params.get('move_status') == 'posted' else ""

    def get_saldos_query(self, params):
        """Saldo anterior y debe/haber del período por cuenta."""
        return f"""
        SELECT
            aml.account_id,
            COALESCE(SUM(aml.debit - aml.credit) FILTER (WHERE am.date < %(date_from)s), 0) as previo,
            COALESCE(SUM(aml.debit) FILTER (WHERE am.date >= %(date_from)s), 0) as debe,
            COALESCE(SUM(aml.credit) FILTER (WHERE am.date >= %(date_from)s), 0) as haber
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        WHERE aml.account_id = ANY(%(cuenta_ids)s)
          AND am.company_id = ANY(%(company_ids)s)
          AND am.date <= %(date_to)s
          {self._condicion_estado(params)}
        GROUP BY aml.account_id
        """

    def get_apuntes_query(self, params):
        """Apuntes contables del período de las cuentas elegidas."""
        return f"""
        SELECT
            aml.id,
            aml.account_id,
            am.date,
            am.name as asiento_name,
            am.ref as referencia,
            aml.name as concepto,
            aml.debit,
            aml.credit
        FROM account_move_line aml
        INNER JOIN account_move am ON aml.move_id = am.id
        WHERE aml.account_id = ANY(%(cuenta_ids)s)
          AND am.company_id = ANY(%(company_ids)s)
          AND am.date >= %(date_from)s
          AND am.date <= %(date_to)s
          {self._condicion_estado(params)}
        ORDER BY aml.account_id, am.date, am.name, aml.id
        """

    def _preparar_parametros(self, params):
        """Normaliza compañías, cuentas y fechas en params."""
        company_ids = (_lista_ids(params.get('company_ids')) or _lista_ids(params.get('company_id'))
                       or [self.env.company.id])
        companias = self.env['res.company'].browse(company_ids)
        params['company_ids'] = company_ids

        cuenta_ids = _lista_ids(params.get('cuenta'))
        if not cuenta_ids:
            raise UserError("Seleccione al menos una cuenta para el Libro Auxiliar.")
        params['cuenta_ids'] = cuenta_ids

        for clave in ('date_from', 'date_to'):
            if isinstance(params.get(clave), str):
                params[clave] = datetime.strptime(params[clave], '%Y-%m-%d').date()
        return companias

    def execute_query(self, params):
        """Devuelve las filas del reporte: cuenta, saldo inicial, apuntes y total."""
        self.validate_parameters(params)
        try:
            companias = self._preparar_parametros(params)

            self.env.cr.execute(self.get_saldos_query(params), params)
            saldos = {fila['account_id']: fila for fila in self.env.cr.dictfetchall()}

            self.env.cr.execute(self.get_apuntes_query(params), params)
            apuntes = self.env.cr.dictfetchall()
            _logger.info("Libro Auxiliar: %s apuntes de %s cuentas", len(apuntes), len(params['cuenta_ids']))

            # Código y nombre de la cuenta según la compañía (código por compañía en Odoo 18)
            cuentas = self.env['account.account'].with_company(companias[:1]).browse(params['cuenta_ids'])
            return self._armar_filas(cuentas.sorted(lambda c: (c.code or '', c.id)), saldos, apuntes, params)

        except UserError:
            raise
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")

    def _armar_filas(self, cuentas, saldos, apuntes, params):
        apuntes_por_cuenta = {}
        for apunte in apuntes:
            apuntes_por_cuenta.setdefault(apunte['account_id'], []).append(apunte)

        filas = []
        for cuenta in cuentas:
            saldo = saldos.get(cuenta.id, {})
            previo = float(saldo.get('previo') or 0)
            debe = float(saldo.get('debe') or 0)
            haber = float(saldo.get('haber') or 0)
            base = {'code': cuenta.code or '', 'name': cuenta.name or ''}

            filas.append(dict(base, tipo_fila='cuenta', saldo_inicial=previo,
                              saldo_final=previo + debe - haber))

            if previo:
                filas.append(dict(base, tipo_fila='movimiento', date=params.get('date_from'),
                                  concepto='SALDO INICIAL', referencia='', asiento_name='',
                                  debe_periodo=previo if previo > 0 else 0,
                                  haber_periodo=-previo if previo < 0 else 0,
                                  saldo_acumulado=previo))

            saldo_acumulado = previo
            lineas = apuntes_por_cuenta.get(cuenta.id, [])
            for apunte in lineas:
                mov_debe = float(apunte.get('debit') or 0)
                mov_haber = float(apunte.get('credit') or 0)
                saldo_acumulado += mov_debe - mov_haber
                filas.append(dict(base, tipo_fila='movimiento',
                                  date=apunte.get('date'),
                                  concepto=apunte.get('concepto') or '',
                                  referencia=apunte.get('referencia') or '',
                                  asiento_name=apunte.get('asiento_name') or '',
                                  debe_periodo=mov_debe,
                                  haber_periodo=mov_haber,
                                  saldo_acumulado=saldo_acumulado))

            if lineas or previo:
                filas.append(dict(base, tipo_fila='total_cuenta', concepto='TOTAL',
                                  debe_periodo=debe, haber_periodo=haber,
                                  saldo_acumulado=previo + debe - haber))
        return filas

    # ------------------------------------------------------------------
    # Excel (mismos estilos que el Mayor Auxiliar)
    # ------------------------------------------------------------------
    def generate_excel(self, data, params=None):
        """Excel en modo write_only (streaming), como el Mayor Auxiliar."""
        try:
            wb = Workbook(write_only=True)
            ws = wb.create_sheet("Libro Auxiliar")
            self._crear_libro_auxiliar(ws, data, params or {})
            output = BytesIO()
            wb.save(output)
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
                date_obj = datetime.strptime(date_obj, '%Y-%m-%d').date()
            except ValueError:
                return date_obj
        meses = {
            1: 'enero', 2: 'febrero', 3: 'marzo', 4: 'abril',
            5: 'mayo', 6: 'junio', 7: 'julio', 8: 'agosto',
            9: 'septiembre', 10: 'octubre', 11: 'noviembre', 12: 'diciembre'
        }
        return f"{date_obj.day} de {meses.get(date_obj.month, date_obj.month)} de {date_obj.year}"

    def _crear_libro_auxiliar(self, worksheet, data, params):
        title_font = Font(bold=True, size=14)
        subtitle_font = Font(bold=True, size=12)
        header_font = Font(bold=True, size=10)
        account_font = Font(bold=True, size=11, color='000080')
        detail_font = Font(size=9)
        total_font = Font(bold=True, size=10)
        border_thin = Border(left=Side(style='thin'), right=Side(style='thin'),
                             top=Side(style='thin'), bottom=Side(style='thin'))
        centrado = Alignment(horizontal='center', vertical='center')
        header_fill = PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid')
        formato_monto = '$ #,##0.00'

        def celda(valor, font=None, number_format=None):
            cell = WriteOnlyCell(worksheet, value=valor)
            if font is not None:
                cell.font = font
            if number_format:
                cell.number_format = number_format
            return cell

        def monto(valor, font):
            """Celda de monto, vacía cuando el valor es cero."""
            return celda(valor, font, formato_monto) if valor != 0 else None

        # Configuración de la hoja (antes de la primera fila)
        for col, ancho in (('A', 12), ('B', 20), ('C', 40), ('D', 15),
                           ('E', 15), ('F', 15), ('G', 15)):
            worksheet.column_dimensions[col].width = ancho
        worksheet.freeze_panes = 'A6'
        for rango in ('A1:G1', 'A2:G2', 'A3:G3'):
            worksheet.merged_cells.add(rango)

        company_ids = params.get('company_ids') or _lista_ids(params.get('company_id')) or [self.env.company.id]
        company_name = ', '.join(self.env['res.company'].browse(company_ids).mapped('name')) or "Empresa"

        date_from_str = self._format_date_spanish(params.get('date_from'))
        date_to_str = self._format_date_spanish(params.get('date_to'))
        report_title = f"Libro Auxiliar del {date_from_str} al {date_to_str}"

        cuentas = self.env['account.account'].browse(params.get('cuenta_ids') or [])
        subtitulo = "Apuntes contables de las cuentas seleccionadas"
        if len(cuentas) == 1:
            subtitulo = f"Apuntes contables de la cuenta {cuentas.code} - {cuentas.name}"

        def titulo(valor, font):
            cell = celda(valor, font)
            cell.alignment = centrado
            return [cell]

        worksheet.append(titulo(company_name, title_font))
        worksheet.append(titulo(report_title, subtitle_font))
        worksheet.append(titulo(subtitulo, Font(size=10, italic=True)))
        worksheet.append([])

        # Encabezados de columnas (fila 5)
        fila = []
        for header in ['Fecha', 'Asiento', 'Concepto', 'Referencia', 'Debe', 'Haber', 'Saldo']:
            cell = celda(header, header_font)
            cell.border = border_thin
            cell.fill = header_fill
            cell.alignment = centrado
            fila.append(cell)
        worksheet.append(fila)

        for row_data in data:
            tipo_fila = row_data.get('tipo_fila', 'cuenta')

            if tipo_fila == 'cuenta':
                account_display = f"{row_data.get('code', '')} - {row_data.get('name', '')}"
                saldo_inicial = float(row_data.get('saldo_inicial', 0) or 0)
                fila = ["", None, celda(account_display, account_font), None, None, None,
                        monto(abs(saldo_inicial), account_font)]

            elif tipo_fila == 'total_cuenta':
                fila = ["", None, celda(row_data.get('concepto', 'TOTAL'), total_font), None,
                        monto(float(row_data.get('debe_periodo', 0) or 0), total_font),
                        monto(float(row_data.get('haber_periodo', 0) or 0), total_font),
                        monto(abs(float(row_data.get('saldo_acumulado', 0) or 0)), total_font)]

            else:
                fecha = row_data.get('date')
                fila = [celda(fecha, detail_font, 'DD/MM/YYYY') if fecha else None,
                        celda(row_data.get('asiento_name', ''), detail_font),
                        celda(row_data.get('concepto', ''), detail_font),
                        celda(row_data.get('referencia', ''), detail_font),
                        monto(float(row_data.get('debe_periodo', 0) or 0), detail_font),
                        monto(float(row_data.get('haber_periodo', 0) or 0), detail_font),
                        monto(abs(float(row_data.get('saldo_acumulado', 0) or 0)), detail_font)]

            worksheet.append(fila)

    def generate_csv(self, data):
        """CSV con los datos del libro auxiliar"""
        df = pd.DataFrame(data)
        if not df.empty:
            columnas = [
                ('tipo_fila', 'Tipo Fila'), ('code', 'Código'), ('name', 'Nombre Cuenta'),
                ('date', 'Fecha'), ('asiento_name', 'Asiento'), ('concepto', 'Concepto'),
                ('referencia', 'Referencia'),
                ('debe_periodo', 'Debe'), ('haber_periodo', 'Haber'),
                ('saldo_acumulado', 'Saldo Acumulado'), ('saldo_inicial', 'Saldo Inicial'),
            ]
            existentes = [(c, n) for c, n in columnas if c in df.columns]
            df = df[[c for c, _ in existentes]]
            df.columns = [n for _, n in existentes]
        return df.to_csv(index=False).encode('utf-8')
