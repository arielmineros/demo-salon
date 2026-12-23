# Análisis de nóminas: una fila por línea de nómina para verlas en pivote y gráfico por
# empleado, departamento, regla y lote. Port del "Payslip Report" de Cybrosys
# (hr_payslip_monthly_report 14.0) que usaba el Odoo 14 de Biggest; sin el envío de recibos por correo.
from odoo import fields, models, tools


class SvPayrollAnalysisReport(models.Model):
    _name = 'sv.payroll.analysis.report'
    _description = 'Análisis de nóminas'
    _auto = False
    _rec_name = 'payslip_id'
    _order = 'date_from desc, employee_id'

    payslip_id = fields.Many2one('hr.payslip', string="Nómina", readonly=True)
    payslip_run_id = fields.Many2one('hr.payslip.run', string="Lote", readonly=True)
    employee_id = fields.Many2one('hr.employee', string="Empleado", readonly=True)
    # Como en el reporte del Odoo 14: departamento y puesto actuales del empleado
    department_id = fields.Many2one('hr.department', string="Departamento", readonly=True)
    job_id = fields.Many2one('hr.job', string="Puesto", readonly=True)
    company_id = fields.Many2one('res.company', string="Compañía", readonly=True)
    date_from = fields.Date(string="Desde", readonly=True)
    date_to = fields.Date(string="Hasta", readonly=True)
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('verify', 'En espera'),
        ('done', 'Hecho'),
        ('cancel', 'Rechazada'),
    ], string="Estado", readonly=True)
    struct_id = fields.Many2one('hr.payroll.structure', string="Estructura", readonly=True)
    category_id = fields.Many2one('hr.salary.rule.category', string="Categoría", readonly=True)
    salary_rule_id = fields.Many2one('hr.salary.rule', string="Regla", readonly=True)
    amount = fields.Float(string="Importe", readonly=True, digits='Payroll')

    def init(self):
        # El original agrupaba por importe y nombre de línea, lo que fundía líneas iguales de la
        # misma nómina; aquí cada línea es una fila. El importe usa la fórmula de om_hr_payroll
        # (cantidad × importe × tasa / 100), sin redondear, porque `total` no se guarda en la base.
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT psl.id AS id,
                       ps.id AS payslip_id,
                       ps.payslip_run_id AS payslip_run_id,
                       ps.employee_id AS employee_id,
                       emp.department_id AS department_id,
                       emp.job_id AS job_id,
                       ps.company_id AS company_id,
                       ps.date_from AS date_from,
                       ps.date_to AS date_to,
                       ps.state AS state,
                       ps.struct_id AS struct_id,
                       psl.category_id AS category_id,
                       psl.salary_rule_id AS salary_rule_id,
                       COALESCE(psl.quantity, 0) * COALESCE(psl.amount, 0) * COALESCE(psl.rate, 0) / 100.0 AS amount
                  FROM hr_payslip_line psl
                  JOIN hr_payslip ps ON ps.id = psl.slip_id
                  JOIN hr_employee emp ON emp.id = ps.employee_id
            )
        """)
