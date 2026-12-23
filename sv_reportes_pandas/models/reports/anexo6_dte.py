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

class Anexo6DTE(BaseReport):
    report_name = 'anexo6_dte'
    report_title = 'Anexo 6 DTE'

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
        """Genera un archivo Excel con los datos del Anexo 6 DTE y formato personalizado"""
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
        header_fill = PatternFill("solid", fgColor="4F81BD")
        center_alignment = Alignment(horizontal="center", vertical="center")

        # Agregar título principal
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(df.columns))
        ws.cell(row=1, column=1, value=f"REPORTE - {self.report_title}")
        ws["A1"].font = Font(bold=True, size=14)
        ws["A1"].alignment = center_alignment

        # Escribir encabezados
        for col_num, column_title in enumerate(df.columns, 1):
            cell = ws.cell(row=2, column=col_num, value=column_title.upper())
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center_alignment

        # Escribir datos
        for r_idx, row in enumerate(dataframe_to_rows(df, index=False, header=False), 3):
            for c_idx, value in enumerate(row, 1):
                ws.cell(row=r_idx, column=c_idx, value=value)

        # Ajustar el ancho de las columnas automáticamente
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                if cell.value:
                    max_length = max(max_length, len(str(cell.value)))
            adjusted_width = max_length + 3
            ws.column_dimensions[column].width = adjusted_width

        # Guardar en memoria
        output = BytesIO()
        wb.save(output)
        output.seek(0)

        return output.getvalue()

    
    def get_query(self, params):
        query = """
select 
	    COALESCE(REPLACE(rp.nit, '-', ''), '') AS nit,
		coalesce(to_char(am.invoice_date, 'FMMM/FMDD/YY'), '') as fecha,
		coalesce(am.sello, '') as serie,
		coalesce(am.doc_numero, null, '') as numeroDocumento,
		(case
			when aml.debit < 0 then CAST((((aml.debit * -1)*100)/2)as numeric(10,2))
			else CAST((((aml.debit * -1) * 100)/2) as numeric(10,2))
		end
		) as montosujeto,
		(case
			when aml.debit < 0 then CAST((aml.debit * -1) as numeric(10,2))
			else CAST((aml.debit) as numeric(10,2))
		end
		) as retenido,
		coalesce(REPLACE(rp.nit, '-', ''),'') as duiAgente,
		 6 as anexo
	from account_move am 
		inner join res_partner rp on am.partner_id = rp.id
		inner join account_move_line aml on am.id = aml.move_id
WHERE am.company_id IN %(company_id)s 
    AND DATE_PART('year', COALESCE(am.date, am.invoice_date)) = %(year)s 
    AND DATE_PART('month', COALESCE(am.date, am.invoice_date)) = %(month)s
		AND am.move_type = 'entry'
		AND am.state IN ('posted')
		and aml.account_id = 309
		and aml.debit != 0
	order by am.invoice_date
	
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
