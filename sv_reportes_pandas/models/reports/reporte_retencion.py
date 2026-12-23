from .base_report import BaseReport, dte_filtro_activo
from .resumen_compras import _fecha_corta
from datetime import datetime
from io import BytesIO
import re

import pytz
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from odoo.exceptions import UserError


_CORRELATIVO = re.compile(r'^DTE-\d{2}-[A-Z0-9]{8}-(\d{15})$')


def _documento_con_guiones(documento):
    """NIT 0614-090382-002-1 (14 dígitos) o DUI 00127971-7 (9 dígitos), como el formato anterior;
    se guardan sin guiones."""
    limpio = (documento or '').replace('-', '').strip()
    if limpio.isdigit() and len(limpio) == 14:
        return '%s-%s-%s-%s' % (limpio[:4], limpio[4:10], limpio[10:13], limpio[13:])
    if limpio.isdigit() and len(limpio) == 9:
        return '%s-%s' % (limpio[:8], limpio[8:])
    return (documento or '').strip()


class ReporteRetencion(BaseReport):
    """Reporte de retención: compras del período con IVA retenido (impuesto del grupo 'retencion'),
    una por fila con su comprobante de retención, monto sujeto y monto retenido. Formato del
    'REPORTE DE RETENCION' del sistema anterior. Resolución y serie salen de la compra (N° Resolución /
    Serie Fiscal) o, si no los tiene, de su tipo de documento. Se imprime en PDF con la plantilla
    sv_reportes_pandas.reporte_retencion_template o se descarga en Excel con el mismo formato."""

    report_name = 'reporte_retencion'
    report_title = 'Reporte de Retención'

    @property
    def parameters(self):
        return {
            'date_from': {'type': 'date', 'string': 'Desde', 'required': True},
            'date_to': {'type': 'date', 'string': 'Hasta', 'required': True},
            'company_ids': {
                'type': 'many2many', 'string': 'Compañías', 'required': False,
                'relation': 'res.company', 'domain': [],
            },
        }

    def _tz(self):
        return self.env.user.tz or 'America/El_Salvador'

    def _companias(self, params):
        """Una o varias compañías; sin ninguna, la compañía activa. Solo las que el usuario tiene
        permitidas (la consulta es SQL y no pasa por las reglas de registro)."""
        companias = params.get('company_ids') or []
        if isinstance(companias, int):
            companias = [companias]
        elif hasattr(companias, 'ids'):
            companias = companias.ids
        permitidas = self.env.user.company_ids.ids
        return [c for c in companias if c in permitidas] or [self.env.company.id]

    def execute_query(self, params):
        if not params.get('date_from') or not params.get('date_to'):
            raise UserError("Indique las fechas Desde y Hasta.")
        if params['date_from'] > params['date_to']:
            raise UserError("La fecha Desde no puede ser posterior a la fecha Hasta.")
        params['company_ids'] = self._companias(params)
        # En producción solo cuentan los comprobantes de retención (DTE 07) procesados por Hacienda;
        # en ambiente de pruebas entran todos (misma regla que los demás reportes).
        params['filtrar_dte'] = any(dte_filtro_activo(self.env, c) for c in params['company_ids'])
        self.env.flush_all()  # la consulta es SQL: que vea los cambios aún no escritos
        return super().execute_query(params)

    def get_query(self, params):
        return """
            WITH retenciones AS (
                -- IVA retenido: líneas de impuesto de retención del asiento
                SELECT aml.move_id, ABS(SUM(aml.balance)) AS retenido
                FROM account_move_line aml
                JOIN account_tax t ON t.id = aml.tax_line_id
                JOIN account_tax_group g ON g.id = t.tax_group_id
                WHERE g.code = 'retencion'
                GROUP BY aml.move_id
            ), sujetos AS (
                -- Monto sujeto: valor sin IVA de las líneas que llevan el impuesto de retención
                SELECT aml.move_id, SUM(aml.price_subtotal) AS sujeto
                FROM account_move_line aml
                WHERE aml.display_type = 'product'
                  AND EXISTS (
                      SELECT 1
                      FROM account_move_line_account_tax_rel rel
                      JOIN account_tax t ON t.id = rel.account_tax_id
                      JOIN account_tax_group g ON g.id = t.tax_group_id
                      WHERE rel.account_move_line_id = aml.id AND g.code = 'retencion')
                GROUP BY aml.move_id
            )
            SELECT
                am.id,
                COALESCE(NULLIF(prov.nit, ''), prov.dui, '') AS nit,
                -- Fecha de emisión del comprobante de retención (DTE 07): la que se transmitió a Hacienda
                -- (fecEmi = date_confirm en hora de El Salvador, igual que sv_fe); sin transmitir, la de la compra
                COALESCE((am.date_confirm - INTERVAL '6 hours')::date, am.invoice_date) AS fecha,
                COALESCE(td.contribuyente, FALSE) AS contribuyente,
                COALESCE(NULLIF(am.resolucion_fiscal, ''), td.resolucion_fiscal, '') AS resolucion,
                COALESCE(NULLIF(am.serie_fiscal, ''), td.serie_fiscal, '') AS serie,
                COALESCE(am.control, '') AS numero_control,
                COALESCE(s.sujeto, 0) - COALESCE(am.extra_discount, 0) AS monto_sujeto,
                r.retenido AS monto_retencion
            FROM account_move am
            JOIN retenciones r ON r.move_id = am.id
            LEFT JOIN sujetos s ON s.move_id = am.id
            LEFT JOIN res_partner prov ON prov.id = am.partner_id
            LEFT JOIN odoosv_fiscal_document td ON td.id = am.tipo_documento_id
            WHERE am.company_id = ANY(%(company_ids)s)
              AND am.move_type = 'in_invoice'
              AND am.state = 'posted'
              AND am.invoice_date BETWEEN %(date_from)s AND %(date_to)s
              AND (NOT %(filtrar_dte)s OR COALESCE(am.fe_codigo, '') != '07'
                   OR am.dte_estado = 'PROCESADO')
            ORDER BY am.control NULLS LAST, am.invoice_date, am.id
        """

    def _filas(self, datos):
        """Filas numeradas con el formato del reporte (las usan el PDF y el Excel)."""
        filas = []
        for numero, fila in enumerate(datos, start=1):
            control = fila['numero_control'] or ''
            correlativo = _CORRELATIVO.match(control)
            filas.append({
                'numero': numero,
                'nit': _documento_con_guiones(fila['nit']),
                'fecha_date': fila['fecha'],
                'fecha': '%d-%d-%d' % (fila['fecha'].day, fila['fecha'].month, fila['fecha'].year)
                         if fila['fecha'] else '',
                'tipo': 'CCF Compra' if fila['contribuyente'] else 'Factura Compra',
                'resolucion': fila['resolucion'] or '',
                'serie': fila['serie'] or '',
                'correlativo': ('%06d' % int(correlativo.group(1))) if correlativo else '',
                'monto_sujeto': float(fila['monto_sujeto'] or 0.0),
                'monto_retencion': float(fila['monto_retencion'] or 0.0),
            })
        return filas

    def _encabezado(self, params):
        """Compañía, dirección, período y hora de impresión (params ya pasó por execute_query)."""
        companias = self.env['res.company'].browse(params['company_ids'])
        direccion = companias[:1].partner_id
        ahora = datetime.now(pytz.timezone(self._tz()))
        return {
            'compania': ' / '.join(companias.mapped('name')).upper(),
            'direccion': ' '.join(p for p in (direccion.street, direccion.street2, direccion.city,
                                              direccion.state_id.name) if p).upper(),
            'desde': params['date_from'].strftime('%d/%m/%Y'),
            'hasta': params['date_to'].strftime('%d/%m/%Y'),
            'impreso': '%s %s' % (ahora.strftime('%I:%M %p'), _fecha_corta(ahora)),
        }

    def get_pdf_values(self, params):
        """Valores para la plantilla PDF: filas numeradas, total retenido y encabezado."""
        filas = self._filas(self.execute_query(params))
        valores = self._encabezado(params)
        valores.update({
            'filas': filas,
            'total_retencion': sum(f['monto_retencion'] for f in filas),
        })
        return valores

    def generate_excel(self, data, params=None):
        """Excel con el mismo formato del PDF. `data` es el resultado de execute_query(params)
        (el asistente lo llama así), por eso params ya trae company_ids normalizado."""
        params = params or {}
        if not params.get('company_ids'):
            params['company_ids'] = self._companias(params)
        filas = self._filas(data or [])
        enc = self._encabezado(params)

        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Reporte de Retencion'
        delgado = Side(style='thin')
        grueso = Side(style='medium')
        borde = Border(left=delgado, right=delgado, top=delgado, bottom=delgado)
        borde_titulo = Border(left=grueso, right=grueso, top=grueso, bottom=grueso)
        centro = Alignment(horizontal='center', vertical='center', wrap_text=True)
        moneda = '"$"#,##0.00'

        for columna, ancho in zip('ABCDEFGHI', (6, 20, 13, 16, 28, 14, 16, 15, 15)):
            hoja.column_dimensions[columna].width = ancho

        hoja.merge_cells('A1:I1')
        hoja['A1'] = enc['compania']
        hoja['A1'].font = Font(size=14)
        hoja.merge_cells('A2:I2')
        hoja['A2'] = enc['direccion']
        hoja['A2'].font = Font(size=11)
        hoja.merge_cells('A3:I3')
        hoja['A3'] = 'Periodo: %s al %s' % (enc['desde'], enc['hasta'])
        hoja['A3'].alignment = Alignment(horizontal='center')
        hoja.merge_cells('A4:I4')
        hoja['A4'] = 'Impreso : %s' % enc['impreso']
        hoja['A4'].alignment = Alignment(horizontal='right')
        hoja.merge_cells('A5:I5')
        hoja['A5'] = 'REPORTE DE RETENCION'
        hoja['A5'].font = Font(size=13, bold=True)

        titulos = ('Nº', 'NIT DEL SUJETO', 'FECHA EMISION', 'TIPO DOCUMENTO', 'NUMERO DE RESOLUCION',
                   'SERIE DE DOCUMENTO', 'NUMERO DE DOCUMENTO RETENCION', 'MONTO SUJETO',
                   'MONTO DE LA RETENCION')
        fila_titulos = 7
        for columna, titulo in enumerate(titulos, start=1):
            celda = hoja.cell(fila_titulos, columna, titulo)
            celda.font = Font(bold=True, size=9)
            celda.alignment = centro
            celda.border = borde_titulo
        hoja.row_dimensions[fila_titulos].height = 30
        hoja.freeze_panes = 'A%d' % (fila_titulos + 1)

        numero_fila = fila_titulos
        for fila in filas:
            numero_fila += 1
            valores = (fila['numero'], fila['nit'], fila['fecha_date'], fila['tipo'],
                       fila['resolucion'], fila['serie'], fila['correlativo'],
                       fila['monto_sujeto'], fila['monto_retencion'])
            for columna, valor in enumerate(valores, start=1):
                celda = hoja.cell(numero_fila, columna, valor)
                celda.alignment = centro
                celda.border = borde
                celda.font = Font(size=9)
            hoja.cell(numero_fila, 3).number_format = 'd-m-yyyy'
            hoja.cell(numero_fila, 8).number_format = moneda
            hoja.cell(numero_fila, 9).number_format = moneda

        numero_fila += 1
        if filas:
            hoja.merge_cells(start_row=numero_fila, start_column=1, end_row=numero_fila, end_column=7)
            celda = hoja.cell(numero_fila, 1, 'Total Retencion')
            celda.alignment = Alignment(horizontal='right')
            celda.font = Font(bold=True)
            total = hoja.cell(numero_fila, 9, '=SUM(I%d:I%d)' % (fila_titulos + 1, numero_fila - 1))
            total.number_format = moneda
            total.font = Font(bold=True)
            total.alignment = centro
        else:
            hoja.merge_cells(start_row=numero_fila, start_column=1, end_row=numero_fila, end_column=9)
            hoja.cell(numero_fila, 1, 'No hay retenciones en este período.').alignment = centro

        salida = BytesIO()
        libro.save(salida)
        return salida.getvalue()
