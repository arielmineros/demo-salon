# models/reports/anexo1_report.py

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

class Anexo8DTE(BaseReport):
    report_name = 'anexo8_dte'
    report_title = 'Anexo 8 DTE'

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
                    ('4', 'Abril'), ('5', 'Mayo'), ('6', 'Junio'),
                    ('7', 'Julio'), ('8', 'Agosto'), ('9', 'Septiembre'),
                    ('10', 'Octubre'), ('11', 'Noviembre'), ('12', 'Diciembre')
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
        """Genera un archivo Excel con los datos del Anexo 8 DTE y formato personalizado"""
        if not data:
            raise UserError("No hay parámetros para generar el Excel")

        # 🔹 Ejecutar la consulta SQL
        results = self.execute_query(data)

        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")

        # 🔹 Asegurar que los resultados sean lista de diccionarios
        if isinstance(results, dict):
            results = [results]

        # 🔹 Crear DataFrame con los resultados
        df = pd.DataFrame(results)

        # --- Crear libro y hoja ---
        wb = Workbook()
        ws = wb.active
        ws.title = "Anexo 8 DTE"

        # --- ENCABEZADOS ---
        headers = list(df.columns)
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_num, value=header)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
            cell.alignment = Alignment(horizontal="center", vertical="center")

        # --- DATOS ---
        for row_num, row_data in enumerate(df.values, 2):
            for col_num, value in enumerate(row_data, 1):
                cell = ws.cell(row=row_num, column=col_num, value=value)
                if isinstance(value, (int, float)):
                    cell.number_format = "#,##0.00"

        # --- ANCHOS DE COLUMNA ---
        for col_num in range(1, len(headers) + 1):
            col_letter = get_column_letter(col_num)
            ws.column_dimensions[col_letter].width = 15

        # --- CONGELAR FILA DE ENCABEZADOS Y AGREGAR FILTROS ---
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"

        # --- GUARDAR Y RETORNAR ---
        output = BytesIO()
        wb.save(output)
        output.seek(0)

        return output.getvalue()

    def get_query(self, params):
        query = """
	

SELECT 
   CASE 
    WHEN rp.dui IS NOT NULL AND rp.dui <> '' THEN ''  
    ELSE COALESCE(REPLACE(rp.nit, '-', ''), '')
END AS nit,
  -- Quita guiones y evita NULL
    TO_CHAR(am3."date", 'DD/MM/YYYY') AS fecha,
	CASE 
	    WHEN ofd.codigo = 'ccf' THEN '03'
	    WHEN ofd.codigo = 'nota_dd' THEN '06'
	    ELSE ofd.codigo
	END AS tipo_documento,
    am."selloRecep" AS sello,
    REPLACE(am."codigoGen" , '-', '') AS cod_generacion,
    MAX(am.amount_untaxed) AS gravadas,  -- Evita duplicación tomando el máximo
    MAX(aml2.amount_currency) AS retencion,  -- Evita duplicación tomando el máximo
    COALESCE(REPLACE(rp.dui, '-', ''), '') AS dui,  -- Quita guiones y evita NULL
    8 AS anexo  FROM account_move am
INNER JOIN res_partner rp ON am.partner_id = rp.id 
INNER JOIN account_move am3 ON am.id = am3.id  
INNER JOIN account_move am4 ON am.id = am4.id 
INNER JOIN account_move_line aml ON am4.id = aml.move_id 
INNER JOIN account_move am5 ON aml.move_id = am5.id 
INNER JOIN account_move_line aml2 ON am5.id = aml2.move_id 
INNER JOIN account_tax at2 ON aml2.tax_line_id = at2.id 
INNER JOIN account_tax_group atg ON at2.tax_group_id = atg.id        
inner join odoosv_fiscal_document ofd   on am.tipo_documento_id  = ofd.id
WHERE am.company_id IN %(company_id)s
    AND DATE_PART('year', COALESCE(am.date, am.invoice_date)) = %(year)s 
    AND DATE_PART('month', COALESCE(am.date, am.invoice_date)) = %(month)s
    AND atg.code = 'Percepcion'
    AND am.move_type = 'in_invoice'
    AND am.state IN ('posted')
  -- AND am4."selloRecep"  IS NOT NULL 
GROUP BY rp.nit, am3."date", am."selloRecep", am."codigoGen", rp.dui, ofd.codigo		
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
