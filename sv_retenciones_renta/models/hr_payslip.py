# -*- coding: utf-8 -*-
"""Retenciones de renta de la nómina (om_hr_payroll + sv_rrhh).

El ISR ya está en el asiento del recibo (la regla de renta acredita la cuenta de ISR por pagar), así que
la retención solo se registra y se vincula a ese asiento: no se contabiliza otra vez. Las reglas de cada
concepto se eligen en Ajustes (no se asume ningún código de regla).
"""
from odoo import fields, models, _
from odoo.exceptions import UserError

from .common import PROTECTED_STATES


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    sv_retention_ids = fields.One2many('sv.retention.record', 'payslip_id', string="Retenciones de renta")
    sv_retention_count = fields.Integer(string="Retenciones", compute='_compute_sv_retention_count')

    def _compute_sv_retention_count(self):
        for slip in self:
            slip.sv_retention_count = len(slip.sv_retention_ids)

    def _sv_rules_total(self, rules):
        self.ensure_one()
        return sum(self.line_ids.filtered(lambda l: l.salary_rule_id in rules).mapped('total'))

    def _sv_aguinaldo_exempt_limit(self):
        """Monto exento del aguinaldo vigente a la fecha del recibo (parámetro 'sv_aguinaldo_isr_exempt' de
        sv_rrhh; si no tiene valor vigente, sv_rrhh avisa con un UserError)."""
        self.ensure_one()
        return self._rule_parameter('sv_aguinaldo_isr_exempt') or 0.0

    def _sv_retention_values(self):
        """Valores de la retención del recibo. None si el recibo no tiene nada que informar."""
        self.ensure_one()
        company = self.company_id
        currency = company.currency_id
        Record = self.env['sv.retention.record']

        isr = abs(self._sv_rules_total(company.sv_ret_isr_rule_ids))
        fees_isr = abs(self._sv_rules_total(company.sv_ret_fees_rule_ids))
        taxable = self._sv_rules_total(company.sv_ret_taxable_rule_ids)
        bonus = self._sv_rules_total(company.sv_ret_bonus_rule_ids)
        aguinaldo = self._sv_rules_total(company.sv_ret_aguinaldo_rule_ids)
        if self.credit_note:
            isr, fees_isr, taxable, bonus, aguinaldo = -isr, -fees_isr, -taxable, -bonus, -aguinaldo
        if currency.is_zero(isr) and currency.is_zero(fees_isr) and currency.is_zero(taxable) and \
                currency.is_zero(bonus) and currency.is_zero(aguinaldo):
            return None

        is_fees = bool(getattr(self.contract_id, 'sv_professional_services', False)) or not currency.is_zero(fees_isr)
        rtype = company.sv_ret_fees_type_id if is_fees else company.sv_ret_payroll_type_id
        if not rtype:
            raise UserError(_("Configure los tipos de retención de nómina en Ajustes > Retenciones Renta."))

        values = {
            'company_id': company.id,
            'origin': 'payroll',
            'employee_id': self.employee_id.id,
            'partner_id': self.employee_id.sudo().work_contact_id.id,
            'payslip_id': self.id,
            'date': getattr(self, 'date', False) or self.date_to,
            'retention_type_id': rtype.id,
            'tax_classification': rtype.classification,
            'operation_type': company.sv_ret_payroll_operation_type,
            'f14_classification': company.sv_ret_payroll_classification,
            'sector': company.sv_ret_payroll_sector,
            'cost_type': company.sv_ret_payroll_cost_type,
            'state': 'draft',
        }
        values.update(Record._sv_employee_beneficiary_values(self.employee_id))

        if is_fees:
            # Servicios sin dependencia laboral (honorarios pagados en planilla): sin aguinaldo ni cotizaciones.
            values.update({
                'income_code_id': rtype.income_code_id.id,
                'base_amount': currency.round(taxable + bonus),
                'amount': currency.round(fees_isr + isr),
                'rate': rtype._get_rate(values['date']) or 0.0,
            })
            return values

        # Servicios de carácter permanente: 01 si hubo retención; 60 (gravado sin retención) si no.
        code = rtype.income_code_id.code if not currency.is_zero(isr) else '60'
        income_code = self.env['sv.retention.income.code'].search([('code', '=', code)], limit=1) \
            or rtype.income_code_id
        exempt = min(aguinaldo, self._sv_aguinaldo_exempt_limit()) if aguinaldo > 0 else 0.0
        pension = abs(self._sv_rules_total(company.sv_ret_pension_rule_ids))
        is_ipsfa = getattr(self.employee_id.sudo().sv_afp_id, 'regime', False) == 'ipsfa'
        sign = -1 if self.credit_note else 1
        values.update({
            'income_code_id': income_code.id,
            'base_amount': currency.round(taxable),
            'bonus_amount': currency.round(bonus),
            'amount': currency.round(isr),
            'rate': 0.0,
            'aguinaldo_exempt': currency.round(exempt),
            'aguinaldo_taxed': currency.round(aguinaldo - exempt),
            'afp_amount': 0.0 if is_ipsfa else currency.round(sign * pension),
            'ipsfa_amount': currency.round(sign * pension) if is_ipsfa else 0.0,
            'isss_amount': currency.round(sign * abs(self._sv_rules_total(company.sv_ret_isss_rule_ids))),
            'inpep_amount': currency.round(sign * abs(self._sv_rules_total(company.sv_ret_inpep_rule_ids))),
            'cefafa_amount': currency.round(sign * abs(self._sv_rules_total(company.sv_ret_cefafa_rule_ids))),
            'bienestar_amount': currency.round(sign * abs(self._sv_rules_total(company.sv_ret_bienestar_rule_ids))),
            'isss_ivm_amount': currency.round(sign * abs(self._sv_rules_total(company.sv_ret_isss_ivm_rule_ids))),
        })
        return values

    def _sv_create_retentions(self):
        """Crea la retención de cada recibo confirmado que no la tenga. Devuelve las creadas."""
        Record = self.env['sv.retention.record']
        existing = Record.search([('payslip_id', 'in', self.ids), ('state', '!=', 'cancel')]).mapped('payslip_id')
        values_list = []
        for slip in self.filtered(lambda s: s.state == 'done') - existing:
            values = slip._sv_retention_values()
            if values:
                values_list.append(values)
        return Record.create(values_list)

    def action_payslip_cancel(self):
        records = self.sudo().sv_retention_ids.filtered(lambda r: r.state != 'cancel')
        declared = records.filtered(lambda r: r.state in PROTECTED_STATES)
        if declared:
            raise UserError(_(
                "Los recibos tienen retenciones ya incluidas en una declaración (%s). Reabra el período primero.",
                ", ".join(declared.mapped('name'))))
        records._sv_system().write({'state': 'cancel'})
        return super().action_payslip_cancel()

    def action_payslip_draft(self):
        records = self.sudo().sv_retention_ids.filtered(lambda r: r.state != 'cancel')
        if records.filtered(lambda r: r.state in PROTECTED_STATES):
            raise UserError(_("Los recibos tienen retenciones ya declaradas: reabra el período primero."))
        records._sv_system().write({'state': 'cancel'})
        return super().action_payslip_draft()

    def action_sv_view_retentions(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_retenciones_renta.action_sv_retention_record')
        action['domain'] = [('payslip_id', '=', self.id)]
        action['context'] = {'create': False}
        return action
