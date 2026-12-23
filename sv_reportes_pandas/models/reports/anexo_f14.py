# models/reports/anexo_f14.py

from .base_report import BaseReport, ids_companias, nombre_companias
from datetime import date
from dateutil.relativedelta import relativedelta
from odoo.exceptions import UserError
import psycopg2
import logging
import pandas as pd
from io import BytesIO

_logger = logging.getLogger(__name__)

class AnexoF14(BaseReport):
    report_name = 'anexo_f14'
    report_title = 'Anexo F14'
    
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

    def get_query(self, params):
        """Consulta del Anexo F14: retenciones de renta del mes.

        Planilla (código 01, o 11 si el contrato es de servicios profesionales): una fila por empleado
        con lo pagado en sus nóminas confirmadas cuyo período termina en el mes (sin liquidaciones),
        por los códigos de regla de sv_rrhh. Compras (código 11): facturas de proveedor publicadas
        con el impuesto del grupo ISR; monto = base de las líneas con ese impuesto.
        """
        return r"""
WITH nominas AS (
    SELECT hp.id, hp.employee_id, hp.contract_id, COALESCE(hps.code, '') AS estructura
    FROM hr_payslip hp
    LEFT JOIN hr_payroll_structure hps ON hps.id = hp.struct_id
    WHERE hp.state = 'done'
      AND hp.company_id IN %(company_id)s
      AND hp.date_to BETWEEN %(date_from)s AND %(date_to)s
      AND COALESCE(hps.code, '') <> 'SV_SEVERANCE'
),
lineas AS (
    SELECT n.employee_id, n.contract_id, n.estructura, hpl.code, cat.code AS categoria,
           (hpl.quantity * hpl.amount * hpl.rate / 100)::numeric AS total
    FROM nominas n
    JOIN hr_payslip_line hpl ON hpl.slip_id = n.id
    LEFT JOIN hr_salary_rule_category cat ON cat.id = hpl.category_id
),
montos AS (
    SELECT l.employee_id,
        BOOL_OR(COALESCE(hc.sv_professional_services, FALSE)) AS honorarios,
        -- Sueldo, vacación, horas extra, nocturnidad, asuetos y comisiones
        SUM(CASE WHEN l.estructura NOT IN ('SV_AGUINALDO', 'SV_QUINCENA25')
                  AND l.code IN ('BASIC', 'SV_VACATION', 'SV_OT_DAY', 'SV_NIGHT_SHIFT',
                                 'SV_HOLIDAY_DAY', 'SV_COMMISSION')
                 THEN l.total ELSE 0 END) AS devengado,
        -- Quincena 25 y viáticos
        SUM(CASE WHEN (l.estructura = 'SV_QUINCENA25' AND l.code = 'BASIC') OR l.code = 'SV_HOUSING'
                 THEN l.total ELSE 0 END) AS bonificaciones,
        SUM(CASE WHEN l.estructura = 'SV_AGUINALDO' AND l.code IN ('BASIC', 'SV_AGUINALDO_BONUS')
                 THEN l.total ELSE 0 END) AS aguinaldo,
        -- Las retenciones son líneas negativas
        -SUM(CASE WHEN l.categoria = 'SV_ISR' THEN l.total ELSE 0 END) AS renta,
        -SUM(CASE WHEN l.categoria = 'SV_ISSS' THEN l.total ELSE 0 END) AS isss,
        -SUM(CASE WHEN l.categoria = 'SV_PENSION' THEN l.total ELSE 0 END) AS pension
    FROM lineas l
    LEFT JOIN hr_contract hc ON hc.id = l.contract_id
    GROUP BY l.employee_id
),
empleados AS (
    SELECT he.id,
        CASE WHEN NULLIF(TRIM(he.sv_first_surname), '') IS NOT NULL
              AND NULLIF(TRIM(he.sv_first_name), '') IS NOT NULL
             THEN CONCAT_WS(' ', NULLIF(TRIM(he.sv_first_surname), ''), NULLIF(TRIM(he.sv_second_surname), ''),
                            NULLIF(TRIM(he.sv_married_surname), ''), NULLIF(TRIM(he.sv_first_name), ''), NULLIF(TRIM(he.sv_middle_name), ''))
             ELSE he.name
        END AS nombre,
        NULLIF(regexp_replace(COALESCE(he.sv_dui, ''), '\D', '', 'g'), '') AS dui,
        NULLIF(regexp_replace(COALESCE(he.sv_nit, ''), '\D', '', 'g'), '') AS nit,
        COALESCE(afp.regime = 'ipsfa', FALSE) AS ipsfa
    FROM hr_employee he
    LEFT JOIN sv_afp afp ON afp.id = he.sv_afp_id
),
planilla_data AS (
    SELECT
        1 AS "DOMICILIADO",
        9300 AS "CODIGODEPAIS",
        e.nombre AS "APELLIDOS,NOMBRERAZONODENOMINACION",
        -- Con DUI (o NIT homologado de 9 dígitos) se informa el DUI y el NIT va vacío
        CASE WHEN e.dui IS NOT NULL OR length(e.nit) = 9 THEN ''
             ELSE COALESCE(e.nit, '00000000000000') END AS "NIT/NIF",
        CASE WHEN e.dui IS NOT NULL THEN e.dui
             WHEN length(e.nit) = 9 THEN e.nit
             WHEN e.nit IS NOT NULL THEN ''
             ELSE '000000000' END AS "DUI",
        CASE WHEN m.honorarios THEN '11' ELSE '01' END AS "CODIGODEINGRESO",
        ROUND(m.devengado, 2) AS "MONTODEVENGADO",
        ROUND(m.bonificaciones, 2) AS "MONTODEVENGADOPORBONIFICACIONESYGRATIFICACIONES",
        ROUND(m.renta, 2) AS "IMPUESTORETENIDO",
        ROUND(LEAST(m.aguinaldo, %(aguinaldo_exento)s), 2) AS "AGUINALDOEXTENTO",
        ROUND(GREATEST(m.aguinaldo - %(aguinaldo_exento)s, 0), 2) AS "AGUINALDOGRAVADO",
        ROUND(CASE WHEN e.ipsfa THEN 0 ELSE m.pension END, 2) AS "AFP",
        ROUND(m.isss, 2) AS "ISSS",
        0 AS "INPEP",
        ROUND(CASE WHEN e.ipsfa THEN m.pension ELSE 0 END, 2) AS "IPSFA",
        0 AS "CEFAFA",
        0 AS "BIENESTAR_MAGISTERIAL",
        0 AS "ISSS_IVM",
        '1' AS "TIPO_DE_OPERACION",
        '2' AS "CLASIFICACION",
        '4' AS "SECTOR",
        '2' AS "TIPO_DE_COSTO/GASTO",
        to_char(%(date_from)s::date, 'MMYYYY') AS "PERIODO"
    FROM montos m
    JOIN empleados e ON e.id = m.employee_id
    WHERE m.devengado <> 0 OR m.bonificaciones <> 0 OR m.aguinaldo <> 0 OR m.renta <> 0
),
compras AS (
    SELECT am.id
    FROM account_move am
    WHERE am.move_type = 'in_invoice'
      AND am.state = 'posted'
      AND am.company_id IN %(company_id)s
      AND am.invoice_date BETWEEN %(date_from)s AND %(date_to)s
),
retenciones AS (
    -- Renta retenida: líneas de impuesto del grupo ISR
    SELECT aml.move_id, ABS(SUM(aml.balance)) AS retenido
    FROM account_move_line aml
    JOIN compras c ON c.id = aml.move_id
    JOIN account_tax t ON t.id = aml.tax_line_id
    JOIN account_tax_group g ON g.id = t.tax_group_id
    WHERE LOWER(g.code) = 'isr'
    GROUP BY aml.move_id
),
bases AS (
    -- Monto sujeto: valor sin IVA de las líneas que llevan el impuesto ISR
    SELECT aml.move_id, SUM(aml.balance) AS base
    FROM account_move_line aml
    JOIN compras c ON c.id = aml.move_id
    WHERE aml.display_type = 'product'
      AND EXISTS (
          SELECT 1
          FROM account_move_line_account_tax_rel rel
          JOIN account_tax t ON t.id = rel.account_tax_id
          JOIN account_tax_group g ON g.id = t.tax_group_id
          WHERE rel.account_move_line_id = aml.id AND LOWER(g.code) = 'isr')
    GROUP BY aml.move_id
),
facturacion_data AS (
    SELECT
        CASE WHEN rp.country_id IS NULL OR rc.code = 'SV' THEN 1 ELSE 2 END AS "DOMICILIADO",
        9300 AS "CODIGODEPAIS",
        rp.name AS "APELLIDOS,NOMBRERAZONODENOMINACION",
        CASE WHEN p.dui IS NOT NULL OR length(p.nit) = 9 THEN ''
             ELSE COALESCE(p.nit, '00000000000000') END AS "NIT/NIF",
        CASE WHEN p.dui IS NOT NULL THEN p.dui
             WHEN length(p.nit) = 9 THEN p.nit
             WHEN p.nit IS NOT NULL THEN ''
             ELSE '000000000' END AS "DUI",
        '11' AS "CODIGODEINGRESO",
        ROUND(COALESCE(b.base, 0)::numeric, 2) AS "MONTODEVENGADO",
        0 AS "MONTODEVENGADOPORBONIFICACIONESYGRATIFICACIONES",
        ROUND(r.retenido::numeric, 2) AS "IMPUESTORETENIDO",
        0 AS "AGUINALDOEXTENTO",
        0 AS "AGUINALDOGRAVADO",
        0 AS "AFP",
        0 AS "ISSS",
        0 AS "INPEP",
        0 AS "IPSFA",
        0 AS "CEFAFA",
        0 AS "BIENESTAR_MAGISTERIAL",
        0 AS "ISSS_IVM",
        -- Catálogos de sv_fe (ya guardan el código de Hacienda); si la factura no lo tiene, el del proveedor
        COALESCE(NULLIF(am.tipo_operaciondte_compras, ''), NULLIF(rp.tipo_operaciondte_compras, ''), '')
            AS "TIPO_DE_OPERACION",
        COALESCE(NULLIF(am.clasificacion, ''), NULLIF(rp.clasificacion, ''), '') AS "CLASIFICACION",
        COALESCE(NULLIF(am.sector, ''), NULLIF(rp.sector, ''), '') AS "SECTOR",
        COALESCE(NULLIF(am.tipo_costo_gasto, ''), NULLIF(rp.tipo_costo_gasto, ''), '') AS "TIPO_DE_COSTO/GASTO",
        to_char(am.invoice_date, 'MMYYYY') AS "PERIODO"
    FROM retenciones r
    JOIN account_move am ON am.id = r.move_id
    LEFT JOIN bases b ON b.move_id = am.id
    JOIN res_partner rp ON rp.id = COALESCE(am.commercial_partner_id, am.partner_id)
    LEFT JOIN res_country rc ON rc.id = rp.country_id
    CROSS JOIN LATERAL (
        SELECT NULLIF(regexp_replace(COALESCE(rp.dui, ''), '\D', '', 'g'), '') AS dui,
               NULLIF(regexp_replace(COALESCE(rp.nit, ''), '\D', '', 'g'), '') AS nit
    ) p
),
combined_data AS (
    SELECT * FROM planilla_data
    UNION ALL
    SELECT * FROM facturacion_data
)
SELECT 
    "DOMICILIADO",
    "CODIGODEPAIS",
    "APELLIDOS,NOMBRERAZONODENOMINACION",
    "NIT/NIF",
    "DUI",
    MAX("CODIGODEINGRESO") AS "CODIGODEINGRESO",
    SUM("MONTODEVENGADO") AS "MONTODEVENGADO",
    SUM("MONTODEVENGADOPORBONIFICACIONESYGRATIFICACIONES") AS "MONTODEVENGADOPORBONIFICACIONESYGRATIFICACIONES",
    SUM("IMPUESTORETENIDO") AS "IMPUESTORETENIDO",
    SUM("AGUINALDOEXTENTO") AS "AGUINALDOEXTENTO",
    SUM("AGUINALDOGRAVADO") AS "AGUINALDOGRAVADO",
    SUM("AFP") AS "AFP",
    SUM("ISSS") AS "ISSS",
    SUM("INPEP") AS "INPEP",
    SUM("IPSFA") AS "IPSFA",
    SUM("CEFAFA") AS "CEFAFA",
    SUM("BIENESTAR_MAGISTERIAL") AS "BIENESTAR_MAGISTERIAL",
    SUM("ISSS_IVM") AS "ISSS_IVM",
    MAX("TIPO_DE_OPERACION") AS "TIPO_DE_OPERACION",
    MAX("CLASIFICACION") AS "CLASIFICACION",
    MAX("SECTOR") AS "SECTOR",
    MAX("TIPO_DE_COSTO/GASTO") AS "TIPO_DE_COSTO/GASTO",
    "PERIODO"
FROM combined_data
GROUP BY 
    "DOMICILIADO",
    "CODIGODEPAIS",
    "APELLIDOS,NOMBRERAZONODENOMINACION",
    "NIT/NIF",
    "DUI",
    "PERIODO"
ORDER BY "APELLIDOS,NOMBRERAZONODENOMINACION"
"""

    def _aguinaldo_exento(self, fecha):
        """Monto del aguinaldo exento de renta vigente (parámetro legal de sv_rrhh; $1,500 si no hay)."""
        if 'sv.rule.parameter' in self.env:
            try:
                return float(self.env['sv.rule.parameter']._get_parameter_from_code(
                    'sv_aguinaldo_isr_exempt', fecha))
            except UserError:
                pass
        return 1500.0

    def execute_query(self, params):
        """Ejecuta la consulta SQL con mejor manejo de errores"""
        self.validate_parameters(params)
        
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
            if not 1 <= params['month'] <= 12:
                raise UserError(f"Mes no válido: {params['month']}")
            params['date_from'] = date(params['year'], params['month'], 1)
            params['date_to'] = params['date_from'] + relativedelta(months=1, days=-1)
            params['aguinaldo_exento'] = self._aguinaldo_exento(params['date_to'])
            # La consulta es SQL: que vea los cambios aún no escritos
            self.env.flush_all()

            # Ejecutar la consulta
            query = self.get_query(params)
            _logger.info("SQL Query: %s", query)
            self.env.cr.execute(query, params)
            results = self.env.cr.dictfetchall()
            
            if not results:
                error_msg = (
                    f"No se encontraron datos para el Anexo F14:\n"
                    f"- Año: {params['year']}\n"
                    f"- Mes: {params['month']}\n"
                    f"- Compañía: {nombre_companias(self.env, params['company_id'])}\n\n"
                    f"De la planilla solo se toman las nóminas confirmadas cuyo período termina en el mes; "
                    f"de las compras, las facturas de proveedor publicadas con el impuesto ISR.\n"
                )
                self.env['bus.bus']._sendone(
                    self.env.user.partner_id,
                    'simple_notification',
                    {
                        'title': 'No data',
                        'message': error_msg,
                        'type': 'warning',
                        'sticky': True
                    }
                )
                
                raise UserError(error_msg)
                
            return results
            
        except UserError:
            raise
        except psycopg2.Error as e:
            _logger.error("Database error: %s", str(e))
            raise UserError(f"Error de base de datos: {str(e)}")
        except Exception as e:
            _logger.error("Error executing query: %s", str(e), exc_info=True)
            raise UserError(f"Error al ejecutar la consulta: {str(e)}")