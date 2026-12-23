from datetime import date

from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install', 'sv_rrhh')
class TestSvPayslip(TransactionCase):
    """Montos esperados calculados a mano con los parámetros del módulo.

    Las reglas son las del Odoo 14 de Biggest; los casos marcados "planilla real" son
    empleados de la 2.ª quincena de octubre 2026 y deben dar lo mismo que esa planilla.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('om_hr_payroll.group_hr_payroll_manager')
        cls.company = cls.env['res.company'].create({
            'name': 'Empresa SV',
            'country_id': cls.env.ref('base.sv').id,
            'currency_id': cls.env.ref('base.USD').id,
        })
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.calendar = cls.env.ref('sv_rrhh.resource_calendar_sv_44h')
        cls.journal = cls.env['account.journal'].create({
            'name': 'Sueldos', 'code': 'SUEL', 'type': 'general', 'company_id': cls.company.id,
        })
        cls.contract_type = cls.env['hr.contract.type'].search([], limit=1) or \
            cls.env['hr.contract.type'].create({'name': 'Permanente'})

    def _create_employee(self, wage, schedule_pay, start, afp='sv_rrhh.afp_confia', contract_end=False, **values):
        employee = self.env['hr.employee'].create({
            'name': 'Empleado de prueba',
            'company_id': self.company.id,
            'resource_calendar_id': self.calendar.id,
            'sv_afp_id': self.env.ref(afp).id,
            **values,
        })
        self.env['hr.contract'].create({
            'name': 'Contrato de prueba',
            'employee_id': employee.id,
            'company_id': self.company.id,
            'date_start': start,
            'date_end': contract_end,
            'wage': wage,
            'schedule_pay': schedule_pay,
            'struct_id': self.env.ref('sv_rrhh.structure_regular').id,
            'resource_calendar_id': self.calendar.id,
            'type_id': self.contract_type.id,
            'state': 'open',
        })
        return employee

    def _compute_payslip(self, employee, date_from, date_to, structure='sv_rrhh.structure_regular', inputs=None):
        payslip = self.env['hr.payslip'].create({
            'name': 'Nómina de prueba',
            'employee_id': employee.id,
            'struct_id': self.env.ref(structure).id,
            'date_from': date_from,
            'date_to': date_to,
            'journal_id': self.journal.id,
            'input_line_ids': [
                Command.create({'input_type_id': self.env.ref(xmlid).id, 'amount': amount})
                for xmlid, amount in (inputs or {}).items()
            ],
        })
        payslip.compute_sheet()
        return payslip

    def _assert_lines(self, payslip, expected):
        totals = {line.code: line.total for line in payslip.line_ids}
        for code, amount in expected.items():
            self.assertAlmostEqual(totals.get(code, 0.0), amount, places=2, msg=code)

    def test_monthly_payslip(self):
        employee = self._create_employee(1200.0, 'monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(employee, date(2025, 6, 1), date(2025, 6, 30))
        self.assertEqual(payslip.contract_id, employee.contract_id)
        self._assert_lines(payslip, {
            'BASIC': 1200.00,
            'GROSS': 1200.00,
            'SV_ISSS': -30.00,       # tope mensual de 1,000
            'SV_PENSION': -87.00,
            'SV_ISR': -97.55,        # (1083.00 - 895.24) * 20% + 60.00
            'NET': 985.45,
            'SV_ISSS_ER': 75.00,
            'SV_PENSION_ER': 105.00,
            'SV_INSAFORP': 0.0,      # en Biggest el Insaforp siempre daba 0 (regla archivada)
        })
        pension = payslip.line_ids.filtered(lambda line: line.code == 'SV_PENSION')
        self.assertEqual(pension.name, 'AFP Confía')

    def test_manual_net_amount(self):
        employee = self._create_employee(1200.0, 'monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(employee, date(2025, 6, 1), date(2025, 6, 30))
        payslip.line_ids.filtered(lambda line: line.code == 'NET').amount = 900.00
        # Solo cambia el líquido; las demás líneas quedan como se calcularon
        self._assert_lines(payslip, {'GROSS': 1200.00, 'SV_ISR': -97.55, 'NET': 900.00})
        self.assertAlmostEqual(payslip._sv_net_amount(), 900.00)
        # Al confirmar no se recalcula: se respeta el líquido ajustado
        payslip.action_payslip_done()
        self.assertEqual(payslip.state, 'done')
        self.assertAlmostEqual(payslip._sv_net_amount(), 900.00)

    def test_semi_monthly_payslip_with_inputs(self):
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1), afp='sv_rrhh.afp_crecer')
        employee.contract_id.sv_housing_allowance = 60.0
        payslip = self._compute_payslip(
            employee, date(2025, 7, 1), date(2025, 7, 15),
            inputs={'sv_rrhh.input_overtime_day': 4, 'sv_rrhh.input_fsv': 25.0},
        )
        self._assert_lines(payslip, {
            'BASIC': 400.00,
            'SV_OT_DAY': 26.67,      # 4 h * (800 / 30 / 8) * 2
            'GROSS': 426.67,
            'SV_ISSS': -12.80,
            'SV_PENSION': -30.93,
            'SV_ISR': -19.62,        # (382.94 - 275.00) * 10% + 8.83
            'SV_FSV': -25.00,
            'SV_HOUSING': 30.00,     # mitad de los viáticos del mes
            'SV_HOUSING_TAX': -3.00,  # bono renta: 10 % de los viáticos
            'NET': 365.32,
            'SV_ISSS_ER': 32.00,
            'SV_PENSION_ER': 37.33,
            'SV_INSAFORP': 0.0,
        })

    def test_partial_period_and_insaforp_exemption(self):
        self.company.sv_insaforp_applies = False
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 7, 8))
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self._assert_lines(payslip, {
            'BASIC': 213.33,         # 8 días comerciales
            'SV_INSAFORP': 0.0,
        })

    def _validated_payslip(self, employee, date_from, date_to, structure='sv_rrhh.structure_regular', inputs=None):
        payslip = self._compute_payslip(employee, date_from, date_to, structure, inputs)
        payslip.state = 'done'  # el recálculo solo toma lo ya retenido
        return payslip

    def test_isr_recalculation_june(self):
        # Se instala archivada: junio retiene con la tabla mensual como cualquier mes
        recalculation = self.env.ref('sv_rrhh.regular_rule_income_tax_recalculation')
        self.assertFalse(recalculation.active)
        employee = self._create_employee(1200.0, 'monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(employee, date(2026, 6, 1), date(2026, 6, 30))
        self.assertNotIn('SV_ISR_RECALC', payslip.line_ids.mapped('code'))
        self._assert_lines(payslip, {'SV_ISR': -97.55})
        payslip.unlink()
        recalculation.active = True

        previous = self.env['hr.payslip']
        for month in range(1, 6):
            # Comisión de 3,000 en marzo: ese mes la tabla mensual retiene al 30%
            inputs = {'sv_rrhh.input_commission': 3000.0} if month == 3 else None
            start = date(2026, month, 1)
            previous |= self._validated_payslip(employee, start, start + relativedelta(day=31), inputs=inputs)
        self.assertNotIn('SV_ISR_RECALC', previous.line_ids.mapped('code'))
        # 4 * 97.55 + (3,865.50 - 2,038.10) * 30% + 288.57
        self.assertAlmostEqual(sum(previous.line_ids.filtered(lambda l: l.code == 'SV_ISR').mapped('total')), -1226.99)

        # Renta de enero a junio: 5 * 1,083.00 + 3,865.50 = 9,280.50
        # (9,280.50 - 5,371.44) * 20% + 360.00 = 1,141.81: ya se retuvo de más, junio no retiene
        payslip = self._compute_payslip(employee, date(2026, 6, 1), date(2026, 6, 30))
        self.assertNotIn('SV_ISR', payslip.line_ids.mapped('code'))
        self.assertEqual(payslip.line_ids.filtered(lambda l: l.code == 'SV_ISR_RECALC').name, 'ISR (recálculo de junio)')
        self._assert_lines(payslip, {'SV_ISR_RECALC': 0.0, 'NET': 1083.00})  # sin ISR

        # Ingresa en junio con la constancia de retención del patrono anterior
        newcomer = self._create_employee(600.0, 'monthly', date(2026, 6, 1))
        payslip = self._compute_payslip(newcomer, date(2026, 6, 1), date(2026, 6, 30), inputs={
            'sv_rrhh.input_isr_prior_income': 3600.0,
            'sv_rrhh.input_isr_prior_tax': 50.0,
        })
        # 3,600.00 + 538.50 = 4,138.50 <= 4,550: deducción fija de 800 -> 3,338.50
        # (3,338.50 - 3,300.00) * 10% + 106.20 = 110.05 - 50.00 retenido
        self._assert_lines(payslip, {'SV_ISR_RECALC': -60.05})

    def test_isr_recalculation_december(self):
        self.env.ref('sv_rrhh.regular_rule_income_tax_recalculation').active = True
        employee = self._create_employee(3000.0, 'semi-monthly', date(2020, 1, 1))
        first_half = self._validated_payslip(employee, date(2026, 12, 1), date(2026, 12, 15))
        self._assert_lines(first_half, {'SV_ISR': -251.44})  # (1,376.25 - 1,019.05) * 30% + 144.28
        aguinaldo = self._validated_payslip(
            employee, date(2026, 12, 1), date(2026, 12, 12), 'sv_rrhh.structure_aguinaldo')
        # 400 sobre el exento de 1,500: la planilla de aguinaldo ya retiene el 10 % (40.00)
        self._assert_lines(aguinaldo, {'BASIC': 1900.00, 'SV_AGUINALDO_ISR': -40.00, 'NET': 1860.00})

        # Enero a noviembre se procesó fuera de Odoo: 22 quincenas iguales a la del 1 al 15
        payslip = self._compute_payslip(employee, date(2026, 12, 16), date(2026, 12, 31), inputs={
            'sv_rrhh.input_isr_prior_income': 30277.50,
            'sv_rrhh.input_isr_prior_tax': 5531.68,
        })
        # Renta del año: 30,277.50 + 2 * 1,376.25 + 400.00 = 33,430.00
        # (33,430.00 - 24,457.14) * 30% + 3,462.86 = 6,154.72 - (5,531.68 + 251.44 + 40.00) retenido
        self._assert_lines(payslip, {'SV_ISR': 0.0, 'SV_ISR_RECALC': -331.60})

        run = self.env['hr.payslip.run'].create({
            'name': 'Diciembre 2026', 'date_start': date(2026, 12, 16), 'date_end': date(2026, 12, 31),
        })
        payslip.payslip_run_id = run
        totals = run._sv_planilla_data('semi-monthly')['totals']
        self.assertAlmostEqual(totals['isr'], 331.60)
        self.assertAlmostEqual(totals['other_deduction'], 0.0)

    def test_isr_year_to_date_refund(self):
        """Un reembolso (nota de crédito) resta lo que devuelve de la renta acumulada."""
        employee = self._create_employee(1200.0, 'monthly', date(2025, 1, 1))
        january = self._validated_payslip(employee, date(2026, 1, 1), date(2026, 1, 31))
        refund = january.copy({'credit_note': True, 'name': 'Reembolso'})
        refund.compute_sheet()
        refund.state = 'done'
        june = self._compute_payslip(employee, date(2026, 6, 1), date(2026, 6, 30))
        self.assertEqual(june._sv_isr_year_to_date(), (0.0, 0.0))

    def test_aguinaldo(self):
        senior = self._create_employee(900.0, 'monthly', date(2020, 1, 1))
        payslip = self._compute_payslip(senior, date(2025, 12, 1), date(2025, 12, 12), 'sv_rrhh.structure_aguinaldo')
        self._assert_lines(payslip, {'BASIC': 570.00, 'NET': 570.00})  # 19 días
        run = self.env['hr.payslip.run'].create({'name': 'Aguinaldo', 'date_start': date(2025, 12, 1), 'date_end': date(2025, 12, 12)})
        payslip.payslip_run_id = run
        self.assertEqual(run._sv_default_layout(), 'aguinaldo')
        self.assertEqual(run._sv_planilla_data()['totals']['aguinaldo_days'], 19)
        # Los días de aguinaldo se muestran por empleado pero no se suman en subtotales
        self.assertEqual(run._sv_planilla_cell(19.0, 'count'), '19')
        self.assertEqual(run._sv_planilla_cell(19.0, 'count', total=True), '')

        junior = self._create_employee(900.0, 'monthly', date(2025, 7, 1))
        payslip = self._compute_payslip(junior, date(2025, 12, 1), date(2025, 12, 12), 'sv_rrhh.structure_aguinaldo')
        self._assert_lines(payslip, {'BASIC': 203.42})  # 15 * 165 / 365 = 6.7808 días, sin redondear

        # Biggest: los viáticos (menos su bono renta) entran en la base; el complemento se ingresa;
        # renta del 10 % sobre lo que pase de $1,500
        manager = self._create_employee(2000.0, 'semi-monthly', date(2020, 1, 1))
        manager.contract_id.sv_housing_allowance = 200.0
        payslip = self._compute_payslip(manager, date(2025, 12, 1), date(2025, 12, 12), 'sv_rrhh.structure_aguinaldo',
                                        inputs={'sv_rrhh.input_aguinaldo_bonus': 300.0})
        self._assert_lines(payslip, {
            'BASIC': 1380.67,                # (2,000 + 200 - 20) / 30 * 19
            'SV_AGUINALDO_BONUS': 300.00,
            'GROSS': 1680.67,
            'SV_AGUINALDO_ISR': -18.07,      # (1,680.67 - 1,500) * 10%
            'NET': 1662.60,
        })

    def test_severance(self):
        """Liquidación de Biggest (estructura "Indemnizacion" del Odoo 14), sin neto."""
        employee = self._create_employee(1000.0, 'monthly', date(2020, 1, 1))
        employee.departure_date = date(2025, 6, 30)
        self.env['sv.salary.attachment'].create({
            'employee_id': employee.id, 'input_type_id': self.env.ref('sv_rrhh.input_personal_loan').id,
            'monthly_amount': 50.0, 'total_amount': 500.0, 'date_start': date(2025, 1, 1)})
        payslip = self._compute_payslip(employee, date(2025, 6, 1), date(2025, 6, 30), 'sv_rrhh.structure_severance',
                                        inputs={'sv_rrhh.input_severance_aguinaldo_days': 200})
        self._assert_lines(payslip, {
            'SV_SEV_SERVICE_DAYS': 2007,       # 1/1/2020 a 30/6/2025
            'SV_SEV_VACATION_DAYS': 182,       # 2,007 - 5 * 365
            'SV_SEV_AGUINALDO_DAYS': 200,      # se ingresan a mano
            'SV_SEV_LOAN': -500.00,            # saldo del préstamo a empleados
            'SV_SEV_FULL_VACATION': 0.0,
            'SV_SEV_PROP_VACATION': 324.11,    # 1,000 / 2 * 1.3 / 365 * 182
            'SV_SEV_PROP_AGUINALDO': 347.03,   # 3 años o más: 1,000 / 30 * 19 / 365 * 200
            'SV_SEV_SENIORITY': 5498.63,       # 1,000 * 1 / 365 * 2,007
        })
        self.assertNotIn('NET', payslip.line_ids.mapped('code'))  # Biggest no tenía neto
        self.assertAlmostEqual(payslip._sv_settlement_total(), 5669.77)

        # Porcentaje del lote (renuncia: medio salario por año)
        run = self.env['hr.payslip.run'].create({
            'name': 'Indemnización', 'date_start': date(2025, 6, 1), 'date_end': date(2025, 6, 30),
            'sv_struct_id': self.env.ref('sv_rrhh.structure_severance').id, 'sv_severance_rate': 0.5})
        self.assertTrue(run.sv_is_severance)
        payslip.payslip_run_id = run
        payslip.compute_sheet()
        self._assert_lines(payslip, {'SV_SEV_SENIORITY': 2749.32})

    def test_severance_minimum_and_paid_vacation(self):
        """Mínimo de $182.50 en la antigüedad; sin vacación proporcional si ya se pagó adelantada."""
        employee = self._create_employee(1000.0, 'monthly', date(2025, 6, 1), sv_vacation_paid_in_advance=True)
        employee.departure_date = date(2025, 6, 30)
        payslip = self._compute_payslip(employee, date(2025, 6, 1), date(2025, 6, 30), 'sv_rrhh.structure_severance')
        self._assert_lines(payslip, {
            'SV_SEV_SERVICE_DAYS': 29,
            'SV_SEV_VACATION_DAYS': 0,
            'SV_SEV_PROP_VACATION': 0.0,
            'SV_SEV_SENIORITY': 182.50,        # 1,000 / 365 * 29 = 79.45, mínimo 182.50
        })

    def test_quincena25(self):
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(employee, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        self._assert_lines(payslip, {'SV_Q25_PERCENT': 1.0, 'BASIC': 400.00, 'NET': 400.00})

        # Menos de un año: medio salario * días / 365 (198 días = 0.54)
        newcomer = self._create_employee(800.0, 'semi-monthly', date(2025, 7, 1))
        payslip = self._compute_payslip(newcomer, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        self._assert_lines(payslip, {'SV_Q25_PERCENT': 0.54, 'BASIC': 216.00})

        # Gana más del tope de $1,500: no le corresponde
        high_earner = self._create_employee(1600.0, 'semi-monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(high_earner, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        self._assert_lines(payslip, {'BASIC': 0.0, 'NET': 0.0})

        # Justo en el tope sí la recibe
        at_cap = self._create_employee(1500.0, 'semi-monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(at_cap, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        self._assert_lines(payslip, {'BASIC': 750.00})

        # "Otorgar Quincena 25 completa": sin tope salarial ni proporción
        high_earner.sv_q25_full = True
        newcomer.sv_q25_full = True
        payslip = self._compute_payslip(high_earner, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        self._assert_lines(payslip, {'BASIC': 800.00})
        payslip = self._compute_payslip(newcomer, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        self._assert_lines(payslip, {'BASIC': 400.00})

    def test_reports(self):
        biweekly = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1), sv_dui='012345678')
        monthly = self._create_employee(1200.0, 'monthly', date(2025, 1, 1), afp='sv_rrhh.afp_crecer')
        payslip_run = self.env['hr.payslip.run'].create({
            'name': 'Julio 2025',
            'date_start': date(2025, 7, 1),
            'date_end': date(2025, 7, 31),
        })
        payslip = self._compute_payslip(biweekly, date(2025, 7, 1), date(2025, 7, 15),
                                        inputs={'sv_rrhh.input_commission': 25.0, 'sv_rrhh.input_pgr': 10.0})
        monthly_payslip = self._compute_payslip(monthly, date(2025, 7, 1), date(2025, 7, 31))
        (payslip | monthly_payslip).payslip_run_id = payslip_run
        self.assertEqual(
            (payslip_run.sv_has_semi_monthly, payslip_run.sv_has_monthly,
             payslip_run.sv_has_quincena25, payslip_run.sv_has_aguinaldo),
            (True, True, False, False))

        # Cada formato toma solo sus nóminas y sus totales cuadran con el neto
        for layout, slip in [('semi-monthly', payslip), ('monthly', monthly_payslip)]:
            data = payslip_run._sv_planilla_data(layout)
            totals = data['totals']
            self.assertEqual(len(data['departments'][0]['rows']), 1, layout)
            self.assertAlmostEqual(totals['net'], slip._sv_net_amount(), places=2, msg=layout)
            self.assertAlmostEqual(totals['earned'] - totals['deductions'], totals['net'], places=2, msg=layout)
            self.assertTrue(payslip_run._sv_planilla_xlsx(layout).startswith(b'PK'))

        # Formato de Biggest: Procuraduría va en "Descuentos préstamos" y las comisiones en su columna;
        # "Otros ingresos" solo aparece si algo no tiene columna propia
        biweekly_data = payslip_run._sv_planilla_data('semi-monthly')
        self.assertAlmostEqual(biweekly_data['totals']['loans'], 10.0)
        self.assertAlmostEqual(biweekly_data['totals']['commission'], 25.0)
        self.assertAlmostEqual(biweekly_data['totals']['other_deduction'], 0.0)
        self.assertNotIn('other_income', [key for key, _label, _kind in biweekly_data['columns']])
        monthly_data = payslip_run._sv_planilla_data('monthly')
        self.assertNotIn('other_income', [key for key, _label, _kind in monthly_data['columns']])
        self.assertEqual(biweekly_data['period'], 'Primera quincena del mes de Julio del año 2025')
        self.assertEqual(monthly_data['period'], 'Mes de Julio del año 2025')
        self.assertEqual(biweekly_data['heading'], 'JULIO 2025')
        self.assertFalse(biweekly_data['applied'])
        row = biweekly_data['departments'][0]['rows'][0]
        self.assertEqual(payslip_run._sv_planilla_cell(row['values']['isss'], 'deduction'), '$-12.75')
        self.assertEqual(payslip_run._sv_planilla_cell(row['values']['days'], 'days'), '15.00')
        self.assertEqual(payslip_run._sv_planilla_cell(row['values']['days'], 'days', total=True), '')
        self.assertEqual(payslip_run._sv_planilla_cell(0.0, 'deduction'), '$0.00')

        with self.assertRaises(UserError):
            payslip_run._sv_planilla_data('quincena25')

        q25_run = self.env['hr.payslip.run'].create({
            'name': 'Quincena 25', 'date_start': date(2026, 1, 1), 'date_end': date(2026, 1, 15),
        })
        q25 = self._compute_payslip(biweekly, date(2026, 1, 1), date(2026, 1, 15), 'sv_rrhh.structure_quincena25')
        q25.payslip_run_id = q25_run
        self.assertEqual(q25_run._sv_default_layout(), 'quincena25')
        q25_totals = q25_run._sv_planilla_data()['totals']
        self.assertEqual(q25_totals['q25_percent'], 1.0)
        self.assertAlmostEqual(q25_totals['net'], 400.0)  # medio salario con más de un año

        certificate = biweekly._sv_salary_certificate_values()
        self.assertAlmostEqual(certificate['isss'], 24.00)  # mes completo aunque pague quincenal

        severance = self._compute_payslip(monthly, date(2025, 7, 1), date(2025, 7, 31), 'sv_rrhh.structure_severance')
        for report_ref, records in [
            ('sv_rrhh.action_report_payslip_receipt', payslip),
            ('sv_rrhh.action_report_payslip_settlement', severance),
            ('sv_rrhh.action_report_planilla_semi_monthly', payslip_run),
            ('sv_rrhh.action_report_planilla_monthly', payslip_run),
            ('sv_rrhh.action_report_planilla_quincena25', q25_run),
            ('sv_rrhh.action_report_salary_certificate', biweekly),
            ('sv_rrhh.action_report_employment_certificate', biweekly),
        ]:
            html, _report_type = self.env['ir.actions.report']._render_qweb_html(report_ref, records.ids)
            self.assertTrue(html, report_ref)

    def test_payroll_analysis_report(self):
        """Análisis de nóminas: una fila por línea, con departamento y lote; vive en Nómina → Reportes."""
        department = self.env['hr.department'].create({'name': 'Cocina', 'company_id': self.company.id})
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1), department_id=department.id)
        run = self.env['hr.payslip.run'].create({
            'name': 'Julio 2025', 'date_start': date(2025, 7, 1), 'date_end': date(2025, 7, 15),
        })
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        payslip.payslip_run_id = run
        self.env.flush_all()  # la vista SQL lee lo que ya está en la base
        Analysis = self.env['sv.payroll.analysis.report']
        rows = Analysis.search([('payslip_id', '=', payslip.id)])
        self.assertEqual(len(rows), len(payslip.line_ids))
        self.assertEqual(rows.department_id, department)
        self.assertEqual(rows.payslip_run_id, run)
        net = Analysis.read_group([('payslip_run_id', '=', run.id), ('salary_rule_id.code', '=', 'NET')],
                                  ['amount:sum'], ['department_id'])
        self.assertAlmostEqual(net[0]['amount'], payslip.line_ids.filtered(lambda l: l.code == 'NET').total, places=2)

        root = self.env.ref('om_hr_payroll.menu_hr_payroll_root')
        reports = self.env.ref('sv_rrhh.menu_sv_payroll_reports')
        self.assertEqual(reports.parent_id, root)
        self.assertEqual(self.env.ref('sv_rrhh.menu_sv_payroll_analysis_report').parent_id, reports)
        self.assertEqual(self.env.ref('sv_rrhh.sv_menu_ausencias_reporte_wizard').parent_id, reports)
        # Los préstamos van en la ficha del empleado (como en el Odoo 14), sin menú "Retenciones"
        self.assertFalse(self.env.ref('sv_rrhh.menu_sv_salary_attachments', raise_if_not_found=False))
        self.assertLess(self.env.ref('sv_rrhh.menu_sv_planilla_mensual').sequence, reports.sequence)
        self.assertLess(reports.sequence, self.env.ref('om_hr_payroll.menu_hr_payroll_configuration').sequence)

    def test_planilla_mensual(self):
        """Planilla Mensual: suma por empleado los lotes del mes (borradores incluidos) con los ajustes
        y observaciones de "Agregar Observacion" del Odoo 14, y saca el archivo del ISSS."""
        self.company.sv_isss_employer_number = '701740908'
        # Salario de quincenas + vacación anticipada: lo que pasa del sueldo va a pago adicional
        cook = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1), sv_apply_night_hours=True,
                                     sv_isss_number='012345678', sv_isss_workplace='1')
        cook.name = 'Ana Cocinera'
        q1 = self._validated_payslip(cook, date(2026, 10, 1), date(2026, 10, 15))
        q2 = self._validated_payslip(cook, date(2026, 10, 16), date(2026, 10, 31),
                                     inputs={'sv_rrhh.input_night_shift': 68})
        vacation = self._compute_payslip(cook, date(2026, 10, 16), date(2026, 10, 31), 'sv_rrhh.structure_vacation',
                                         inputs={'sv_rrhh.input_vacation_days': 15})  # queda en borrador
        # IPSFA con incapacidad: los días de incapacidad no cuentan como trabajados
        guard = self._create_employee(500.0, 'semi-monthly', date(2025, 1, 1), afp='sv_rrhh.afp_ipsfa',
                                      sv_isss_number='087654321', sv_isss_workplace='001')
        guard.name = 'Beto Vigilante'
        guard_q1 = self._validated_payslip(guard, date(2026, 10, 1), date(2026, 10, 15))
        sick = self._compute_payslip(guard, date(2026, 10, 16), date(2026, 10, 31), 'sv_rrhh.structure_sick_leave',
                                     inputs={'sv_rrhh.input_sick_days': 6})
        sick.sv_isss_observation = '06'
        # Las nóminas canceladas no entran
        other = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1))
        cancelled = self._compute_payslip(other, date(2026, 10, 1), date(2026, 10, 15))
        cancelled.action_payslip_cancel()

        regular_run = self.env['hr.payslip.run'].create({
            'name': 'Octubre', 'date_start': date(2026, 10, 1), 'date_end': date(2026, 10, 31)})
        special_run = self.env['hr.payslip.run'].create({
            'name': 'Vacaciones e incapacidades', 'date_start': date(2026, 10, 16), 'date_end': date(2026, 10, 31)})
        (q1 | q2 | guard_q1 | cancelled).payslip_run_id = regular_run
        (vacation | sick).payslip_run_id = special_run
        planilla = self.env['sv.planilla.mensual'].create({
            'name': 'Planilla de retenciones octubre 2026', 'fecha': date(2026, 10, 31),
            'payslip_run_ids': [Command.set((regular_run | special_run).ids)],
        })
        planilla.action_procesar()
        self.assertEqual(planilla.linea_ids.empleado_id, cook | guard)

        def total(slips, code):
            return sum(slips.line_ids.filtered(lambda line: line.code == code).mapped('total'))

        cook_line = planilla.linea_ids.filtered(lambda line: line.empleado_id == cook)
        cook_slips = q1 | q2 | vacation
        self.assertAlmostEqual(total(cook_slips, 'BASIC'), 645.00)
        self.assertAlmostEqual(cook_line.salario, 430.00)  # tope: sueldo del contrato
        self.assertAlmostEqual(cook_line.pago_adicional, 215.00 + total(q2, 'SV_NIGHT_SHIFT'))
        self.assertAlmostEqual(cook_line.monto_vacacion, 64.50)  # = (430 / 2) × 30 %, no pasa el tope
        self.assertAlmostEqual(cook_line.isss, total(cook_slips, 'SV_ISSS'))
        self.assertAlmostEqual(cook_line.afp_patronal, total(cook_slips, 'SV_PENSION_ER'))
        self.assertEqual((cook_line.dias_trabajados, cook_line.dias_vacacion, cook_line.horas),
                         (31, 15, 8))  # 30 días en un mes de 31 -> 31
        self.assertEqual((cook_line.tipo_planilla, cook_line.ob1, cook_line.ob2), ('BAS', '10', '00'))

        guard_line = planilla.linea_ids.filtered(lambda line: line.empleado_id == guard)
        self.assertAlmostEqual(guard_line.salario, 250.00 + 75.00)  # quincena + 6 días al 75 %
        self.assertEqual(guard_line.dias_trabajados, 15)
        self.assertEqual((guard_line.tipo_planilla, guard_line.comentario, guard_line.ob1, guard_line.ob2),
                         ('IPS', '06', '06', '13'))

        # Reprocesar no duplica
        planilla.action_procesar()
        self.assertEqual(len(planilla.linea_ids), 2)
        cook_line = planilla.linea_ids.filtered(lambda line: line.empleado_id == cook)

        rows = planilla._sv_isss_file_lines()
        self.assertEqual([len(row) for row in rows], [104, 104])
        self.assertEqual(rows[0], '701740908' '202610' '001' '012345678' + 'Ana Cocinera'.ljust(40)
                         + '000043000' + ('%.2f' % cook_line.pago_adicional).replace('.', '').zfill(9)
                         + '000006450' '31' '08' '15' '10' '00')
        content, _report_type = self.env['ir.actions.report']._render_qweb_text(
            'sv_rrhh.action_report_planilla_mensual_isss', planilla.ids)
        self.assertEqual(content.decode(), ''.join(f'{row}\r\n' for row in rows))

        guard.sv_isss_workplace = False
        with self.assertRaises(UserError):
            planilla._sv_isss_file_lines()

    def test_payslip_receipt_biggest_format(self):
        """Recibo con el formato de Biggest: una sola tabla de conceptos con su categoría."""
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1), afp='sv_rrhh.afp_crecer')
        employee.contract_id.sv_housing_allowance = 60.0
        payslip = self._compute_payslip(
            employee, date(2026, 10, 16), date(2026, 10, 31),
            inputs={'sv_rrhh.input_overtime_day': 4, 'sv_rrhh.input_fsv': 25.0},
        )
        receipt = payslip._sv_receipt_values()
        self.assertEqual(receipt['title'], 'PLANILLA 2ª QUINCENA OCTUBRE 2026')
        self.assertEqual(receipt['days'], 15.0)
        self.assertEqual(receipt['wage_label'], 'Sueldo quincenal:')
        self.assertAlmostEqual(receipt['wage'], 400.0)
        categories = {row['name']: row['category'] for row in receipt['rows']}
        # Sin 1.ª quincena registrada la renta del mes (tabla mensual) es 0 y no se muestra
        self.assertEqual(categories, {
            'Salario básico': 'Sueldo', 'Horas extras': 'Horas', 'ISSS laboral': 'ISSS', 'AFP Crecer': 'AFP',
            'Fondo Social para la Vivienda': 'Bancos', 'Viáticos': 'Viáticos', 'Bono renta': 'BonoRenta',
        })
        self.assertTrue(all(row['income'] or row['deduction'] for row in receipt['rows']))
        self.assertAlmostEqual(receipt['total_income'] - receipt['total_deduction'], receipt['net'], places=2)
        self.assertEqual(payslip._sv_receipt_money(1234.5), '$1,234.50')

        run = self.env['hr.payslip.run'].create({
            'name': 'Planilla', 'date_start': date(2026, 10, 16), 'date_end': date(2026, 10, 31)})
        payslip.payslip_run_id = run
        action = run.action_sv_print_receipts()
        self.assertEqual(action['report_name'], 'sv_rrhh.report_payslip_receipt')
        self.assertEqual(action['context']['active_ids'], payslip.ids)
        html, _report_type = self.env['ir.actions.report']._render_qweb_html(
            'sv_rrhh.action_report_payslip_receipt', payslip.ids)
        self.assertIn(b'DATOS DEL COLABORADOR', html)
        self.assertIn(b'PLANILLA 2\xc2\xaa QUINCENA OCTUBRE 2026', html)

    def _approved_leave(self, employee, leave_type, date_from, date_to):
        leave = self.env['hr.leave'].create({
            'employee_id': employee.id,
            'holiday_status_id': self.env.ref(leave_type).id,
            'request_date_from': date_from,
            'request_date_to': date_to,
        })
        leave.action_approve()
        self.assertEqual(leave.state, 'validate')
        return leave

    def test_leaves(self):
        employee = self._create_employee(900.0, 'semi-monthly', date(2025, 1, 1))
        # Lunes 7 y martes 8 de julio de 2025: permiso sin goce (se descuenta)
        self._approved_leave(employee, 'sv_rrhh.leave_type_unpaid', date(2025, 7, 7), date(2025, 7, 8))
        # Jueves 10 de julio: incapacidad ISSS de un día, dentro de los días que paga el patrono
        self._approved_leave(employee, 'sv_rrhh.leave_type_sick_isss', date(2025, 7, 10), date(2025, 7, 10))
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self.assertAlmostEqual(payslip._sv_paid_days(), 13.0)
        self._assert_lines(payslip, {'BASIC': 390.00})  # 900 / 30 * 13
        # Los días trabajados del recibo muestran la ausencia con el código del tipo
        self.assertIn('SV_UNPAID', payslip.worked_days_line_ids.mapped('code'))

    def test_leave_approved_after_payslip_creation(self):
        """La ausencia aprobada después de crear la nómina se toma al recalcular."""
        employee = self._create_employee(900.0, 'semi-monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self._assert_lines(payslip, {'BASIC': 450.00})
        self._approved_leave(employee, 'sv_rrhh.leave_type_unpaid', date(2025, 7, 7), date(2025, 7, 7))
        payslip.compute_sheet()
        self._assert_lines(payslip, {'BASIC': 420.00})

    def test_vacation_leave_pays_premium(self):
        employee = self._create_employee(900.0, 'semi-monthly', date(2020, 1, 1))
        allocation = self.env['hr.leave.allocation'].create({
            'name': 'Vacaciones 2025',
            'employee_id': employee.id,
            'holiday_status_id': self.env.ref('sv_rrhh.leave_type_vacation').id,
            'number_of_days': 15,
            'date_from': date(2025, 1, 1),
        })
        allocation.action_approve()
        leave = self._approved_leave(employee, 'sv_rrhh.leave_type_vacation', date(2025, 7, 7), date(2025, 7, 21))
        self.assertEqual(leave.number_of_days, 15)  # días calendario, no hábiles
        # Planilla de vacaciones (pago anticipado): los 15 días de la ausencia más el 30 %
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15), 'sv_rrhh.structure_vacation')
        self._assert_lines(payslip, {
            'BASIC': 450.00,
            'SV_VACATION': 135.00,  # 900 / 30 * 15 * 30%
        })
        # La planilla ordinaria no paga recargo; la segunda quincena no repite la vacación
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self._assert_lines(payslip, {'BASIC': 450.00, 'SV_VACATION': 0.0})
        payslip = self._compute_payslip(employee, date(2025, 7, 16), date(2025, 7, 31), 'sv_rrhh.structure_vacation')
        self._assert_lines(payslip, {'BASIC': 0.0, 'SV_VACATION': 0.0})

    def test_isss_subsidy_leaves(self):
        employee = self._create_employee(900.0, 'semi-monthly', date(2020, 1, 1))
        # 7 días de incapacidad: 3 los paga la empresa, 4 el ISSS
        self._approved_leave(employee, 'sv_rrhh.leave_type_sick_isss', date(2025, 7, 1), date(2025, 7, 7))
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self.assertEqual(payslip._sv_paid_days(), 11)
        self._assert_lines(payslip, {'BASIC': 330.00})

        # Maternidad que cubre toda la quincena: la empresa no paga salario
        mother = self._create_employee(900.0, 'semi-monthly', date(2020, 1, 1))
        self._approved_leave(mother, 'sv_rrhh.leave_type_maternity', date(2025, 7, 1), date(2025, 10, 20))
        payslip = self._compute_payslip(mother, date(2025, 7, 16), date(2025, 7, 31))
        self.assertEqual(payslip._sv_paid_days(), 0)

    def test_leave_configuration(self):
        self.assertFalse(self.env.ref('hr_holidays.holiday_status_unpaid').active)
        self.assertFalse(self.env.ref('hr_holidays.holiday_status_cl').active)
        holidays = self.env['resource.calendar.leaves'].search([('name', '=', 'Día de la Independencia')])
        self.assertEqual(len(holidays), 2)  # 2026 y 2027
        self.assertEqual(self.env.ref('sv_rrhh.leave_type_unpaid').sv_categoria, 'falta')

    def test_vacation_allocation_cron(self):
        today = date.today()
        employee = self._create_employee(800.0, 'monthly', today.replace(year=today.year - 2))
        Allocation = self.env['hr.leave.allocation']
        Allocation._sv_cron_vacation_allocations()
        Allocation._sv_cron_vacation_allocations()  # no duplica
        allocations = Allocation.search([('employee_id', '=', employee.id)])
        self.assertEqual(len(allocations), 1)
        self.assertEqual(allocations.number_of_days, 15)
        self.assertEqual(allocations.state, 'validate')

    def test_salary_attachment(self):
        """La retención se descuenta en cada nómina ordinaria hasta completar el monto total."""
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1))
        attachment = self.env['sv.salary.attachment'].create({
            'employee_id': employee.id,
            'input_type_id': self.env.ref('sv_rrhh.input_bank_loan').id,
            'sv_institution_id': self.env.ref('sv_rrhh.financial_institution_agricola').id,
            'monthly_amount': 30.0,
            'amount_second_half': 30.0,
            'total_amount': 50.0,
            'date_start': date(2025, 7, 1),
        })
        first = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self._assert_lines(first, {'SV_BANK_LOAN': -30.0})
        loan_line = first.line_ids.filtered(lambda line: line.code == 'SV_BANK_LOAN')
        self.assertEqual(loan_line.name, 'Banco Agrícola')
        first.compute_sheet()  # recalcular no duplica la retención
        self._assert_lines(first, {'SV_BANK_LOAN': -30.0})
        first.action_payslip_done()
        self.assertEqual(attachment.paid_amount, 30.0)
        self.assertEqual(attachment.state, 'open')

        second = self._compute_payslip(employee, date(2025, 7, 16), date(2025, 7, 31))
        self._assert_lines(second, {'SV_BANK_LOAN': -20.0})  # solo el saldo
        second.action_payslip_done()
        self.assertEqual(attachment.state, 'close')

        third = self._compute_payslip(employee, date(2025, 8, 1), date(2025, 8, 15))
        self._assert_lines(third, {'SV_BANK_LOAN': 0.0})

        # El aguinaldo no lleva retenciones
        aguinaldo = self._compute_payslip(employee, date(2025, 12, 1), date(2025, 12, 12), 'sv_rrhh.structure_aguinaldo')
        self.assertFalse(aguinaldo.input_line_ids)

    def test_employee_loans_like_odoo14(self):
        """Préstamos en la ficha del empleado como "Prestamos" del Odoo 14: solo institución, Quincena 1,
        Quincena 2, fecha de terminación y monto total; el tipo sale de la institución y el saldo es automático."""
        institutions = self.env['sv.financial.institution'].search([])
        self.assertGreaterEqual(len(institutions), 19)
        self.assertTrue(all(institutions.mapped('input_type_id')))
        optica = self.env.ref('sv_rrhh.financial_institution_optica')
        fsv = self.env.ref('sv_rrhh.financial_institution_fsv')
        self.assertEqual(optica.input_type_id, self.env.ref('sv_rrhh.input_other_deduction'))

        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1))
        # Lo mismo que captura la lista de la pestaña Préstamos: sin tipo ni fecha de inicio
        employee.sv_salary_attachment_ids = [
            Command.create({'sv_institution_id': optica.id, 'monthly_amount': 10.0,  # Quincena 2 en cero
                            'total_amount': 15.0, 'date_start': date(2025, 7, 1)}),
            Command.create({'sv_institution_id': fsv.id, 'monthly_amount': 20.0, 'amount_second_half': 25.0,
                            'date_end': date(2025, 8, 10), 'date_start': date(2025, 7, 1)}),
        ]
        optica_loan, fsv_loan = employee.sv_salary_attachment_ids.sorted('id')
        self.assertEqual(optica_loan.input_type_id, self.env.ref('sv_rrhh.input_other_deduction'))
        self.assertEqual(fsv_loan.input_type_id, self.env.ref('sv_rrhh.input_fsv'))

        first = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        self._assert_lines(first, {'SV_OTHER_DED': -10.0, 'SV_FSV': -20.0})
        first.action_payslip_done()
        self.assertEqual(optica_loan.remaining_amount, 5.0)  # saldo automático

        second = self._compute_payslip(employee, date(2025, 7, 16), date(2025, 7, 31))
        self._assert_lines(second, {'SV_OTHER_DED': 0.0, 'SV_FSV': -25.0})

        third = self._compute_payslip(employee, date(2025, 8, 1), date(2025, 8, 15))
        self._assert_lines(third, {'SV_OTHER_DED': -5.0, 'SV_FSV': -20.0})  # solo el saldo
        third.action_payslip_done()
        self.assertEqual(optica_loan.state, 'close')
        # Pasada la fecha de terminación el FSV ya no se descuenta
        fourth = self._compute_payslip(employee, date(2025, 8, 16), date(2025, 8, 31))
        self.assertNotIn('SV_FSV', fourth.line_ids.mapped('code'))

        with self.assertRaises(ValidationError):
            self.env['sv.salary.attachment'].create({
                'employee_id': employee.id, 'sv_institution_id': fsv.id, 'monthly_amount': -1.0})
        # Cuotas en cero (como en el Odoo 14): se guarda y no agrega línea a la nómina
        self.env['sv.salary.attachment'].create({
            'employee_id': employee.id, 'sv_institution_id': fsv.id,
            'monthly_amount': 0.0, 'amount_second_half': 0.0, 'date_start': date(2025, 8, 1)})
        fifth = self._compute_payslip(employee, date(2025, 9, 1), date(2025, 9, 15))
        self.assertNotIn('SV_FSV', fifth.line_ids.mapped('code'))

    def test_payslip_form_with_attachment(self):
        """Nómina creada desde el formulario: la retención se descuenta una sola vez y las
        entradas manuales toman el contrato de la nómina."""
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1))
        self.env['sv.salary.attachment'].create({
            'employee_id': employee.id,
            'input_type_id': self.env.ref('sv_rrhh.input_fsv').id,
            'monthly_amount': 25.0,
            'date_start': date(2025, 1, 1),
        })
        with Form(self.env['hr.payslip']) as payslip_form:
            payslip_form.employee_id = employee
            payslip_form.date_from = date(2025, 7, 1)
            payslip_form.date_to = date(2025, 7, 15)
            payslip_form.journal_id = self.journal
            with payslip_form.input_line_ids.new() as line:
                line.input_type_id = self.env.ref('sv_rrhh.input_overtime_day')
                line.amount = 4
        payslip = payslip_form.save()
        self.assertTrue(payslip.input_line_ids.filtered(lambda line: line.code == 'SV_FSV').sv_attachment_id)
        self.assertEqual(payslip.input_line_ids.contract_id, employee.contract_id)
        payslip.compute_sheet()
        self._assert_lines(payslip, {'SV_FSV': -25.0, 'SV_OT_DAY': 26.67})

    def test_generate_payslips_from_run(self):
        """El período con estructura genera esas nóminas (aguinaldo) en lugar de la planilla ordinaria."""
        employee = self._create_employee(900.0, 'monthly', date(2020, 1, 1))
        run = self.env['hr.payslip.run'].create({
            'name': 'Aguinaldo 2025', 'date_start': date(2025, 12, 1), 'date_end': date(2025, 12, 12),
            'sv_struct_id': self.env.ref('sv_rrhh.structure_aguinaldo').id,
        })
        wizard = self.env['hr.payslip.employees'].with_context(active_id=run.id).create({
            'employee_ids': [Command.set(employee.ids)],
        })
        wizard.with_context(active_id=run.id, journal_id=self.journal.id).compute_sheet()
        self.assertEqual(run.slip_ids.struct_id, self.env.ref('sv_rrhh.structure_aguinaldo'))
        self.assertTrue(run.slip_ids.name.startswith('Aguinaldo'))
        self._assert_lines(run.slip_ids, {'BASIC': 570.00})

        regular_run = self.env['hr.payslip.run'].create({
            'name': 'Julio 2025', 'date_start': date(2025, 7, 1), 'date_end': date(2025, 7, 31),
        })
        wizard = self.env['hr.payslip.employees'].with_context(active_id=regular_run.id).create({
            'employee_ids': [Command.set(employee.ids)],
        })
        wizard.with_context(active_id=regular_run.id, journal_id=self.journal.id).compute_sheet()
        self.assertEqual(regular_run.slip_ids.struct_id, self.env.ref('sv_rrhh.structure_regular'))
        self._assert_lines(regular_run.slip_ids, {'BASIC': 900.00})

    def test_generate_payslips_by_department(self):
        """Los departamentos del lote proponen sus empleados (con subdepartamentos y contrato vigente)."""
        Department = self.env['hr.department']
        admin = Department.create({'name': 'Administración', 'company_id': self.company.id})
        accounting = Department.create({'name': 'Contabilidad', 'company_id': self.company.id})
        restaurant = Department.create({'name': 'Restaurante', 'company_id': self.company.id})
        branch = Department.create({'name': 'Biggest Apopa', 'parent_id': restaurant.id,
                                    'company_id': self.company.id})
        production = Department.create({'name': 'Producción', 'company_id': self.company.id})
        clerk = self._create_employee(600.0, 'semi-monthly', date(2020, 1, 1), department_id=admin.id)
        accountant = self._create_employee(800.0, 'semi-monthly', date(2020, 1, 1), department_id=accounting.id)
        cook = self._create_employee(500.0, 'semi-monthly', date(2020, 1, 1), department_id=branch.id)
        self._create_employee(500.0, 'semi-monthly', date(2020, 1, 1), department_id=production.id)
        self._create_employee(500.0, 'semi-monthly', date(2020, 1, 1), department_id=admin.id,
                              contract_end=date(2025, 9, 30))
        run = self.env['hr.payslip.run'].create({
            'name': 'Planilla de Administración', 'date_start': date(2025, 10, 16), 'date_end': date(2025, 10, 31),
            'sv_department_ids': [Command.set((admin | accounting | restaurant).ids)],
        })
        Wizard = self.env['hr.payslip.employees'].with_context(active_model='hr.payslip.run', active_id=run.id)
        wizard = Wizard.create({})
        self.assertEqual(wizard.department_ids, admin | accounting | restaurant)
        self.assertEqual(wizard.employee_ids, clerk | accountant | cook)
        # La lista se ajusta a mano antes de generar
        wizard.employee_ids -= cook
        wizard.with_context(journal_id=self.journal.id).compute_sheet()
        self.assertEqual(run.slip_ids.employee_id, clerk | accountant)
        # Al volver a generar no se repiten los que ya tienen nómina en el lote
        self.assertEqual(Wizard.create({}).employee_ids, cook)
        # Sin departamentos sigue la forma manual
        manual_run = self.env['hr.payslip.run'].create({
            'name': 'Manual', 'date_start': date(2025, 10, 16), 'date_end': date(2025, 10, 31),
        })
        manual = self.env['hr.payslip.employees'].with_context(
            active_model='hr.payslip.run', active_id=manual_run.id).create({'employee_ids': [Command.set(cook.ids)]})
        self.assertFalse(manual.department_ids)
        self.assertEqual(manual.employee_ids, cook)

    def test_department_accounts(self):
        """Una regla contabiliza a cuentas distintas según el departamento del empleado."""
        Account = self.env['account.account']
        expense_sales = Account.create({'code': '410101', 'name': 'Sueldos ventas', 'account_type': 'expense',
                                        'company_ids': self.company.ids})
        expense_other = Account.create({'code': '410102', 'name': 'Sueldos otros', 'account_type': 'expense',
                                        'company_ids': self.company.ids})
        payable = Account.create({'code': '210101', 'name': 'Sueldos por pagar', 'account_type': 'liability_current',
                                  'company_ids': self.company.ids})
        sales = self.env['hr.department'].create({'name': 'Ventas', 'company_id': self.company.id})
        basic_rule = self.env.ref('sv_rrhh.regular_rule_basic')
        basic_rule.department_account_ids = [
            Command.create({'department_ids': [Command.set(sales.ids)], 'account_debit': expense_sales.id,
                            'account_credit': payable.id}),
            Command.create({'account_debit': expense_other.id, 'account_credit': payable.id}),
        ]
        seller = self._create_employee(900.0, 'monthly', date(2025, 1, 1), department_id=sales.id)
        other = self._create_employee(900.0, 'monthly', date(2025, 1, 1))
        for employee, account in [(seller, expense_sales), (other, expense_other)]:
            payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 31))
            payslip.action_payslip_done()
            self.assertEqual(payslip.move_id.state, 'posted')
            debit_line = payslip.move_id.line_ids.filtered(lambda line: line.debit)
            self.assertEqual(debit_line.account_id, account)
            self.assertAlmostEqual(debit_line.debit, 900.0)
            self.assertEqual(debit_line.department_id, employee.department_id)

    def test_department_accounts_employee_type(self):
        """Como las estructuras Honorarios e Ipsfa del Odoo 14: "Solo para" gana al departamento, y una
        línea de departamento sin cuentas deja la regla sin contabilizar (horas nocturnas de Producción)."""
        Account = self.env['account.account']

        def account(code, account_type='expense'):
            return Account.create({'code': code, 'name': code, 'account_type': account_type,
                                   'company_ids': self.company.ids})
        salaries_adm, salaries_prod = account('410501'), account('410601')
        suppliers = account('21030101', 'liability_payable')
        afp, ipsfa = account('21040201', 'liability_current'), account('21040203', 'liability_current')
        production = self.env['hr.department'].create({'name': 'Producción', 'company_id': self.company.id})
        basic_rule = self.env.ref('sv_rrhh.regular_rule_basic')
        basic_rule.account_debit = salaries_adm
        basic_rule.department_account_ids = [
            Command.create({'department_ids': [Command.set(production.ids)], 'account_debit': salaries_prod.id}),
            Command.create({'sv_employee_type': 'professional_services', 'account_debit': suppliers.id}),
        ]
        pension_rule = self.env.ref('sv_rrhh.regular_rule_pension')
        pension_rule.account_debit = afp
        pension_rule.department_account_ids = [
            Command.create({'sv_employee_type': 'ipsfa', 'account_debit': ipsfa.id}),
        ]
        # Línea genérica repetida para el mismo "Solo para"
        with self.assertRaises(ValidationError):
            basic_rule.department_account_ids = [
                Command.create({'sv_employee_type': 'professional_services', 'account_debit': salaries_adm.id})]

        def accounts(slip, rule):
            return rule._sv_get_cuentas_departamento(slip.employee_id.department_id, slip._sv_account_employee_types())

        cook = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1), department_id=production.id)
        clerk = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1))
        freelancer = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1), department_id=production.id)
        freelancer.contract_id.sv_professional_services = True
        guard = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1), afp='sv_rrhh.afp_ipsfa')
        for employee, basic_account, pension_account in [
            (cook, salaries_prod, afp), (clerk, salaries_adm, afp),
            (freelancer, suppliers, afp), (guard, salaries_adm, ipsfa),
        ]:
            payslip = self._compute_payslip(employee, date(2026, 10, 1), date(2026, 10, 15))
            self.assertEqual(accounts(payslip, basic_rule)[0], basic_account, employee.name)
            self.assertEqual(accounts(payslip, pension_rule)[0], pension_account, employee.name)

        # Honorarios a Proveedores varios (cuenta por pagar): el contacto es el empleado, como en el Odoo 14
        self.journal.default_account_id = account('210499', 'liability_current')  # cuadre del asiento
        payslip = self._compute_payslip(freelancer, date(2026, 10, 16), date(2026, 10, 31))
        payslip.action_payslip_done()
        supplier_lines = payslip.move_id.line_ids.filtered(lambda line: line.account_id == suppliers)
        self.assertTrue(supplier_lines)
        self.assertEqual(supplier_lines.partner_id, freelancer.work_contact_id)

        # Producción con una línea sin cuentas y la cuenta de los demás en la línea genérica: no se contabiliza
        night_rule = self.env.ref('sv_rrhh.regular_rule_night_shift')
        night_rule.department_account_ids = [
            Command.create({'account_debit': salaries_adm.id}),
            Command.create({'department_ids': [Command.set(production.ids)]}),
        ]
        cook_slip = self._compute_payslip(cook, date(2026, 10, 16), date(2026, 10, 31))
        clerk_slip = self._compute_payslip(clerk, date(2026, 10, 16), date(2026, 10, 31))
        self.assertFalse(any(accounts(cook_slip, night_rule)))
        self.assertEqual(accounts(clerk_slip, night_rule)[0], salaries_adm)

    def test_transfer_file(self):
        """Archivo de transferencia como el del Odoo 14 (planilla de Producción, 2.ª quincena de octubre
        2026): 4, cuenta, neto, concepto y nombre separados por tabulador, por nombre, CRLF, sin salto final."""
        run = self.env['hr.payslip.run'].create({
            'name': 'Producción', 'date_start': date(2026, 10, 16), 'date_end': date(2026, 10, 31),
            'journal_id': self.journal.id,
        })
        self.assertEqual(run.sv_transfer_concept, 'Sueldo2a Quin  OCTU 2026')

        def employee(name, account):
            emp = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1), name=name)
            if account:
                emp.bank_account_id = self.env['res.partner.bank'].create({
                    'acc_number': account, 'partner_id': emp.work_contact_id.id})
            slip = self._compute_payslip(emp, date(2026, 10, 16), date(2026, 10, 31))
            slip.payslip_run_id = run
            return slip
        zulma = employee('Zulma Janeth Ortiz Benitez', '401495002900365')
        ana = employee('Ana Guadalupe Dominguez de Fuentes', '140401001108664')
        employee('Bruno Cancelado', False).action_payslip_cancel()

        def net(slip):
            return '%.2f' % slip.line_ids.filtered(lambda line: line.code == 'NET').total
        action = run.action_sv_export_transfer()
        attachment = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        self.assertEqual(attachment.raw.decode('utf-8'), (
            f"4\t140401001108664\t{net(ana)}\tSueldo2a Quin  OCTU 2026\tAna Guadalupe Dominguez de Fuentes\r\n"
            f"4\t401495002900365\t{net(zulma)}\tSueldo2a Quin  OCTU 2026\tZulma Janeth Ortiz Benitez"))

        # Sin cuenta bancaria: no se genera un archivo incompleto
        employee('Carla Sin Cuenta', False)
        with self.assertRaisesRegex(UserError, 'Carla Sin Cuenta'):
            run.action_sv_export_transfer()

    def test_batch_done_does_not_repost(self):
        """"Marcar como hecho" del lote confirma solo las nóminas pendientes: las ya confirmadas no generan
        otro asiento y las canceladas siguen canceladas."""
        Account = self.env['account.account']
        expense = Account.create({'code': '410501', 'name': 'Sueldos', 'account_type': 'expense',
                                  'company_ids': self.company.ids})
        payable = Account.create({'code': '210403', 'name': 'Sueldos por pagar', 'account_type': 'liability_current',
                                  'company_ids': self.company.ids})
        basic_rule = self.env.ref('sv_rrhh.regular_rule_basic')
        basic_rule.write({'account_debit': expense.id, 'account_credit': payable.id})
        run = self.env['hr.payslip.run'].create({
            'name': 'Lote', 'date_start': date(2026, 10, 16), 'date_end': date(2026, 10, 31),
            'journal_id': self.journal.id,
        })
        confirmed, cancelled, pending = [
            self._compute_payslip(self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1)),
                                  date(2026, 10, 16), date(2026, 10, 31)) for _i in range(3)]
        (confirmed | cancelled | pending).payslip_run_id = run
        confirmed.action_payslip_done()
        first_move = confirmed.move_id
        cancelled.action_payslip_cancel()
        run.done_payslip_run()
        self.assertEqual(confirmed.move_id, first_move)
        # Un asiento por nómina confirmada (la confirmada antes y la pendiente), ninguno repetido
        self.assertEqual(self.env['account.move'].search_count([('journal_id', '=', self.journal.id)]), 2)
        self.assertEqual((cancelled.state, cancelled.move_id), ('cancel', self.env['account.move']))
        self.assertEqual(pending.state, 'done')
        self.assertTrue(pending.move_id)

    # -------------------------------------------------------------------------
    # Reglas de Biggest (casos de la planilla real de la 2.ª quincena de octubre 2026)
    # -------------------------------------------------------------------------

    def test_second_fortnight_month_adjustment(self):
        """La 2.ª quincena recalcula ISSS y renta sobre el mes y resta lo de la 1.ª."""
        employee = self._create_employee(1000.0, 'semi-monthly', date(2025, 1, 1))
        first = self._validated_payslip(employee, date(2026, 10, 1), date(2026, 10, 15))
        # Tabla de la 1.ª quincena de Biggest: (448.75 - 447.63) * 20% + 30 = 30.22
        self._assert_lines(first, {'SV_ISSS': -15.00, 'SV_ISR': -30.22})
        second = self._compute_payslip(employee, date(2026, 10, 16), date(2026, 10, 31))
        # Mes: 1,000 - 30 - 72.50 = 897.50 -> (897.50 - 895.24) * 20% + 60 = 60.45 - 30.22
        # Planilla real (Bryan Aguilar y William García: 1,000 de salario): 30.23
        self._assert_lines(second, {'SV_ISSS': -15.00, 'SV_ISR': -30.23})

        # IPSFA (planilla real de vigilancia: Omar Franco, Miguel Martínez, José Roberto López): la renta
        # de la 2.ª quincena suma la 1.ª quincena sin restar lo retenido de IPSFA, como el Odoo 14
        ipsfa = self._create_employee(600.0, 'semi-monthly', date(2025, 1, 1), afp='sv_rrhh.afp_ipsfa')
        first = self._validated_payslip(ipsfa, date(2026, 10, 1), date(2026, 10, 15))
        self._assert_lines(first, {'SV_ISSS': -9.00, 'SV_PENSION': -18.00, 'SV_ISR': 0.0})
        second = self._compute_payslip(ipsfa, date(2026, 10, 16), date(2026, 10, 31))
        # Mes: 300 - 9 (1.ª, sin IPSFA) + 300 - 9 - 18 = 564 -> (564 - 550) * 10% + 17.67 = 19.07
        self._assert_lines(second, {'SV_ISSS': -9.00, 'SV_PENSION': -18.00, 'SV_ISR': -19.07})

        # Planilla real (Claudia Salgado): ingresa el 21, sin 1.ª quincena; tope y tabla del mes
        newcomer = self._create_employee(2000.0, 'semi-monthly', date(2026, 10, 21))
        payslip = self._compute_payslip(newcomer, date(2026, 10, 16), date(2026, 10, 31))
        self._assert_lines(payslip, {
            'BASIC': 733.33, 'SV_ISSS': -22.00, 'SV_PENSION': -53.17, 'SV_ISR': -28.49, 'NET': 629.67})

    def test_isss_exempt_and_professional_services(self):
        # Planilla real (Flor de María Rodríguez): pensionada, no cotiza ISSS
        pensioner = self._create_employee(470.0, 'semi-monthly', date(2025, 1, 1), sv_isss_exempt=True)
        payslip = self._compute_payslip(pensioner, date(2026, 10, 16), date(2026, 10, 31))
        self._assert_lines(payslip, {'SV_ISSS': 0.0, 'SV_ISSS_ER': 0.0, 'SV_PENSION': -17.04, 'NET': 217.96})

        # Planilla real (Mauricio Molina): honorarios, renta del 10 %, sin ISSS ni AFP
        freelancer = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1))
        freelancer.contract_id.sv_professional_services = True
        payslip = self._compute_payslip(freelancer, date(2026, 10, 16), date(2026, 10, 31))
        self._assert_lines(payslip, {
            'BASIC': 215.00, 'SV_ISSS': 0.0, 'SV_PENSION': 0.0, 'SV_ISR': 0.0, 'SV_ISR_FEES': -21.50,
            'SV_ISSS_ER': 0.0, 'SV_PENSION_ER': 0.0, 'SV_INSAFORP': 0.0, 'NET': 193.50})

    def test_late_arrivals_and_employer_pension(self):
        employee = self._create_employee(900.0, 'semi-monthly', date(2025, 1, 1),
                                         gender='female', birthday=date(1960, 1, 1))
        payslip = self._compute_payslip(employee, date(2026, 10, 1), date(2026, 10, 15),
                                        inputs={'sv_rrhh.input_late_minutes': 60})
        self._assert_lines(payslip, {
            'SV_LATE': -3.75,          # 60 minutos * 900 / 30 / 8 / 60 (línea informativa)
            'BASIC': 446.25,           # como "SB" de Biggest: 450 + categories.DED
            'GROSS': 446.25,
            'SV_ISSS': -13.39,
            'SV_PENSION_ER': 32.80,    # mujer mayor de 55: 7.35 %
        })
        run = self.env['hr.payslip.run'].create({
            'name': 'Octubre', 'date_start': date(2026, 10, 1), 'date_end': date(2026, 10, 15)})
        payslip.payslip_run_id = run
        row = run._sv_planilla_data('semi-monthly')['departments'][0]['rows'][0]['values']
        self.assertAlmostEqual(row['salary'], 446.25)  # "Sueldo devengado" ya sin las llegadas tarde

    def test_vacation_and_sick_leave_planillas(self):
        # Planilla real (Zulma Ortiz): 1.ª quincena, 2.ª con 68 horas nocturnas y vacaciones anticipadas
        employee = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1), sv_apply_night_hours=True)
        self._validated_payslip(employee, date(2026, 10, 1), date(2026, 10, 15))
        second = self._validated_payslip(employee, date(2026, 10, 16), date(2026, 10, 31),
                                         inputs={'sv_rrhh.input_night_shift': 68})
        self._assert_lines(second, {'SV_NIGHT_SHIFT': 30.46, 'SV_ISSS': -7.36})
        vacation = self._compute_payslip(employee, date(2026, 10, 16), date(2026, 10, 31), 'sv_rrhh.structure_vacation',
                                         inputs={'sv_rrhh.input_vacation_days': 15})
        self._assert_lines(vacation, {
            'BASIC': 215.00, 'SV_VACATION': 64.50, 'GROSS': 279.50,
            'SV_ISSS': -8.39,          # (460.46 + 279.50) * 3% - 13.81 ya retenido
            'SV_PENSION': -20.26, 'SV_ISR': 0.0, 'NET': 250.85})
        run = self.env['hr.payslip.run'].create({
            'name': 'Vacaciones', 'date_start': date(2026, 10, 16), 'date_end': date(2026, 10, 31)})
        vacation.payslip_run_id = run
        self.assertEqual(run._sv_default_layout(), 'vacation')
        totals = run._sv_planilla_data()['totals']
        self.assertAlmostEqual(totals['taxable'], 250.85)

        # Planilla real (María Cristina Henríquez): 6 días de incapacidad al 75 %
        sick = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(sick, date(2026, 10, 16), date(2026, 10, 31), 'sv_rrhh.structure_sick_leave',
                                        inputs={'sv_rrhh.input_sick_days': 6})
        # 2.ª quincena: ISSS sobre el mes como "isssl" de Biggest; 1.935 -> 1.93, igual que la planilla real
        self._assert_lines(payslip, {'BASIC': 64.50, 'SV_ISSS': -1.93, 'SV_PENSION': -4.68, 'NET': 57.89})

    def test_institution_account(self):
        """Lo retenido para un banco con cuenta propia va a esa cuenta, con el banco como empresa."""
        self.journal.default_account_id = self.env['account.account'].create({
            'code': '21039999', 'name': 'Cuadre de planilla', 'account_type': 'liability_current',
            'company_ids': self.company.ids})
        bank_account = self.env['account.account'].create({
            'code': '21040208', 'name': 'Banco Agrícola (descuentos)', 'account_type': 'liability_current',
            'company_ids': self.company.ids})
        institution = self.env.ref('sv_rrhh.financial_institution_agricola')
        institution.write({'account_id': bank_account.id,
                           'partner_id': self.env['res.partner'].create({'name': 'Banco Agrícola'}).id})
        employee = self._create_employee(800.0, 'semi-monthly', date(2025, 1, 1))
        self.env['sv.salary.attachment'].create({
            'employee_id': employee.id, 'input_type_id': self.env.ref('sv_rrhh.input_bank_loan').id,
            'sv_institution_id': institution.id, 'monthly_amount': 30.0, 'date_start': date(2025, 1, 1)})
        payslip = self._compute_payslip(employee, date(2025, 7, 1), date(2025, 7, 15))
        payslip.action_payslip_done()
        line = payslip.move_id.line_ids.filtered(lambda l: l.account_id == bank_account)
        self.assertEqual((line.credit, line.partner_id), (30.0, institution.partner_id))

    def test_only_biggest_structures(self):
        """Solo quedan las estructuras de Biggest: la de ejemplo de om_hr_payroll se borra."""
        self.assertFalse(self.env.ref('om_hr_payroll.structure_base', raise_if_not_found=False))
        codes = set(self.env['hr.payroll.structure'].sudo().search([]).mapped('code'))
        self.assertEqual(codes, {'SV_REGULAR', 'SV_VACATION', 'SV_SICK_LEAVE', 'SV_AGUINALDO',
                                 'SV_QUINCENA25', 'SV_SEVERANCE'})

    def test_biggest_rounding(self):
        """Centavos como en el Odoo 14: round() de Python y sin redondear entre reglas."""
        # AFP de 1,750: 126.875 -> 126.87 (planilla real de Elissa López, 3,500 de salario)
        employee = self._create_employee(3500.0, 'semi-monthly', date(2025, 1, 1))
        first = self._validated_payslip(employee, date(2026, 10, 1), date(2026, 10, 15))
        self._assert_lines(first, {'SV_PENSION': -126.87, 'SV_ISR': -321.00})
        second = self._compute_payslip(employee, date(2026, 10, 16), date(2026, 10, 31))
        self._assert_lines(second, {'SV_ISSS': -15.00, 'SV_PENSION': -126.87, 'SV_ISR': -321.02, 'NET': 1287.11})

        # Honorarios con horas nocturnas sin redondear (planilla real de José Alfredo Salazar)
        freelancer = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1), sv_apply_night_hours=True)
        freelancer.contract_id.sv_professional_services = True
        payslip = self._compute_payslip(freelancer, date(2026, 10, 16), date(2026, 10, 31),
                                        inputs={'sv_rrhh.input_overtime_day': 32, 'sv_rrhh.input_night_shift': 60})
        self._assert_lines(payslip, {'SV_OT_DAY': 114.67, 'SV_ISR_FEES': -35.65, 'NET': 320.90})

        # Incapacidad de 2 días en la 1.ª quincena (planilla real de Guadalupe Martínez): 0.645 -> 0.65
        sick = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1))
        payslip = self._compute_payslip(sick, date(2026, 10, 1), date(2026, 10, 15), 'sv_rrhh.structure_sick_leave',
                                        inputs={'sv_rrhh.input_sick_days': 2})
        self._assert_lines(payslip, {'BASIC': 21.50, 'SV_ISSS': -0.65, 'NET': 19.29})

        # Préstamo con monto distinto en la 2.ª quincena ("Quincena2" de Biggest)
        self.env['sv.salary.attachment'].create({
            'employee_id': sick.id, 'input_type_id': self.env.ref('sv_rrhh.input_bank_loan').id,
            'monthly_amount': 30.0, 'amount_second_half': 45.0, 'date_start': date(2026, 1, 1)})
        first = self._compute_payslip(sick, date(2026, 11, 1), date(2026, 11, 15))
        second = self._compute_payslip(sick, date(2026, 11, 16), date(2026, 11, 30))
        self._assert_lines(first, {'SV_BANK_LOAN': -30.0})
        self._assert_lines(second, {'SV_BANK_LOAN': -45.0})

    def test_production_night_hours_unrounded(self):
        """Producción (estructura "Prod" de Biggest): horas nocturnas sin redondear."""
        production = self.env['hr.department'].create({
            'name': 'Producción', 'company_id': self.company.id, 'sv_unrounded_night_hours': True})
        employee = self._create_employee(430.0, 'semi-monthly', date(2025, 1, 1),
                                         department_id=production.id, sv_apply_night_hours=True)
        payslip = self._compute_payslip(employee, date(2026, 10, 1), date(2026, 10, 15),
                                        inputs={'sv_rrhh.input_night_shift': 68})
        # 430 / 2 / 15 / 8 * 0.25 * 68 = 30.4583...: la línea guarda 30.46 pero el ISSS usa el valor exacto
        self._assert_lines(payslip, {'SV_NIGHT_SHIFT': 30.46, 'SV_ISSS': -7.36})
        # Sin la marca "Aplicar horas nocturnas" no se pagan (condición de Biggest)
        employee.sv_apply_night_hours = False
        payslip.compute_sheet()
        self.assertNotIn('SV_NIGHT_SHIFT', payslip.line_ids.mapped('code'))
