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

class Anexo2DTE(BaseReport):
    report_name = 'anexo2_dte'
    report_title = 'Anexo 2 DTE'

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
            'Sello': 40,  # UUID más largo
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
        
        # 🔹 Ejecutar la consulta SQL
        results = self.execute_query(data)
        
        if not results:
            raise UserError("No se encontraron resultados para los parámetros proporcionados.")
        
        # 🔹 Asegurar que los resultados sean lista de diccionarios
        if isinstance(results, dict):
            results = [results]
        
        # 🔹 Crear DataFrame
        df = pd.DataFrame(results)
        
        # 🔹 Aplicar encabezados personalizados (si existen)
        if hasattr(self, "get_column_headers"):
            column_headers = self.get_column_headers()
            if column_headers:
                df = df.rename(columns=column_headers)
        
        # 🔹 Crear workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Anexo 2 DTE"
        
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
        """Genera un archivo CSV sin encabezado y con ';' como separador"""
        if not data:
            raise UserError("No hay datos para generar el CSV")
        df = pd.DataFrame(data)
         # pero no debe aparecer en el CSV final
        if 'cajaxd' in df.columns:
            df = df.drop(columns=['cajaxd'])
        output = BytesIO()
        df.to_csv(output, sep=';', index=False, header=False)
        output.seek(0)
        return output.getvalue()
    
    def get_query(self, params):
        query = """
-- Facturas normales
-- Facturas normales
SELECT 
    TO_CHAR(fd.fecha, 'DD/MM/YYYY') as fecha,
    '4' as clasedocumento,
    '01' as tipodocumento,
    'NA' as resolucion,
    'NA' as serie,
    'NA' as controlinternodel,
    'NA' as controlinternoal,
    fd.documentodel,
    fd.documentoal,
    '' as caja,
    COALESCE(fd.caja_id::text, '') AS cajaxd,
    COALESCE(e.exento, 0.00) AS exento,
    0.00 AS exentonoproporcional,
    COALESCE(n.nosujeto, 0.00) AS nosujeto,
    COALESCE(g_l.gravado_local, 0.00) + COALESCE(r.retenido, 0.00) AS gravadolocal,
    COALESCE(g_e.gravado_exportacion, 0.00) + COALESCE(i_e.iva_exportacion, 0.00) AS gravadoexportacion,
    COALESCE(g_ca.gravado_exportacion_ca, 0.00) + COALESCE(i_ca.iva_exportacion_ca, 0.00) AS exportacionfueracca,
    COALESCE(g_se.gravado_exportacion_se, 0.00) + COALESCE(i_se.iva_exportacion_se, 0.00) AS exportacionservicios,
    COALESCE(g_zf.gravado_exportacion_zf, 0.00) + COALESCE(i_zf.iva_exportacion_zf, 0.00) AS zonafranca,
    COALESCE(t.tercero, 0.00) + COALESCE(i_t.iva_tercero, 0.00) AS ventaterceros,
    COALESCE(e.exento, 0.00) + COALESCE(n.nosujeto, 0.00) + COALESCE(g_l.gravado_local, 0.00) + 
    COALESCE(g_e.gravado_exportacion, 0.00) + COALESCE(i_e.iva_exportacion, 0.00) + 
    COALESCE(g_ca.gravado_exportacion_ca, 0.00) + COALESCE(g_se.gravado_exportacion_se, 0.00) + 
    COALESCE(g_zf.gravado_exportacion_zf, 0.00) + COALESCE(t.tercero, 0.00) + COALESCE(r.retenido, 0.00) AS total,
    COALESCE(fd.tipo_operaciondte, '') as tipo_operaciondte,
    COALESCE(fd.tipo_ingresodte, '') AS tipo_ingresodte,
    '2' as anexo
FROM (
    -- Subquery modificada para facturas normales
    SELECT 
        fech.fecha,
        fech.controld,
        fech.cod_generacion,
        fech.documentodel,
        fech.documentoal,
        fech.cantidad_dia,
        fech.caja_id,
        fech.estado,
        fech.tipo_operaciondte,
        fech.tipo_ingresodte
    FROM (
        SELECT 
            f.fecha,
            f.caja_id,
            f.estado, 
            MIN(CASE WHEN f.rn_id_asc = 1 THEN f.control ELSE NULL END) AS controld,
            MIN(CASE WHEN f.rn_id_asc = 1 THEN f.sello ELSE NULL END) AS cod_generacion,
            MIN(CASE WHEN f.rn_create_asc = 1 THEN f.uuid ELSE NULL END) AS documentodel,
            MIN(CASE WHEN f.rn_create_desc = 1 THEN f.uuid ELSE NULL END) AS documentoal,
            COUNT(*) AS cantidad_dia,
            MAX(f.tipo_operaciondte) as tipo_operaciondte,
            MAX(f.tipo_ingresodte) as tipo_ingresodte
        FROM (
            SELECT 
                CAST(am.invoice_date AS DATE) AS fecha,
                am.uuid,
                am.control,
                am.sello,
                am.caja_id,
                am.es_factura_devolucion,
                am.reversion_sello,
                am.state as estado,
                am.tipo_operaciondte,
                am.tipo_ingresodte,
                ROW_NUMBER() OVER (PARTITION BY CAST(am.invoice_date AS DATE), am.caja_id ORDER BY am.create_date, am.id) AS rn_create_asc,
                ROW_NUMBER() OVER (PARTITION BY CAST(am.invoice_date AS DATE), am.caja_id ORDER BY am.create_date DESC, am.id DESC) AS rn_create_desc,
                ROW_NUMBER() OVER (PARTITION BY CAST(am.invoice_date AS DATE), am.caja_id ORDER BY am.id) AS rn_id_asc,
                COUNT(*) OVER (PARTITION BY am.invoice_date::date, am.caja_id) AS cantidad_dia,
                ofd.codigo
            FROM account_move am 
            INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
             WHERE EXTRACT(MONTH FROM am.invoice_date) = %(month)s
                AND EXTRACT(YEAR FROM am.invoice_date) = %(year)s
                AND am.company_id IN %(company_id)s
                AND am.state != 'cancel' 
                AND am.move_type = 'out_invoice' 
                AND am.uuid IS NOT null 
                AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
                AND (am.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
              --  AND (am.es_factura_devolucion = FALSE OR am.es_factura_devolucion IS NULL)
        ) f
        GROUP BY f.fecha, f.caja_id, f.estado
    ) fech
) fd
LEFT JOIN (
    SELECT 
        DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(ail.price_total), 0.00) AS gravado_local
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE EXISTS (
        SELECT 1 FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND ai.state = 'posted' 
    AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s)
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL) -- Solo facturas normales
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    AND NOT EXISTS (
        SELECT 1 FROM odoosv_fiscal_document doc
        WHERE ai.tipo_documento_id = doc.id
        AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
    )
    GROUP BY fecha, ai.caja_id
) g_l ON fd.fecha = g_l.fecha AND fd.caja_id = g_l.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'Exportacion'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) =%(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) g_e ON fd.fecha = g_e.fecha AND fd.caja_id = g_e.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion_ca
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'ExportacionCA'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) g_ca ON fd.fecha = g_ca.fecha AND fd.caja_id = g_ca.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion_zf
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'ExportacionZF'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) g_zf ON fd.fecha = g_zf.fecha AND fd.caja_id = g_zf.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS gravado_exportacion_se
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'ExportacionSE'
   -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) g_se ON fd.fecha = g_se.fecha AND fd.caja_id = g_se.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_total
                ELSE ail.price_total
            END
        ), 0.00) AS tercero
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    where EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) = 'iva'
    )
    AND ai.move_type = 'out_invoice'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND doc.codigo = 'Factura Tercero'
  --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) t ON fd.fecha = t.fecha AND fd.caja_id = t.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(am.date, am.invoice_date)) AS fecha, 
        am.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN am.state = 'cancel' AND am.es_factura_devolucion = TRUE THEN ail.price_subtotal
                ELSE ail.price_subtotal
            END
        ), 0.00) AS exento
    FROM account_move_line ail
    INNER JOIN account_move am ON am.id = ail.move_id
    INNER JOIN odoosv_fiscal_document ofd ON am.tipo_documento_id = ofd.id
    where NOT EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
        AND LOWER(atg.code) IN ('iva', 'nosujeto', 'ccf', 'nogravada')
    )
    AND am.move_type = 'out_invoice'
    AND (
          (am.state = 'posted' AND (am.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (am.state = 'cancel' AND am.es_factura_devolucion = TRUE)
      )
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    -- AND (am.es_factura_devolucion = FALSE OR am.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(am.date, am.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(am.date, am.invoice_date)) =%(month)s 
    AND am.company_id IN %(company_id)s
    GROUP BY fecha, am.caja_id
) e ON fd.fecha = e.fecha AND fd.caja_id = e.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha, 
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_local
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    AND NOT EXISTS (
        SELECT 1 FROM odoosv_fiscal_document doc
        WHERE ai.tipo_documento_id = doc.id
        AND doc.codigo IN ('Exportacion', 'ExportacionCA', 'ExportacionZF', 'ExportacionSE', 'Factura Tercero')
    )
    GROUP BY fecha, ai.caja_id
) i_l ON fd.fecha = i_l.fecha AND fd.caja_id = i_l.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha, 
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'Exportacion'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
     -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) i_e ON fd.fecha = i_e.fecha AND fd.caja_id = i_e.caja_id
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion_ca
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'ExportacionCA'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) i_ca ON fd.fecha = i_ca.fecha AND fd.caja_id = i_ca.caja_id
/* Unión con IVA exportación ZF */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion_zf
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'ExportacionZF'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) i_zf ON fd.fecha = i_zf.fecha AND fd.caja_id = i_zf.caja_id
/* Unión con IVA exportación SE */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_exportacion_se
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'ExportacionSE'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    --  AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) i_se ON fd.fecha = i_se.fecha AND fd.caja_id = i_se.caja_id
/* Unión con IVA tercero */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva_tercero
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document doc ON ai.tipo_documento_id = doc.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    AND doc.codigo = 'Factura Tercero'
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
     -- AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) i_t ON fd.fecha = i_t.fecha AND fd.caja_id = i_t.caja_id
/* Unión con IVA general */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.credit - ait.debit)
                ELSE (ait.credit - ait.debit)
            END
        ), 0.00) AS iva
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE LOWER(atg.code) = 'iva'
    AND ai.move_type = 'out_invoice'
    --AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) i ON fd.fecha = i.fecha AND fd.caja_id = i.caja_id
/* Unión con nosujeto */

LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
           ai.caja_id,
           COALESCE(SUM(
               CASE 
                   WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN ail.price_subtotal
                   ELSE ail.price_subtotal
               END
           ), 0.00) AS nosujeto
    FROM account_move_line ail
    INNER JOIN account_move ai ON ai.id = ail.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE EXISTS (
        SELECT 1 
        FROM account_move_line_account_tax_rel ailt
        INNER JOIN account_tax atx ON ailt.account_tax_id = atx.id
        INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
        WHERE ailt.account_move_line_id = ail.id 
          AND LOWER(atg.code) = 'nosujeto'
    )
    AND ai.move_type = 'out_invoice'
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    --AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND (
        (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
        OR 
        (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
    )
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) n ON fd.fecha = n.fecha AND fd.caja_id = n.caja_id


/* Unión con retenido */
LEFT JOIN (
    SELECT DATE(COALESCE(ai.date, ai.invoice_date)) AS fecha,
        ai.caja_id,
        COALESCE(SUM(
            CASE 
                WHEN ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE THEN (ait.debit - ait.credit)
                ELSE (ait.debit - ait.credit)
            END
        ), 0.00) AS retenido
    FROM account_move_line ait 
    INNER JOIN account_tax atx ON ait.tax_line_id = atx.id
    INNER JOIN account_tax_group atg ON atx.tax_group_id = atg.id
    INNER JOIN account_move ai ON ai.id = ait.move_id
    INNER JOIN odoosv_fiscal_document ofd ON ai.tipo_documento_id = ofd.id
    WHERE LOWER(atg.code) = 'retencion'
    AND ai.move_type = 'out_invoice'
    AND (LOWER(ofd.name) = 'factura' OR LOWER(ofd.name) = 'ticket parqueo')
    AND (
          (ai.state = 'posted' AND (ai.dte_estado = 'PROCESADO' OR NOT %(filtrar_dte)s))
          OR 
          (ai.state = 'cancel' AND ai.es_factura_devolucion = TRUE)
      )
      --AND (ai.es_factura_devolucion = FALSE OR ai.es_factura_devolucion IS NULL)
    AND DATE_PART('year', COALESCE(ai.date, ai.invoice_date)) = %(year)s
    AND DATE_PART('month', COALESCE(ai.date, ai.invoice_date)) = %(month)s
    AND ai.company_id IN %(company_id)s
    GROUP BY fecha, ai.caja_id
) r ON fd.fecha = r.fecha AND fd.caja_id = r.caja_id
UNION ALL

-- DEVOLUCIONES INDIVIDUALES (sin agrupar)
SELECT 
    TO_CHAR(am.fecha_invalidacion, 'DD/MM/YYYY') as fecha,
    '4' as clasedocumento,
    '01' as tipodocumento,
    'NA' as resolucion,
    'NA' as serie,
    'NA' as controlinternodel,
    'NA' as controlinternoal,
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
    COALESCE(am.tipo_operaciondte, '') as tipo_operaciondte,
    COALESCE(am.tipo_ingresodte, '') AS tipo_ingresodte,
    '2' as anexo
FROM (
    SELECT 
        am.id,
        am.fecha_invalidacion,
        am.caja_id,
        am.reversion_sello,
        am.tipo_operaciondte,
        am.tipo_ingresodte,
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

ORDER BY cajaxd, fecha;

"""
        return query
    
    def execute_query(self, params):
        self.validate_parameters(params)
        self._set_filtro_dte(params)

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