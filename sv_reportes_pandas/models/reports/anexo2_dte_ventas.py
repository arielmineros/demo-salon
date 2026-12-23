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

class VentasConsumidorFinal(BaseReport):
    report_name = 'ventas_consumidor_final'
    report_title = 'Anexo 2 Detallado'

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
    
    def get_column_headers(self):
        """Define los encabezados personalizados para las columnas"""
        return {
            'fecha': 'Fecha',
            'caja_id': 'Id caja',
            'clasedocumento': 'Clase',
            'tipodocumento': 'Tipo',
            'controld': 'N. Control',
            'cod_generacion': 'Sello',
            'controlinternodeldte': 'Control interno del',
            'controlinternoaldte': 'Control interno al',
            'documentodel': 'Documento del',
            'documentoal': 'Documento al',
            'caja': 'Caja',
            'exento': 'Exento',
            'exentonoproporcional': 'Exento no proporcional',
            'nosujeto': 'No sujeto',
            'gravadolocal': 'Gravado local',
            'gravadoexportacion': 'Gravado exportacion',
            'exportacionfueracca': 'Exportacion fuera C.A.',
            'exportacionservicios': 'Exportacion servicios',
            'zonafranca': 'Zona franca',
            'ventaterceros': 'Venta a terceros',
            'total': 'Total',
            'anexo': 'Anexo',
            'tipo_operaciondte': 'Tipo operacion',
            'tipo_ingresodte': 'Tipo ingreso'
        }

    def get_column_widths(self):
        """Define los anchos específicos para cada columna"""
        return {
            'Fecha': 15,
            'Id caja': 10,
            'Clase': 10,
            'Tipo': 15,
            'N. Control': 15,
            'Sello': 40,
            'Control interno del': 20,
            'Control interno al': 20,
            'Documento del': 20,
            'Documento al': 20,
            'Caja': 10,
            'Exento': 15,
            'Exento no proporcional': 20,
            'No sujeto': 15,
            'Gravado local': 15,
            'Gravado exportacion': 18,
            'Exportacion fuera C.A.': 25,
            'Exportacion servicios': 20,
            'Zona franca': 15,
            'Venta a terceros': 15,
            'Total': 15,
            'Anexo': 10,
            'Tipo operacion': 15,
            'Tipo ingreso': 15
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
        
        # Ejecutar la consulta SQL
        results = self.execute_query(data)
        
        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")
        
        # Asegurar que los resultados sean lista de diccionarios
        if isinstance(results, dict):
            results = [results]
        
        # Crear DataFrame
        df = pd.DataFrame(results)
        
        # Excluir la columna 'cajaxd' si existe
        if 'cajaxd' in df.columns:
            df = df.drop(columns=['cajaxd'])
        
        # Aplicar encabezados personalizados (si existen)
        if hasattr(self, "get_column_headers"):
            column_headers = self.get_column_headers()
            if column_headers:
                df = df.rename(columns=column_headers)
        
        # Crear workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Ventas Consumidor Final"
        
        # --- ENCABEZADOS ---
        headers = list(df.columns)
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_num, value=header)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
            cell.alignment = Alignment(horizontal="center", vertical="center")
        
        # --- DATOS ---
        numeric_cols = self.get_numeric_columns() if hasattr(self, "get_numeric_columns") else []
        for row_num, row_data in enumerate(df.values, 2):
            for col_num, value in enumerate(row_data, 1):
                cell = ws.cell(row=row_num, column=col_num, value=value)
                # Si la columna es numérica → aplicar formato
                column_name = headers[col_num - 1]
                if column_name in numeric_cols and isinstance(value, (int, float)):
                    cell.number_format = "#,##0.00"
        
        # --- ANCHOS DE COLUMNA ---
        if hasattr(self, "get_column_widths"):
            column_widths = self.get_column_widths()
            for col_num, header in enumerate(headers, 1):
                col_letter = get_column_letter(col_num)
                ws.column_dimensions[col_letter].width = column_widths.get(header, 15)
        else:
            # Por defecto 15 si no se definen anchos personalizados
            for col_num in range(1, len(headers) + 1):
                ws.column_dimensions[get_column_letter(col_num)].width = 15
        
        # --- CONGELAR FILA DE ENCABEZADOS Y AGREGAR FILTRO ---
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"
        
        # --- GUARDAR Y RETORNAR ---
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        return output.getvalue()

    def generate_csv(self, data):
        """Genera un archivo CSV con encabezado y con ';' como separador"""
        if not data:
            raise UserError("No hay parámetros para generar el CSV")
        
        # Ejecutar la consulta SQL
        results = self.execute_query(data)
        
        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")
        
        # Crear DataFrame
        df = pd.DataFrame(results)
        
        # Excluir la columna 'cajaxd' si existe
        if 'cajaxd' in df.columns:
            df = df.drop(columns=['cajaxd'])
        
        # Aplicar encabezados personalizados (si existen)
        if hasattr(self, "get_column_headers"):
            column_headers = self.get_column_headers()
            if column_headers:
                df = df.rename(columns=column_headers)
        
        # Generar CSV con encabezado
        output = BytesIO()
        df.to_csv(output, sep=';', index=False, encoding='utf-8', header=True)
        output.seek(0)
        
        return output.getvalue()

    def get_query(self, params):
        """
        Consulta SQL modificada para mostrar cada documento individualmente
        sin agrupar por día
        """
        query = """
-- Facturas normales (individuales, sin agrupar)
SELECT 
    TO_CHAR(am.invoice_date, 'DD/MM/YYYY') as fecha,
    COALESCE(am.caja_id, 0) as caja_id,
    '4' as clasedocumento,
    '01' as tipodocumento,
    COALESCE(am.control, 'NA') as controld,
    COALESCE(am.sello, 'NA') as cod_generacion,
    'NA' as controlinternodeldte,
    'NA' as controlinternoaldte,
    COALESCE(am.uuid, 'NA') as documentodel,
    COALESCE(am.uuid, 'NA') as documentoal,
    '' as caja,
    COALESCE(am.caja_id::text, '') AS cajaxd,
    COALESCE(am.exento, 0.00) AS exento,
    0.00 AS exentonoproporcional,
    COALESCE(am.nosujeto, 0.00) AS nosujeto,
    COALESCE(am.gravado_local, 0.00) AS gravadolocal,
    COALESCE(am.gravado_exportacion, 0.00) AS gravadoexportacion,
    COALESCE(am.gravado_exportacion_ca, 0.00) AS exportacionfueracca,
    COALESCE(am.gravado_exportacion_se, 0.00) AS exportacionservicios,
    COALESCE(am.gravado_exportacion_zf, 0.00) AS zonafranca,
    COALESCE(am.tercero, 0.00) AS ventaterceros,
    COALESCE(am.exento, 0.00) + COALESCE(am.nosujeto, 0.00) + COALESCE(am.gravado_local, 0.00) + 
    COALESCE(am.gravado_exportacion, 0.00) + COALESCE(am.gravado_exportacion_ca, 0.00) + 
    COALESCE(am.gravado_exportacion_se, 0.00) + COALESCE(am.gravado_exportacion_zf, 0.00) + 
    COALESCE(am.tercero, 0.00) AS total,
    am.tipo_operaciondte as tipo_operaciondte,
    am.tipo_ingresodte AS tipo_ingresodte,
    '2' as anexo
FROM (
    SELECT 
        am.id,
        am.invoice_date,
        am.caja_id,
        am.uuid,
        am.control,
        am.tipo_operaciondte,
        am.tipo_ingresodte,
        am.sello,
        -- Exento
        (SELECT COALESCE(SUM(ail.price_subtotal), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND NOT EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id 
             AND LOWER(atg.code) IN ('iva', 'nosujeto', 'ccf', 'nogravada')
         )) as exento,
        -- No Sujeto
        (SELECT COALESCE(SUM(ail.price_subtotal), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id 
             AND LOWER(atg.code) = 'nosujeto'
         )) as nosujeto,
        -- Gravado Local (con IVA)
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )
         AND NOT EXISTS (
             SELECT 1 FROM odoosv_fiscal_document doc 
             WHERE am.tipo_documento_id = doc.id 
             AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
         )) as gravado_local,
        -- Exportación
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'Exportacion'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion,
        -- Exportación CA
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionCA'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_ca,
        -- Exportación SE
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionSE'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_se,
        -- Exportación ZF
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionZF'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_zf,
        -- Tercero
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'Factura Tercero'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as tercero
    FROM account_move am
    INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
    WHERE EXTRACT(MONTH FROM am.invoice_date) = %(month)s
        AND EXTRACT(YEAR FROM am.invoice_date) = %(year)s
        AND am.company_id IN %(company_id)s
        AND am.state != 'cancel'
        AND am.move_type = 'out_invoice'
        AND am.uuid IS NOT NULL
        AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
        AND (am.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
) am

UNION ALL

-- Devoluciones individuales (sin agrupar)
SELECT 
    TO_CHAR(am.fecha_invalidacion, 'DD/MM/YYYY') as fecha,
    COALESCE(am.caja_id, 0) as caja_id,
    '4' as clasedocumento,
    '01' as tipodocumento,
    'NA' as controld,
    'NA' as cod_generacion,
    'NA' as controlinternodeldte,
    'NA' as controlinternoaldte,
    am.reversion_sello as documentodel,
    am.reversion_sello as documentoal,
    '' as caja,
    COALESCE(am.caja_id::text, '') AS cajaxd,
    -COALESCE(am.exento, 0.00) AS exento,
    0.00 AS exentonoproporcional,
    -COALESCE(am.nosujeto, 0.00) AS nosujeto,
    -COALESCE(am.gravado_local, 0.00) AS gravadolocal,
    -COALESCE(am.gravado_exportacion, 0.00) AS gravadoexportacion,
    -COALESCE(am.gravado_exportacion_ca, 0.00) AS exportacionfueracca,
    -COALESCE(am.gravado_exportacion_se, 0.00) AS exportacionservicios,
    -COALESCE(am.gravado_exportacion_zf, 0.00) AS zonafranca,
    -COALESCE(am.tercero, 0.00) AS ventaterceros,
    -COALESCE(am.total_devolucion, 0.00) AS total,
    am.tipo_operaciondte as tipo_operaciondte,
    am.tipo_ingresodte AS tipo_ingresodte,
    '2' as anexo
FROM (
    SELECT 
        am.id,
        am.fecha_invalidacion,
        am.caja_id,
        am.tipo_operaciondte,
        am.tipo_ingresodte,
        am.reversion_sello,
        -- Exento
        (SELECT COALESCE(SUM(ail.price_subtotal), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND NOT EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id 
             AND LOWER(atg.code) IN ('iva', 'nosujeto', 'ccf', 'nogravada')
         )) as exento,
        -- No Sujeto
        (SELECT COALESCE(SUM(ail.price_subtotal), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id 
             AND LOWER(atg.code) = 'nosujeto'
         )) as nosujeto,
        -- Gravado Local (con IVA)
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         WHERE ail.move_id = am.id
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )
         AND NOT EXISTS (
             SELECT 1 FROM odoosv_fiscal_document doc 
             WHERE am.tipo_documento_id = doc.id 
             AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
         )) as gravado_local,
        -- Exportación
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'Exportacion'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion,
        -- Exportación CA
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionCA'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_ca,
        -- Exportación SE
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionSE'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_se,
        -- Exportación ZF
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'ExportacionZF'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as gravado_exportacion_zf,
        -- Tercero
        (SELECT COALESCE(SUM(ail.price_total), 0.00)
         FROM account_move_line ail
         INNER JOIN odoosv_fiscal_document doc ON am.tipo_documento_id = doc.id
         WHERE ail.move_id = am.id
         AND doc.codigo = 'Factura Tercero'
         AND EXISTS (
             SELECT 1 FROM account_move_line_account_tax_rel ailt
             INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
             INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
             WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
         )) as tercero,
        -- Total (amount_total ya incluye todo)
        am.amount_total as total_devolucion
    FROM account_move am
    INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
    WHERE EXTRACT(MONTH FROM am.fecha_invalidacion) = %(month)s
        AND EXTRACT(YEAR FROM am.fecha_invalidacion) = %(year)s
        AND am.company_id IN %(company_id)s
        AND am.state = 'cancel'
        AND am.es_factura_devolucion = TRUE
        AND am.move_type = 'out_invoice'
        AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
        AND am.reversion_sello IS NOT NULL
) am

ORDER BY cajaxd, fecha, cod_generacion;
"""
        return query
    
    def execute_query(self, params):
        self.validate_parameters(params)
        self._set_filtro_dte(params)

        try:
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