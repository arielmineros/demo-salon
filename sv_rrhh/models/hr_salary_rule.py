from odoo import api, fields, models


class HrPayrollStructure(models.Model):
    _inherit = 'hr.payroll.structure'

    sv_payslip_name = fields.Char(
        string="Nombre de la nómina",
        help="Nombre de las nóminas generadas con esta estructura desde un período (p. ej. Aguinaldo).")


OM_EXAMPLES = (
    'om_hr_payroll.structure_base',
    'om_hr_payroll.hr_rule_basic', 'om_hr_payroll.hr_rule_taxable', 'om_hr_payroll.hr_rule_net',
    'om_hr_payroll.hr_rule_hra', 'om_hr_payroll.hr_rule_da', 'om_hr_payroll.hr_rule_travel',
    'om_hr_payroll.hr_rule_meal', 'om_hr_payroll.hr_rule_medical',
)


class RuleAmounts:
    """'amounts' en el código de las reglas: suma montos de reglas ya calculadas en el orden dado.

    En el Odoo 14 de Biggest cada concepto tenía su propia categoría y cada regla sumaba esas
    categorías en un orden fijo (p. ej. SB + OI + horas + horasn + horasas + comi). Sumar en el
    mismo orden da exactamente el mismo número en coma flotante y, por lo tanto, el mismo
    redondeo al centavo.
    """

    def __init__(self, localdict):
        self._localdict = localdict

    def sum(self, *codes):
        total = 0.0
        for code in codes:
            total += self._localdict.get(code) or 0.0
        return total


class HrSalaryRule(models.Model):
    _inherit = 'hr.salary.rule'

    @api.model
    def _sv_remove_om_examples(self):
        """Borra la estructura y las reglas de ejemplo de om_hr_payroll: la planilla de Biggest no
        las usa. Se llama al instalar y actualizar (om_hr_payroll las vuelve a crear al actualizarse)."""
        for xmlid in OM_EXAMPLES:
            record = self.env.ref(xmlid, raise_if_not_found=False)
            if record:
                record.unlink()

    @staticmethod
    def _sv_prepare_localdict(localdict):
        """Expone el recibo real como 'slip' en el código de las reglas.

        En om_hr_payroll la variable 'payslip' es un envoltorio que solo deja leer campos
        (sus métodos devuelven 0.0); las reglas de El Salvador llaman a los métodos _sv_*
        del recibo, que viven en hr.payslip.
        """
        if 'slip' not in localdict:
            payslip = localdict.get('payslip')
            localdict['slip'] = getattr(payslip, 'dict', payslip)
        if 'amounts' not in localdict:
            localdict['amounts'] = RuleAmounts(localdict)

    def _satisfy_condition(self, localdict):
        self._sv_prepare_localdict(localdict)
        return super()._satisfy_condition(localdict)

    def _compute_rule(self, localdict):
        self._sv_prepare_localdict(localdict)
        return super()._compute_rule(localdict)
