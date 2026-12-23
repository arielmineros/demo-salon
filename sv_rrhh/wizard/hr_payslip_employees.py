from odoo import api, fields, models


class HrPayslipEmployees(models.TransientModel):
    _inherit = 'hr.payslip.employees'

    department_ids = fields.Many2many(
        'hr.department', 'sv_payslip_employees_department_rel', 'wizard_id', 'department_id',
        string="Departamentos", default=lambda self: self._sv_default_run().sv_department_ids,
        help="Llena la lista con los empleados de estos departamentos (y subdepartamentos) que tienen "
             "contrato vigente en el período y aún no tienen nómina en el lote. La lista se puede ajustar a mano.")
    employee_ids = fields.Many2many(compute='_compute_sv_employee_ids', store=True, readonly=False)

    def _sv_default_run(self):
        if self.env.context.get('active_model', 'hr.payslip.run') != 'hr.payslip.run':
            return self.env['hr.payslip.run']
        return self.env['hr.payslip.run'].browse(self.env.context.get('active_id')).exists()

    @api.depends('department_ids')
    def _compute_sv_employee_ids(self):
        run = self._sv_default_run()
        for wizard in self:
            if not wizard.department_ids:
                continue  # sin departamentos: la lista se arma a mano, como siempre
            employees = self.env['hr.employee'].search([
                ('department_id', 'child_of', wizard.department_ids.ids),
                ('company_id', 'in', (run.company_id or self.env.company).ids),
            ])
            if run:
                employees -= run.slip_ids.filtered(lambda s: s.state != 'cancel').employee_id
                payslip = self.env['hr.payslip']
                employees = employees.filtered(
                    lambda e: payslip.get_contract(e, run.date_start, run.date_end))
            wizard.employee_ids = employees

    def compute_sheet(self):
        """Genera las nóminas con la estructura del período si tiene una (aguinaldo, Quincena 25...)."""
        payslip_run = self.env['hr.payslip.run'].browse(self.env.context.get('active_id'))
        if payslip_run.sv_struct_id:
            self = self.with_context(sv_struct_id=payslip_run.sv_struct_id.id)
        return super(HrPayslipEmployees, self).compute_sheet()
