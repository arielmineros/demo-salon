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

class Anexo5DTE(BaseReport):
    report_name = 'anexo5_dte'
    report_title = 'Anexo 5 DTE'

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
        """Genera un archivo Excel con los datos del Anexo 5 DTE y formato personalizado"""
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
        ws.title = "Anexo 5 DTE"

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
                
                # Formato numérico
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
    '2'AS tipo_documento,
    CASE 
            WHEN sfd.codigo= '2' then   replace(rp.pasaporte, '-', '')
            ELSE replace(rp.dui, '-', '')
        end AS numerodoc,
    rp.name as name,
    to_char(am.invoice_date, 'DD/MM/YYYY') as fecha,
    coalesce(am.sello, '') as SELLO,
    coalesce(am.uuid,'0') as numdoc,
    am.amount_untaxed as monto,
    0.00 as descuento,
    coalesce(split_part(am.tipo_operaciondte_compras, ' ', 1), '1') AS tipo_operacion,
    coalesce(split_part(am.clasificacion, ' ', 1), '2') AS clasificacion,
    coalesce(split_part(am.sector, ' ', 1), '2') AS sector,
    coalesce(split_part(am.tipo_costo_gasto, ' ', 1), '1') AS tipo_costo_gasto,
    5 as anexo
FROM 
    account_move am
INNER JOIN 
    res_partner rp ON am.partner_id = rp.id 
left join sv_fe_domicilio sfd on rp.fe_domicilio_id = sfd.id
INNER JOIN 
    account_move_line aml ON aml.move_id = am.id 
INNER JOIN 
    odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id 
WHERE 
    am.company_id IN %(company_id)s
    AND date_part('year', COALESCE(am.invoice_date)) = %(year)s  
    AND date_part('month', COALESCE(am.invoice_date)) = %(month)s
    AND am.move_type = 'in_invoice'
    and ofd.codigo like 'excluido'
    AND am.state IN ('posted')
GROUP BY 
    ofd.name,
    rp.nit,
    sfd.codigo,
    rp.pasaporte,
    rp.name,
    am.invoice_date,
    rp.dui,
    am.uuid,
    am.sello,
    am.amount_untaxed,
    split_part(am.tipo_operaciondte_compras, ' ', 1),
    split_part(am.clasificacion, ' ', 1),
    split_part(am.sector, ' ', 1),
    split_part(am.tipo_costo_gasto, ' ', 1)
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