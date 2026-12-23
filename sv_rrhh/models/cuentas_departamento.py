# -*- coding: utf-8 -*-
"""Cuentas contables por departamento para reglas salariales.

Una sola regla salarial (una sola fórmula, un solo código) puede contabilizar
a cuentas distintas según el departamento del empleado, en lugar de crear una
regla por departamento. Adaptado de la implementación de BeautyCorp.

Orden de búsqueda de cuentas para cada línea del recibo:
  1. Línea de la regla "Solo para" el tipo del empleado (honorarios o IPSFA):
     primero la que incluye su departamento y luego la que no tiene departamentos.
  2. Línea de la regla que incluye el departamento del empleado.
  3. Línea de la regla sin departamentos (aplica a "todos los demás").
  4. Cuentas configuradas directamente en la regla (comportamiento original).
La búsqueda es campo por campo: si la línea del departamento solo define la
cuenta deudora, la acreedora y la analítica se toman de la regla.

"Solo para" copia las estructuras Honorarios y Sueldo Quincenal (Ipsfa) del Odoo 14
de Biggest, que tenían cuentas propias (Proveedores varios, Retenciones IPSFA).
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import formatLang


class HrSalaryRuleAccountMapping(models.Model):
    _name = 'hr.salary.rule.account.mapping'
    _description = 'Cuentas por Departamento para Reglas Salariales'

    rule_id = fields.Many2one(
        'hr.salary.rule',
        string='Regla Salarial',
        required=True,
        ondelete='cascade',
        index=True,
    )
    department_ids = fields.Many2many(
        'hr.department',
        string='Departamentos',
        help="Seleccione uno o más departamentos. Si se deja vacío, se aplica a "
             "todos los departamentos que no tengan una línea específica.",
    )
    account_debit = fields.Many2one(
        'account.account',
        string='Cuenta Deudora',
        domain=[('deprecated', '=', False)],
    )
    account_credit = fields.Many2one(
        'account.account',
        string='Cuenta Acreedora',
        domain=[('deprecated', '=', False)],
    )
    analytic_account_id = fields.Many2one(
        'account.analytic.account',
        string='Cuenta Analítica',
    )
    sv_employee_type = fields.Selection(
        [('professional_services', 'Honorarios'), ('ipsfa', 'IPSFA')],
        string='Solo para',
        help="Honorarios: contratos de servicios profesionales. IPSFA: empleados cuya AFP es del "
             "régimen IPSFA. Estas líneas tienen prioridad sobre las de departamento. "
             "Vacío: cualquier empleado.",
    )

    @api.constrains('rule_id', 'department_ids', 'sv_employee_type')
    def _check_departamento_unico(self):
        """Por regla y "Solo para", un departamento solo puede estar en una línea
        y solo puede existir una línea sin departamentos."""
        types = dict(self._fields['sv_employee_type']._description_selection(self.env))
        for rule in self.mapped('rule_id'):
            for employee_type, mappings in rule.department_account_ids.grouped('sv_employee_type').items():
                vistos = self.env['hr.department']
                genericas = 0
                for mapping in mappings:
                    if not mapping.department_ids:
                        genericas += 1
                        continue
                    repetidos = mapping.department_ids & vistos
                    if repetidos:
                        raise ValidationError(_(
                            'La regla "%(regla)s" tiene el departamento "%(dep)s" en más '
                            'de una línea de cuentas.',
                            regla=rule.name,
                            dep=', '.join(repetidos.mapped('name')),
                        ))
                    vistos |= mapping.department_ids
                if genericas > 1:
                    if employee_type:
                        raise ValidationError(_(
                            'La regla "%(regla)s" solo puede tener una línea de cuentas sin '
                            'departamentos para "%(tipo)s".',
                            regla=rule.name, tipo=types[employee_type],
                        ))
                    raise ValidationError(_(
                        'La regla "%s" solo puede tener una línea de cuentas sin '
                        'departamentos (la que aplica a todos los demás).',
                        rule.name,
                    ))


class HrSalaryRule(models.Model):
    _inherit = 'hr.salary.rule'

    department_account_ids = fields.One2many(
        'hr.salary.rule.account.mapping',
        'rule_id',
        string='Cuentas por Departamento',
    )

    def _sv_get_cuentas_departamento(self, department, employee_types=()):
        """Devuelve (cuenta_deudora, cuenta_acreedora, analitica) para el
        departamento y los tipos de empleado dados ("Solo para"), con respaldo
        campo por campo en la regla."""
        self.ensure_one()
        mapping = self.env['hr.salary.rule.account.mapping']
        for employee_type in (*employee_types, False):
            lines = self.department_account_ids.filtered(lambda m: m.sv_employee_type == employee_type)
            if department:
                mapping = lines.filtered(lambda m: department in m.department_ids)[:1]
            if not mapping:
                mapping = lines.filtered(lambda m: not m.department_ids)[:1]
            if mapping:
                break
        return (
            mapping.account_debit or self.account_debit,
            mapping.account_credit or self.account_credit,
            mapping.analytic_account_id or self.analytic_account_id,
        )


class HrDepartment(models.Model):
    _inherit = 'hr.department'

    sv_unrounded_night_hours = fields.Boolean(
        string="Horas nocturnas sin redondear",
        help="Como la planilla de Producción del Odoo 14 de Biggest: el valor de las horas nocturnas "
             "no se redondea a centavos antes de calcular ISSS, AFP y renta.")


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    department_id = fields.Many2one('hr.department', string='Departamento', index=True)


class HrPayslipLine(models.Model):
    _inherit = 'hr.payslip.line'

    def _sv_get_partner_id(self, account):
        """Igual que _get_partner_id de om_hr_payroll_account, pero evalúa el
        tipo de la cuenta realmente usada (la del departamento) y no la de la
        regla, que puede estar vacía. Como el Odoo 14 de Biggest, sin registro de
        contribución la empresa es el contacto del empleado (honorarios a
        Proveedores varios)."""
        self.ensure_one()
        register_partner = self.salary_rule_id.register_id.partner_id
        if register_partner or account.account_type in ('asset_receivable', 'liability_payable'):
            return (register_partner or self.slip_id.employee_id.work_contact_id).id
        return False

    def _sv_institution_amounts(self, sign=1):
        """[(cuenta, empresa, monto con el signo de la línea)] de lo retenido para instituciones con
        cuenta contable propia, a partir de las entradas de la nómina con el mismo código."""
        self.ensure_one()
        currency = self.slip_id.company_id.currency_id
        amounts = {}
        inputs = self.slip_id.input_line_ids.filtered(
            lambda i: i.code == self.code and i.sv_attachment_id.sv_institution_id.account_id)
        for input_line in inputs:
            institution = input_line.sv_attachment_id.sv_institution_id
            key = (institution.account_id, institution.partner_id)
            # Las retenciones son descuentos: la línea es negativa y la entrada positiva
            amounts[key] = amounts.get(key, 0.0) - sign * input_line.amount
        return [(account, partner, currency.round(amount))
                for (account, partner), amount in amounts.items() if not currency.is_zero(amount)]


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _sv_account_employee_types(self):
        """Valores de "Solo para" (cuentas por departamento) que aplican a esta nómina, en orden de prioridad."""
        self.ensure_one()
        types = []
        if self.contract_id.sv_professional_services:
            types.append('professional_services')
        if self.employee_id.sv_afp_id.regime == 'ipsfa':
            types.append('ipsfa')
        return types

    def _sv_unbalanced_message(self, difference, no_account):
        """Aviso cuando el asiento de la nómina no cuadra y el diario no tiene cuenta para el ajuste:
        qué nómina es, la diferencia y las líneas que se quedaron sin cuenta."""
        self.ensure_one()
        currency = self.company_id.currency_id
        lines = []
        for line, amount in no_account:
            category = line.category_id
            # Subtotales, cálculos y aportes patronales no afectan el líquido: no descuadran
            if category.code in ('GROSS', 'SV_COMPUTATION', 'COMP') or category.parent_id.code == 'COMP':
                continue
            text = "- %s (%s): %s" % (line.name, line.code, formatLang(self.env, amount, currency_obj=currency))
            inputs = self.input_line_ids.filtered(lambda i: i.code == line.code)
            if inputs and not inputs.sv_attachment_id:
                text += _(" — entrada escrita a mano, sin préstamo ligado")
            for institution in inputs.sv_attachment_id.sv_institution_id.filtered(lambda i: not i.account_id):
                text += _(" — la institución %s no tiene cuenta contable", institution.name)
            lines.append(text)
        message = _(
            "El asiento de la nómina de %(employee)s (%(number)s) no cuadra por %(difference)s y el diario "
            "\"%(journal)s\" no tiene una cuenta por defecto para el ajuste.",
            employee=self.employee_id.name, number=self.number or self.name,
            difference=formatLang(self.env, difference, currency_obj=currency), journal=self.journal_id.name)
        if lines:
            message += "\n\n" + _("Líneas sin cuenta contable (regla, departamento o institución):") + "\n" + "\n".join(lines)
        message += "\n\n" + _(
            "Asigne la cuenta que falte (en la regla salarial, sus cuentas por departamento o la institución "
            "financiera del préstamo) y vuelva a confirmar.")
        return message

    def action_payslip_done(self):
        # No se llama a super() a propósito (igual que en BeautyCorp):
        # - om_hr_payroll_account lanza "Missing Debit Or Credit Account" si
        #   ninguna regla tiene cuentas propias, lo que bloquea las reglas que
        #   solo usan cuentas por departamento, y además arma el asiento con
        #   las cuentas de la regla.
        # - om_hr_payroll ejecuta compute_sheet() antes de pasar a 'done'. Aquí
        #   NO se recalcula: se contabiliza exactamente lo que muestra el
        #   recibo (incluido un líquido a pagar ajustado a mano). Solo se
        #   calculan las nóminas que todavía no tienen líneas.
        # Solo las que están por confirmar: "Marcar como hecho" del lote llama a este método con
        # todas sus nóminas y las ya confirmadas o canceladas no deben generar otro asiento.
        slips = self.filtered(lambda slip: slip.state in ('draft', 'verify'))
        slips.filtered(lambda slip: not slip.line_ids).compute_sheet()
        slips.write({'state': 'done'})

        for slip in slips:
            line_ids = []
            debit_sum = 0.0
            credit_sum = 0.0
            date = slip.date or slip.date_to
            currency = slip.company_id.currency_id
            department = slip.employee_id.department_id
            employee_types = slip._sv_account_employee_types()

            move_dict = {
                'narration': _('Payslip of %s') % (slip.employee_id.name),
                'ref': slip.number,
                'journal_id': slip.journal_id.id,
                'date': date,
            }

            # line_ids y no details_by_salary_rule_category: ese campo de om_hr_payroll no declara
            # dependencias y queda vacío si la nómina se calculó en la misma operación.
            sign = -1 if slip.credit_note else 1
            no_account = []  # líneas con monto que no se contabilizaron (para el aviso si no cuadra)
            for line in slip.line_ids.filtered('category_id'):
                amount = currency.round(sign * line.total)
                if currency.is_zero(amount):
                    continue

                rule = line.salary_rule_id
                common = {
                    'name': line.name,
                    'journal_id': slip.journal_id.id,
                    'date': date,
                    'tax_line_id': rule.account_tax_id.id,
                    'department_id': department.id,
                }

                # Retenciones para una institución con cuenta propia (préstamos de cada banco, FSV...):
                # lo de cada institución va a su cuenta, con la institución como empresa.
                for account, partner, inst_amount in line._sv_institution_amounts(sign):
                    vals = dict(common, analytic_distribution={},
                                partner_id=partner.id, account_id=account.id,
                                debit=inst_amount > 0.0 and inst_amount or 0.0,
                                credit=inst_amount < 0.0 and -inst_amount or 0.0)
                    line_ids.append((0, 0, vals))
                    debit_sum += vals['debit']
                    credit_sum += vals['credit']
                    amount = currency.round(amount - inst_amount)
                if currency.is_zero(amount):
                    continue

                debit_account, credit_account, analytic = rule._sv_get_cuentas_departamento(
                    department, employee_types)
                if not debit_account and not credit_account:
                    no_account.append((line, amount))
                    continue
                common['analytic_distribution'] = {analytic.id: 100} if analytic else {}

                if debit_account:
                    vals = dict(common,
                                partner_id=line._sv_get_partner_id(debit_account),
                                account_id=debit_account.id,
                                debit=amount > 0.0 and amount or 0.0,
                                credit=amount < 0.0 and -amount or 0.0)
                    line_ids.append((0, 0, vals))
                    debit_sum += vals['debit'] - vals['credit']

                if credit_account:
                    vals = dict(common,
                                partner_id=line._sv_get_partner_id(credit_account),
                                account_id=credit_account.id,
                                debit=amount < 0.0 and -amount or 0.0,
                                credit=amount > 0.0 and amount or 0.0)
                    line_ids.append((0, 0, vals))
                    credit_sum += vals['credit'] - vals['debit']

            if not line_ids:
                continue

            if currency.compare_amounts(credit_sum, debit_sum) == -1:
                acc_id = slip.journal_id.default_account_id.id
                if not acc_id:
                    raise UserError(slip._sv_unbalanced_message(debit_sum - credit_sum, no_account))
                line_ids.append((0, 0, {
                    'name': _('Adjustment Entry'),
                    'partner_id': False,
                    'account_id': acc_id,
                    'journal_id': slip.journal_id.id,
                    'date': date,
                    'debit': 0.0,
                    'credit': currency.round(debit_sum - credit_sum),
                    'department_id': department.id,
                }))
            elif currency.compare_amounts(debit_sum, credit_sum) == -1:
                acc_id = slip.journal_id.default_account_id.id
                if not acc_id:
                    raise UserError(slip._sv_unbalanced_message(credit_sum - debit_sum, no_account))
                line_ids.append((0, 0, {
                    'name': _('Adjustment Entry'),
                    'partner_id': False,
                    'account_id': acc_id,
                    'journal_id': slip.journal_id.id,
                    'date': date,
                    'debit': currency.round(credit_sum - debit_sum),
                    'credit': 0.0,
                    'department_id': department.id,
                }))

            move_dict['line_ids'] = line_ids
            move = self.env['account.move'].create(move_dict)
            slip.write({'move_id': move.id, 'date': date})
            move.action_post()

        # Retenciones con monto total que quedaron pagadas
        slips.input_line_ids.sv_attachment_id._sv_close_if_paid()
        return True


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    account_move_count = fields.Integer(
        compute='_compute_account_move_count', string='Asientos Contables')

    def _compute_account_move_count(self):
        for run in self:
            run.account_move_count = len(run.slip_ids.mapped('move_id'))

    def action_view_account_moves(self):
        """Apuntes contables del lote agrupados por departamento."""
        self.ensure_one()
        return {
            'name': _('Asientos Contables'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move.line',
            'view_mode': 'list,form',
            'domain': [('move_id', 'in', self.slip_ids.mapped('move_id').ids)],
            'context': {'group_by': 'department_id'},
        }
