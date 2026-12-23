from .base_report import BaseReport, ids_companias, nombre_companias
from datetime import datetime
from odoo.exceptions import UserError
import psycopg2
import logging
import pandas as pd
from io import BytesIO
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter


_logger = logging.getLogger(__name__)

class f960donacion(BaseReport):
    report_name = 'f960_donacion'
    report_title = 'Informe de Donaciones F960'

    @property
    def parameters(self):
        return {
            'year':{
                'type': 'integer',
                'string': 'Año',
                'required': True
            },
            'month': {
                'type': 'integer',
                'string': 'Mes',
                'required': True,
                'selection': [
                    (1, 'Enero'), (2, 'Febrero'), (3, 'Marzo'),
                    (4, 'Abril'), (5, 'Mayo'), (6, 'Junio'),
                    (7, 'Julio'), (8, 'Agosto'), (9, 'Septiembre'),
                    (10, 'Octubre'), (11, 'Noviembre'), (12, 'Diciembre')
                ]
            },
            'company_id': {
                'type': 'many2one',
                'string': 'Compañía',
                'required': True,
                'relation': 'res.company',
                'domain': [],
            }
        }
    def generate_csv(self, data):
        """Genera un archivo CSV sin encabezado y con ';' como separador"""
        if not data:
            raise UserError("No hay datos para generar el CSV")
        df = pd.DataFrame(data)
        output = BytesIO()
        df.to_csv(output, sep=';', index=False, header=False)
        output.seek(0)
        return output.getvalue()
    
    def generate_excel(self, records=None, data=None):
        """Genera un archivo Excel con los datos del Informe de Donaciones F960 y formato personalizado"""
        if not data:
            raise UserError("No hay parámetros para generar el Excel")

        # Ejecutar la consulta SQL con los parámetros
        results = self.execute_query(data)

        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")

        # Convertir resultados a DataFrame
        df = pd.DataFrame(results)

        # Crear libro de Excel
        wb = Workbook()
        ws = wb.active
        ws.title = self.report_title

        # Estilos
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill("solid", fgColor="1F4E78")  # Azul oscuro corporativo
        center_alignment = Alignment(horizontal="center", vertical="center")

        # Título principal (se hace merge)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(df.columns))
        ws.cell(row=1, column=1, value=f"REPORTE - {self.report_title}")
        ws["A1"].font = Font(bold=True, size=14)
        ws["A1"].alignment = center_alignment

        # Encabezados
        for col_num, column_title in enumerate(df.columns, 1):
            cell = ws.cell(row=2, column=col_num, value=column_title.upper())
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center_alignment

        # Escribir datos (a partir de la fila 3)
        for r_idx, row in enumerate(dataframe_to_rows(df, index=False, header=False), 3):
            for c_idx, value in enumerate(row, 1):
                ws.cell(row=r_idx, column=c_idx, value=value)

        # Ajustar ancho de columnas automáticamente (forma robusta que evita MergedCell)
        for col_idx in range(1, ws.max_column + 1):
            col_letter = get_column_letter(col_idx)
            max_length = 0
            for cell in ws[col_letter]:
                if cell.value is not None:
                    # convertir a str y medir longitud
                    length = len(str(cell.value))
                    if length > max_length:
                        max_length = length
            # mínimo ancho razonable
            adjusted_width = max(10, max_length + 3)
            ws.column_dimensions[col_letter].width = adjusted_width

        # Guardar en memoria
        output = BytesIO()
        wb.save(output)
        output.seek(0)

        return output.getvalue()

    
    def get_query(self, params):
        query = """
	
SELECT 
    case when dom.codigo = '1' then '1' else '0' end as Domicilio,
    CASE 
    WHEN rp.dui IS NOT NULL AND rp.dui <> '' THEN ''  
    ELSE COALESCE(REPLACE(rp.nit, '-', ''), '')
END AS nit,  -- Quita guiones y evita NULL
    rp."name",
    '9300' as NACIONALIDAD,
    4 AS clase_documento,
    am.sello AS sello,
    REPLACE(am.uuid, '-', '') AS cod_generacion,
    MAX(aml2.amount_currency) AS monto_total,  -- Evita duplicación tomando el máximo
    COALESCE(REPLACE(rp.dui, '-', ''), '') AS dui,  -- Quita guiones y evita NULL
    TO_CHAR(am3."date", 'MMYYYY') AS fecha
FROM account_move am
INNER JOIN res_partner rp ON am.partner_id = rp.id 
INNER JOIN account_move am3 ON am.id = am3.id  
INNER JOIN account_move am4 ON am.id = am4.id 
INNER JOIN account_move_line aml ON am4.id = aml.move_id 
INNER JOIN account_move am5 ON aml.move_id = am5.id 
INNER JOIN account_move_line aml2 ON am5.id = aml2.move_id 
inner join odoosv_fiscal_document ofd   on am.tipo_documento_id  = ofd.id
inner join sv_fe_domicilio dom on rp.fe_domicilio_id = dom.id
WHERE am.company_id IN %(company_id)s 
    AND DATE_PART('year', COALESCE(am.date, am.invoice_date)) = %(year)s 
    AND DATE_PART('month', COALESCE(am.date, am.invoice_date)) = %(month)s
    AND am.move_type = 'out_invoice'
    AND am.state IN ('posted')
    and ofd."codigo" = 'donacion'
    -- Filtro de sello de Hacienda desactivado (por si se necesita luego)
    -- AND am.sello IS NOT NULL
    -- AND am.sello <> ''
GROUP BY rp.nit, am3."date", am.sello, am.uuid, rp.dui	, dom.codigo, rp."name"
	
"""
        return query
    
    def execute_query(self, params):
        self.validate_parameters(params)

        try:
            _logger.info("Executing query with params: %s", params)
                        # Verificar que los parámetros sean del tipo correcto
            _logger.info("Executing query with params: %s", params)
            
            if not isinstance(params.get('year'), int):
                raise UserError(f"El año debe ser un número entero, se recibió: {params.get('year')} ({type(params.get('year'))})")
            
            if not isinstance(params.get('month'), int):
                raise UserError(f"El mes debe ser un número entero, se recibió: {params.get('month')} ({type(params.get('month'))})")
            
            params['company_id'] = ids_companias(params.get('company_id'))

            # Ejecutar la consulta
            query = self.get_query(params)
            _logger.info("SQL Query: %s", query)
            self.env.cr.execute(query, params)
            results = self.env.cr.dictfetchall()
        
            if not results:
                error_msg = (
                    f"No se encontraron documentos para:\n"
                    f"- Año: {params['year']}\n"
                    f"- Mes: {params['month']}\n"
                    f"- Compañía: {nombre_companias(self.env, params['company_id'])}\n\n"
                    f"Documentos existentes en el sistema:\n"
                )
                self.env['bus.bus']._sendone(
                    self.env.user.partner_id,
                    'simple_notification',
                    {
                        'title':'No data',
                        'message': error_msg,
                        'type':'warning',
                        'sticky':True
                    }
                )
                raise UserError(error_msg)
            return results
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")
