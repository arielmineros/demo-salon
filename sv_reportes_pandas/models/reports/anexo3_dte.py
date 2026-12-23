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

class Anexo3DTE(BaseReport):
    report_name = 'anexo3_dte'
    report_title = 'Anexo 3 DTE'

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
        """Genera un archivo Excel con los datos y formato personalizado"""
        if not data:
            raise UserError("No hay parámetros para generar el Excel")
        
        # 🔹 Ejecutar la consulta SQL
        results = self.execute_query(data)
        
        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")
        
        # 🔹 Asegurar que los resultados sean lista de diccionarios
        if isinstance(results, dict):
            results = [results]
        
        # 🔹 Crear DataFrame
        df = pd.DataFrame(results)

        # --- Crear libro y hoja ---
        wb = Workbook()
        ws = wb.active
        ws.title = "Anexo 3 DTE"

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
                # Formato numérico si aplica
                if isinstance(value, (int, float)):
                    cell.number_format = "#,##0.00"
        
        # --- ANCHOS DE COLUMNA ---
        for col_num in range(1, len(headers) + 1):
            col_letter = get_column_letter(col_num)
            ws.column_dimensions[col_letter].width = 15

        # --- CONGELAR FILA DE ENCABEZADOS Y AGREGAR FILTRO ---
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"

        # --- GUARDAR Y RETORNAR ---
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        return output.getvalue()

    
    def get_query(self, params):
        query = """
select
    to_char(fecha, 'DD/MM/YYYY') as  fecha,
    case when Importacion = True then '3' else '4' end as ClaseDocumento,
    case when move_type = 'in_refund' then '05' when Importacion = True then '12' else '03' end as tipodocumento,
    replace(coalesce(factura, ''), '-', '') as factura,
    replace(NRC, '-', '') as nit,
    proveedor,
    case when Importacion = False then exento else 0.00 end as exento,
    0.00 as exentoInternacion,
    case when Importacion = True then exento else 0.00 end as exentoImportacion,
    case when Importacion = False then Gravado else 0.00 end as Gravado,
    0.00 as GravadoInternacion,
    case when Importacion = True then Gravado else 0.00 end as gravadoImportacion,
    0.00 as gravadoImportacionServicios,
    iva,
    exento + Gravado + iva as total,
    case when dui is not null then dui else '' end as dui,

    coalesce(split_part(tipo_operacion, ' ', 1),'') as tipo_operacion,
    coalesce(split_part(clasificacion, ' ', 1),'') as clasificacion,
    coalesce(split_part(sector, ' ', 1),'') as sector,
    coalesce(split_part(tipo_costo_gasto, ' ', 1),'') as tipo_costo_gasto,
    '3' as Anexo
from (
    select ai.id as id,
           ai.invoice_date as fecha,
           --ai."uuid" as factura,
            --ai.name as factura,
           ai."codigoGen" as factura,
           ai.tipo_operaciondte_compras as tipo_operacion,
           ai.clasificacion as clasificacion,
           ai.sector as sector,
           ai.tipo_costo_gasto as tipo_costo_gasto,
           replace (rp.name,'"','') as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
REPLACE(REPLACE(TRIM(rp.dui), ' ', ''), '-', '') AS dui,
           False as Importacion,
           /* Calculando el gravado (todo lo que tiene un impuesto aplicado de IVA) */
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.code) = 'iva')
           ) as Gravado,
           /* Calculando el exento que no tiene IVA */
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.code) = 'exento')
           ) as exento,
           /* Calculando el IVA */
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and lower(atg.code) = 'iva'
           ) as iva,
           /* Otros cálculos aquí */
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    where ai.company_id IN %(company_id)s
      and date_part('year', ai.date) = %(year)s
      and date_part('month', ai.date) = %(month)s
      and ai.move_type = 'in_invoice' 
      and ai.state in ('posted')  
      and doc.contribuyente = true
      and ((doc.requiere_poliza is null) or (doc.requiere_poliza = false))
      and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
    
    union all
    
    select ai.id as id,
           ai.invoice_date as fecha,
           --ai."uuid" as factura,
           --ai.name as factura,
           ai."codigoGen" as factura,
           ai.tipo_operaciondte_compras,
           ai.clasificacion,
           ai.sector,
           ai.tipo_costo_gasto,
           rp.name as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
           rp.dui,
           False as Importacion,
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.name::text) like 'iva%%')
           ) as Gravado,
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
              and exists(select ailt.account_tax_id 
                         from account_move_line_account_tax_rel ailt
                         inner join account_tax atx on ailt.account_tax_id = atx.id
                         inner join account_tax_group atg on atx.tax_group_id = atg.id
                         where ailt.account_move_line_id = ail.id and lower(atg.name::text) like 'exento%%')
           ) as exento,
           (select coalesce(sum(ait.debit - ait.credit), 0.00)
            from account_move_line ait 
            inner join account_tax atx on ait.tax_line_id = atx.id
            inner join account_tax_group atg on atx.tax_group_id = atg.id
            where ait.move_id = ai.id
              and lower(atg.name::text) like 'iva%%'
           ) as iva,
           /* Otros cálculos aquí */
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    where ai.company_id IN %(company_id)s
      and date_part('year', ai.date) = %(year)s 
      and date_part('month', ai.date) = %(month)s
      and ai.move_type = 'in_refund' 
      and doc.contribuyente = true 
      and ((doc.requiere_poliza is null) or (doc.requiere_poliza = false))
      and ai.state in ('posted') 
      and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
    
    union all

    select ai.id as id,
           ai.invoice_date as fecha,
           --ai."uuid" as factura,
           --ai.name as factura,
           ai."codigoGen" as factura,
           ai.tipo_operaciondte_compras,
           ai.clasificacion,
           ai.sector,
           ai.tipo_costo_gasto,
           rp.name as proveedor,
           rp.nrc as NRC,
           rp.nit as NIT,
           rp.dui,
           True as Importacion,
            round((select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
            and exists(select 1
                        from account_move_line_account_tax_rel ailt
                        inner join account_tax atx on ailt.account_tax_id = atx.id
                        inner join account_tax_group atg on atx.tax_group_id = atg.id
                        where ailt.account_move_line_id = ail.id
                            and lower(atg.code) = 'ivai')
            ) / 0.13, 2) as Gravado,
           (select coalesce(sum(ail.price_subtotal), 0.00)
            from account_move_line ail
            where ail.move_id = ai.id
            and exists(select 1
                        from account_move_line_account_tax_rel ailt
                        inner join account_tax atx on ailt.account_tax_id = atx.id
                        inner join account_tax_group atg on atx.tax_group_id = atg.id
                        where ailt.account_move_line_id = ail.id
                            and lower(atg.code) = 'exento')
           ) as Exento,
           round(
                (select coalesce(sum(ail.price_total), 0.00)
                from account_move_line ail
                where ail.move_id = ai.id
                and exists(select 1
                            from account_move_line_account_tax_rel ailt
                            inner join account_tax atx on ailt.account_tax_id = atx.id
                            inner join account_tax_group atg on atx.tax_group_id = atg.id
                            where ailt.account_move_line_id = ail.id
                                and lower(atg.code) = 'ivai')
                ), 2) as Iva,
           /* Otros cálculos aquí */
           ai.move_type 
    from account_move ai
    inner join res_partner rp on ai.partner_id = rp.id
    inner join odoosv_fiscal_document doc on ai.tipo_documento_id = doc.id
    where ai.company_id IN %(company_id)s
      and date_part('year', ai.date) = %(year)s 
      and date_part('month', ai.date) = %(month)s
      and ai.move_type = 'in_invoice' 
      and doc.contribuyente = true 
      and doc.requiere_poliza = true
      and ai.state in ('posted') 
      and ((ai.nofiscal is not null and ai.nofiscal = False) or (ai.nofiscal is null))
) S
order by s.fecha, s.factura, s.nrc, s.nit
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