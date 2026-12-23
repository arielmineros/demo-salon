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

class Anexo1DTE(BaseReport):
    report_name = 'anexo1_dte'
    report_title = 'Anexo 1 DTE'
    
    @property
    def parameters(self):
        return {
            'year': {
                'type': 'integer',
                'string': 'Año',
                'required': True,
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
            },
            'caja':{
                'type': 'integer',
                'string': 'Caja',
                'required': True
            }
        }
        
    def get_column_headers(self):
        """Define los encabezados personalizados para las columnas"""
        return {
            'fecha': 'Fecha',
            'clasedocumento': 'Clase',
            'tipodocumento': 'Tipo',
            'controld': 'N. Control',
            'cod_generacion': 'Sello',
            'controlinterno': 'Control interno',
            'dui':'nrc',
            'nombre': 'Nombre',
            'ventaexenta': 'Exento',
            'ventanosujeta': 'No sujeto',
            'ventagravada': 'Gravado',
            'debitofiscal': 'Debito fiscal',
            'ventaterceros': 'Venta a terceros',
            'debitoterceros':'Debito terceros',
            'total': 'Total',
            'anexo': 'Anexo',
            'tipo_operaciondte': 'Tipo operacion',
            'tipo_ingresodte': 'Tipo ingreso'
        }

    def get_column_widths(self):
        """Define los anchos específicos para cada columna"""
        return {
            'Fecha': 10,
            'Clase': 10,
            'Tipo': 10,
            'N. Control': 10,
            'Sello': 10,
            'Control interno': 10,
            'NRC': 10,
            'Nombre': 10,
            'Exento': 10,
            'No sujeto': 10,
            'Gravado': 10,
            'Debito fiscal': 10,
            'Venta a terceros': 10,
            'Debito terceros': 10,
            'Total': 10,
            'Anexo': 10,
            'Tipo operacion': 10,
            'Tipo ingreso': 10
        }

    def get_numeric_columns(self):
        """Define qué columnas deben tener formato numérico"""
        return {
            'Exento', 'Exento no proporcional', 'No sujeto', 'Gravado local',
            'Gravado exportacion', 'Exportacion fuera C.A.', 'Exportacion servicios',
            'Zona franca', 'Venta a terceros', 'Total'
        }
    def get_types_columns(self):
        """Define qué columnas se deben agregar un 0 para que tengan dos dígitos"""
        return {
            'Clase','Tipo','Anexo','Tipo operacion','Tipo ingreso'
        }

    def generate_excel(self, records=None, data=None):
        """Genera un archivo Excel con los datos y formato personalizado"""
        if not data:
            raise UserError("No hay parámetros para generar el Excel")
        
        # Ejecutar la consulta SQL con los parámetros
        results = self.execute_query(data)
        
        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")
        
        # Crear DataFrame directamente con los resultados SQL
        df = pd.DataFrame(results)
        
        # Crear workbook y worksheet
        wb = Workbook()
        ws = wb.active
        ws.title = "Anexo 1 DTE"
        
        # Agregar encabezados
        headers = list(df.columns)
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_num, value=header)
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Agregar datos
        for row_num, row_data in enumerate(df.values, 2):
            for col_num, value in enumerate(row_data, 1):
                cell = ws.cell(row=row_num, column=col_num, value=value)
                if isinstance(value, (int, float)):
                    cell.number_format = '#,##0.00'
        
        # Ajustar anchos
        for col_num in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(col_num)].width = 15
        
        output = BytesIO()
        wb.save(output)
        output.seek(0)
    
        return output.getvalue()

    def generate_csv(self, data):
        """Genera un archivo CSV sin encabezado y con ';' como separador"""
        if not data:
            raise UserError("No hay datos para generar el CSV")
        df = pd.DataFrame(data)
        output = BytesIO()
        df.to_csv(output, sep=';', index=False, header=False)
        output.seek(0)
        return output.getvalue()

    def get_query(self, params):
        # Consulta con orden numérico extraído en la subconsulta
        query = """
SELECT 
    TO_CHAR(fecha, 'DD/MM/YYYY') AS fecha,
    '4' AS ClaseDocumento,
    CASE 
        WHEN s.move_type='out_refund' THEN '05' 
        ELSE '03' 
    END AS TipoDocumento,
    controld,
    sello,
    Cod_generacion,
    'NA' AS controlinterno,

    -- NIT
    CASE 
        WHEN NRC IS NOT NULL THEN REPLACE(NRC, '-', '')
        WHEN NIT IS NOT NULL THEN REPLACE(NIT, '-', '')
        ELSE REPLACE(NRC, '-', '')
    END AS nit,

    cliente,
    exento AS ventaexenta,
    NoSujeto AS ventanosujeta,
    Gravado AS ventagravada,
    iva AS debitofiscal,
    0 AS ventaterceros,  
    0 AS debitoterceros,
    exento+NoSujeto+Gravado+Iva-Retenido AS total,

    dui,
    tipo_operaciondte,
    tipo_ingresodte,
   --'13' as tipo_operaciondte,
  --  '13' AS tipo_ingresodte,
    '1' AS anexo

FROM (
    SELECT 
        COALESCE(ai.date, ai.invoice_date) AS fecha,
        COALESCE(ai.doc_numero, CAST(ai.id AS varchar)) AS factura,
        
        -- Cliente segun facturar_empresa
        CASE 
            WHEN ai.facturar_empresa = TRUE THEN rc.name 
            ELSE rp.name 
        END AS cliente,

        -- DUI con logica facturar_empresa
        CASE 
            WHEN ai.facturar_empresa = TRUE THEN 
                CASE 
                    WHEN rc.nit IS NOT NULL AND rc.nit <> '' THEN '' 
                    WHEN rc.nrc IS NULL OR rc.nrc = '' THEN '4' 
                    ELSE COALESCE(REPLACE(rc.dui, '-', ''), '') 
                END
            ELSE 
                CASE 
                    WHEN rp.nit IS NOT NULL AND rp.nit <> '' THEN '' 
                    WHEN rp.nrc IS NULL OR rp.nrc = '' THEN '4' 
                    ELSE COALESCE(REPLACE(rp.dui, '-', ''), '') 
                END
        END AS dui,

        -- NIT con logica facturar_empresa
        CASE 
            WHEN ai.facturar_empresa = TRUE THEN REPLACE(rc.nit, '-', '')
            ELSE REPLACE(rp.nit, '-', '')
        END AS NIT,

        -- NRC con logica facturar_empresa
        CASE 
            WHEN ai.facturar_empresa = TRUE THEN REPLACE(rc.nrc, '-', '')
            ELSE REPLACE(rp.nrc, '-', '')
        END AS NRC,

        ai."uuid" AS Cod_generacion,
        ai.sello AS sello,
        ai.control AS controld,
        COALESCE(REPLACE(ai.control,'DTE-03-S001P002-',''),'') AS controldorder,
        COALESCE(ai.tipo_operaciondte,'') AS tipo_operaciondte,
        COALESCE(ai.tipo_ingresodte,'') AS tipo_ingresodte,
        ai.state AS estado,

        /* Calculando el gravado */
        (SELECT COALESCE(SUM(ail.price_subtotal),0.00) 
         FROM account_move_line ail
         WHERE ail.move_id = ai.id
           AND EXISTS (
               SELECT ailt.account_tax_id 
               FROM account_move_line_account_tax_rel ailt
               INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
               INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
               WHERE ailt.account_move_line_id = ail.id 
                 AND LOWER(atg.code) = 'iva'
           )
        ) * (CASE WHEN ai.move_type = 'out_refund' THEN 1 ELSE 1 END) * 1 AS Gravado,

        /* Calculando el exento */
        (SELECT COALESCE(SUM(ail.price_subtotal),0.00)
         FROM account_move_line ail
         WHERE ail.move_id = ai.id
           AND EXISTS (
               SELECT ailt.account_tax_id 
               FROM account_move_line_account_tax_rel ailt
               INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
               INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
               WHERE ailt.account_move_line_id = ail.id 
                 --AND LOWER(atg.code) IN ('iva','nosujeto')
                 and lower(atg.code) = 'exento'
           )
        ) * (CASE WHEN ai.move_type = 'out_refund' THEN 1 ELSE 1 END) * 1 AS Exento,

        /* Calculando el No Sujeto */
        (SELECT COALESCE(SUM(ail.price_subtotal),0.00) 
         FROM account_move_line ail
         WHERE ail.move_id = ai.id
           AND ail.display_type IS NULL    
           AND EXISTS (
               SELECT ailt.account_tax_id 
               FROM account_move_line_account_tax_rel ailt
               INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
               INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
               WHERE ailt.account_move_line_id = ail.id 
                 AND LOWER(atg.code) = 'nosujeto'
           )
        ) * (CASE WHEN ai.move_type = 'out_refund' THEN 1 ELSE 1 END) * 1 AS NoSujeto,

        /* Calculando el IVA */
        (SELECT COALESCE(SUM(ABS(ait.credit - ait.debit)),0.00)
        --(Select coalesce(sum(CASE WHEN ait.credit-ait.debit < 0 THEN -(ait.credit-ait.debit) * -1 ELSE ait.credit-ait.debit END),0.00)
         FROM account_move_line ait 
         INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
         INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
         WHERE ait.move_id = ai.id
           AND LOWER(atg.code) = 'iva'
        ) AS Iva,

        /* Retenido */
        (SELECT COALESCE(SUM(ait.debit - ait.credit),0.00)
         FROM account_move_line ait 
         INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
         INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
         WHERE ait.move_id = ai.id
           AND LOWER(atg.code) = 'retencion'
        ) AS Retenido,

        /* Percibido */
        (SELECT COALESCE(SUM(ait.credit - ait.debit),0.00)
         FROM account_move_line ait 
         INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
         INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
         WHERE ait.move_id = ai.id
           AND LOWER(atg.code) = 'percepcion'
        ) AS Percibido,

        ai.move_type

   FROM account_move ai
    INNER JOIN res_partner rp ON ai.partner_id = rp.id
    LEFT JOIN res_partner rc ON rp.parent_id = rc.id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
     where ai.company_id IN %(company_id)s 
        and date_part('year',COALESCE(ai.date,ai.invoice_date))= %(year)s 
        and date_part('month',COALESCE(ai.date,ai.invoice_date))= %(month)s 
      AND ((ai.move_type='out_invoice') OR (ai.move_type='out_refund'))
      AND (LOWER(doc.codigo) = 'ccf' OR (ai.move_type = 'out_refund' AND ai.fe_codigo = '05'))
      AND ai.state IN ('posted')
      AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
      AND ai.sello IS NOT NULL 
      AND ai.sello <> ''
) S
WHERE controldorder ~ '([0-9]+)$'
ORDER BY 
    CASE 
        WHEN controldorder ~ '[0-9]+$' THEN CAST(SUBSTRING(controldorder FROM '[0-9]+$') AS BIGINT)
        ELSE 0
    END,
    s.fecha,
    s.factura
        """

        return query

    def execute_query(self, params):
        """Ejecuta la consulta SQL con mejor manejo de errores"""
        self.validate_parameters(params)
        self._set_filtro_dte(params)
        
        try:
            # Verificar que los parámetros sean del tipo correcto
            _logger.info("Executing query with params: %s", params)
            
            # Convertir parámetros a tipos adecuados si es necesario
            if isinstance(params.get('year'), str) and params.get('year').isdigit():
                params['year'] = int(params.get('year'))
            elif not isinstance(params.get('year'), int):
                raise UserError(f"El año debe ser un número entero, se recibió: {params.get('year')} ({type(params.get('year'))})")
            
            if isinstance(params.get('month'), str) and params.get('month').isdigit():
                params['month'] = int(params.get('month'))
            elif not isinstance(params.get('month'), int):
                raise UserError(f"El mes debe ser un número entero, se recibió: {params.get('month')} ({type(params.get('month'))})")
            
            params['company_id'] = ids_companias(params.get('company_id'))
                
            if isinstance(params.get('caja'), str) and params.get('caja').isdigit():
                params['caja'] = int(params.get('caja'))
            elif not isinstance(params.get('caja'), int):
                raise UserError(f"caja debe ser un número entero, se recibió: {params.get('caja')} ({type(params.get('caja'))})")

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
                    f"- Compañía: {nombre_companias(self.env, params['company_id'])}\n"
                    f"- Caja: {params['caja']}\n"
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