# -*- coding: utf-8 -*-
"""Registro central de retenciones de renta.

Origen y contabilidad:
* Factura de proveedor: el registro nace al publicar la compra, desde la línea del impuesto de ISR.
  El asiento es la propia factura (move_id = factura): no se genera otro.
* Nómina: el registro nace del recibo confirmado; el ISR ya está en el asiento de la nómina
  (move_id = asiento del recibo): no se genera otro.
* Manual: el registro genera su propio asiento (debe contrapartida / haber ISR por pagar), que se
  puede revertir y conciliar con la cuenta por pagar de la factura relacionada.
"""
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from .common import (
    CLASSIFICATIONS,
    COST_TYPES,
    DOMICILE,
    OPERATION_TYPES,
    PROTECTED_STATES,
    RECORD_ORIGINS,
    RECORD_STATES,
    SECTORS,
    SV_COUNTRY_CODE,
    TAX_CLASSIFICATIONS,
    clean_name,
    only_digits,
    valid_fiscal_combination,
)

# Campos que se pueden cambiar aunque la retención ya esté en una declaración.
_ALWAYS_WRITABLE = {'note'}
# Holgura que acepta Hacienda entre el retenido y base × porcentaje (redondeo a centavos).
_TOLERANCE = 0.01


class SvRetentionRecord(models.Model):
    _name = 'sv.retention.record'
    _description = 'Retención de renta'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string="Número", required=True, copy=False, readonly=True, default='/', index=True)
    company_id = fields.Many2one('res.company', string="Compañía", required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id', string="Moneda")
    state = fields.Selection(RECORD_STATES, string="Estado", required=True, default='draft', copy=False,
                             tracking=True, index=True)
    origin = fields.Selection(RECORD_ORIGINS, string="Origen", required=True, default='manual', readonly=True,
                              index=True)

    # --- Beneficiario ---------------------------------------------------------------------------
    partner_id = fields.Many2one('res.partner', string="Beneficiario", index=True, tracking=True)
    employee_id = fields.Many2one('hr.employee', string="Empleado", index=True, check_company=True)
    beneficiary_name = fields.Char(string="Nombre o razón social (declaración)", tracking=True)
    beneficiary_nit = fields.Char(string="NIT/NIF (declaración)", tracking=True)
    beneficiary_dui = fields.Char(string="DUI (declaración)", tracking=True)
    domicile = fields.Selection(DOMICILE, string="Domicilio", required=True, default='1')
    country_code = fields.Char(string="Código de país MH", default=SV_COUNTRY_CODE, size=4)

    # --- Clasificación ----------------------------------------------------------------------------
    retention_type_id = fields.Many2one('sv.retention.type', string="Tipo de retención", index=True,
                                        tracking=True, check_company=True)
    income_code_id = fields.Many2one('sv.retention.income.code', string="Código de ingreso", tracking=True)
    tax_classification = fields.Selection(
        TAX_CLASSIFICATIONS, string="Clasificación tributaria", compute='_compute_tax_classification',
        store=True, readonly=False)
    operation_type = fields.Selection(OPERATION_TYPES, string="Tipo de operación")
    f14_classification = fields.Selection(CLASSIFICATIONS, string="Clasificación")
    sector = fields.Selection(SECTORS, string="Sector")
    cost_type = fields.Selection(COST_TYPES, string="Tipo de costo/gasto")

    # --- Documentos -------------------------------------------------------------------------------
    invoice_id = fields.Many2one('account.move', string="Factura relacionada", index=True, check_company=True,
                                 domain="[('move_type', 'in', ('in_invoice', 'in_refund'))]")
    move_line_id = fields.Many2one('account.move.line', string="Línea de impuesto", index=True, readonly=True,
                                   ondelete='set null')
    payment_ids = fields.Many2many('account.payment', string="Pagos relacionados", compute='_compute_payment_ids')
    payslip_id = fields.Many2one('hr.payslip', string="Recibo de nómina", index=True, readonly=True,
                                 ondelete='restrict')
    payslip_ref = fields.Char(related='payslip_id.number', string="Referencia del recibo")
    move_id = fields.Many2one('account.move', string="Asiento contable", index=True, readonly=True, copy=False,
                              check_company=True)
    move_generated = fields.Boolean(
        string="Asiento generado por la retención", readonly=True, copy=False,
        help="El asiento lo creó esta retención (origen manual). Las de factura y nómina usan el asiento "
             "del documento y no generan otro.")
    reversal_move_id = fields.Many2one('account.move', string="Asiento de reversión", readonly=True, copy=False)
    liability_account_id = fields.Many2one('account.account', string="Cuenta de pasivo", check_company=True)
    counterpart_account_id = fields.Many2one('account.account', string="Cuenta de contrapartida",
                                             check_company=True)

    # --- Período ----------------------------------------------------------------------------------
    date = fields.Date(string="Fecha de retención", required=True, default=fields.Date.context_today,
                       tracking=True, index=True,
                       help="Fecha de pago o acreditación de la renta. Facturas: fecha contable de la "
                            "compra. Nómina: fecha contable del recibo (o su fecha final).")
    year = fields.Integer(string="Año", compute='_compute_period_fields', store=True, index=True)
    month = fields.Integer(string="Mes", compute='_compute_period_fields', store=True, index=True)
    period_code = fields.Char(string="Período (MMAAAA)", compute='_compute_period_fields', store=True)
    period_id = fields.Many2one('sv.retention.period', string="Período fiscal", readonly=True, copy=False,
                                index=True, ondelete='restrict')

    # --- Montos (columnas G a R del F-14) -----------------------------------------------------------
    base_amount = fields.Monetary(string="Base imponible / monto devengado", tracking=True)
    rate = fields.Float(string="Porcentaje", digits=(5, 2))
    amount = fields.Monetary(string="Importe retenido", tracking=True)
    bonus_amount = fields.Monetary(string="Bonificaciones y gratificaciones")
    aguinaldo_exempt = fields.Monetary(string="Aguinaldo exento")
    aguinaldo_taxed = fields.Monetary(string="Aguinaldo gravado")
    afp_amount = fields.Monetary(string="AFP")
    isss_amount = fields.Monetary(string="ISSS")
    inpep_amount = fields.Monetary(string="INPEP")
    ipsfa_amount = fields.Monetary(string="IPSFA")
    cefafa_amount = fields.Monetary(string="CEFAFA")
    bienestar_amount = fields.Monetary(string="Bienestar Magisterial")
    isss_ivm_amount = fields.Monetary(string="ISSS IVM")

    note = fields.Text(string="Observaciones")

    # ---------------------------------------------------------------------------------------------
    # Índices: una retención activa por línea de impuesto y por recibo de nómina
    # ---------------------------------------------------------------------------------------------
    def init(self):
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS sv_retention_record_move_line_active_uniq
                ON sv_retention_record (move_line_id)
             WHERE move_line_id IS NOT NULL AND state != 'cancel'
        """)
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS sv_retention_record_payslip_active_uniq
                ON sv_retention_record (payslip_id)
             WHERE payslip_id IS NOT NULL AND state != 'cancel'
        """)

    # ---------------------------------------------------------------------------------------------
    # Cómputos
    # ---------------------------------------------------------------------------------------------
    @api.depends('date')
    def _compute_period_fields(self):
        for record in self:
            if record.date:
                record.year = record.date.year
                record.month = record.date.month
                record.period_code = record.date.strftime('%m%Y')
            else:
                record.year = record.month = 0
                record.period_code = False

    @api.depends('retention_type_id.classification', 'income_code_id.category', 'income_code_id.non_domiciled')
    def _compute_tax_classification(self):
        for record in self:
            if record.retention_type_id:
                record.tax_classification = record.retention_type_id.classification
            elif record.income_code_id.non_domiciled:
                record.tax_classification = 'no_domiciliado'
            elif record.income_code_id.category == 'definitiva':
                record.tax_classification = 'definitiva'
            elif record.income_code_id:
                record.tax_classification = 'acreditable'
            else:
                record.tax_classification = False

    def _compute_payment_ids(self):
        for record in self:
            invoice = record.invoice_id
            record.payment_ids = invoice._get_reconciled_payments() if invoice and invoice.state == 'posted' \
                else self.env['account.payment']

    # ---------------------------------------------------------------------------------------------
    # Datos del beneficiario
    # ---------------------------------------------------------------------------------------------
    @api.model
    def _sv_partner_beneficiary_values(self, partner):
        partner = partner.commercial_partner_id
        country = partner.country_id
        domiciled = not country or country.code == 'SV'
        if partner.apellidos and partner.nombres:
            name = "%s %s" % (partner.apellidos, partner.nombres)
        else:
            name = partner.razon_social or partner.name
        return {
            'beneficiary_name': clean_name(name),
            'beneficiary_nit': only_digits(partner.nit),
            'beneficiary_dui': only_digits(partner.dui),
            'domicile': '1' if domiciled else '2',
            'country_code': SV_COUNTRY_CODE if domiciled else (country.sv_mh_code or False),
        }

    @api.model
    def _sv_employee_beneficiary_values(self, employee):
        employee = employee.sudo()
        surnames = " ".join(p for p in (employee.sv_first_surname, employee.sv_second_surname) if p)
        names = " ".join(p for p in (employee.sv_first_name, employee.sv_middle_name) if p)
        name = "%s %s" % (surnames, names) if surnames and names else employee.name
        # La nacionalidad no determina el domicilio: un empleado se informa como domiciliado; si no lo
        # es, se corrige en la retención antes de confirmarla.
        return {
            'beneficiary_name': clean_name(name),
            'beneficiary_nit': only_digits(employee.sv_nit),
            'beneficiary_dui': only_digits(employee.sv_dui),
            'domicile': '1',
            'country_code': SV_COUNTRY_CODE,
        }

    def _sv_type_defaults(self, rtype, date):
        """Valores que vienen del tipo de retención (código, columnas S-V, cuentas y porcentaje)."""
        values = {
            'income_code_id': rtype.income_code_id.id,
            'operation_type': rtype.operation_type,
            'f14_classification': rtype.f14_classification,
            'sector': rtype.sector,
            'cost_type': rtype.cost_type,
            'liability_account_id': rtype.liability_account_id.id,
            'counterpart_account_id': rtype.counterpart_account_id.id,
        }
        rate = rtype._get_rate(date or fields.Date.context_today(self))
        if rate is not None:
            values['rate'] = rate
        return values

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        if self.partner_id and not self.employee_id:
            self.update(self._sv_partner_beneficiary_values(self.partner_id))

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            self.update(self._sv_employee_beneficiary_values(self.employee_id))
            self.partner_id = self.employee_id.sudo().work_contact_id

    @api.onchange('retention_type_id', 'date')
    def _onchange_retention_type_id(self):
        if self.retention_type_id:
            self.update({k: v for k, v in self._sv_type_defaults(self.retention_type_id, self.date).items()
                         if v or k == 'rate'})

    @api.onchange('base_amount', 'rate')
    def _onchange_compute_amount(self):
        if self.origin == 'manual' and self.rate:
            self.amount = self.currency_id.round(self.base_amount * self.rate / 100.0)

    # ---------------------------------------------------------------------------------------------
    # CRUD y protección
    # ---------------------------------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
                vals['name'] = self.env['ir.sequence'].with_company(company).next_by_code(
                    'sv.retention.record') or '/'
            if not vals.get('beneficiary_name'):
                if vals.get('employee_id'):
                    vals.update({k: v for k, v in self._sv_employee_beneficiary_values(
                        self.env['hr.employee'].browse(vals['employee_id'])).items() if k not in vals})
                elif vals.get('partner_id'):
                    vals.update({k: v for k, v in self._sv_partner_beneficiary_values(
                        self.env['res.partner'].browse(vals['partner_id'])).items() if k not in vals})
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('sv_retention_system') and set(vals) - _ALWAYS_WRITABLE:
            protected = self.filtered(lambda r: r.state in PROTECTED_STATES)
            if protected:
                raise UserError(_(
                    "Las retenciones %s ya están en una declaración y no se pueden modificar. "
                    "Un administrador debe reabrir el período.", ", ".join(protected.mapped('name'))))
            if 'state' in vals and vals['state'] in PROTECTED_STATES:
                raise UserError(_("Las retenciones pasan a declaración desde el período fiscal."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_not_draft(self):
        for record in self:
            if record.state not in ('draft', 'cancel'):
                raise UserError(_("Solo se pueden eliminar retenciones en borrador o canceladas (%s).", record.name))
            if record.move_generated and record.move_id and not record.reversal_move_id:
                raise UserError(_("Revierta el asiento de la retención %s antes de eliminarla.", record.name))

    def _sv_system(self):
        """Escritura interna (períodos, declaraciones, facturas y nóminas)."""
        return self.with_context(sv_retention_system=True)

    # ---------------------------------------------------------------------------------------------
    # Acciones
    # ---------------------------------------------------------------------------------------------
    def action_confirm(self):
        for record in self:
            if record.state != 'draft':
                continue
            errors, _warnings = record._sv_validation_messages()
            if errors:
                raise UserError(_("No se puede confirmar la retención %(name)s:\n- %(errors)s",
                                  name=record.name, errors="\n- ".join(errors)))
            record.state = 'confirmed'
            if record.origin == 'payroll':
                record._sv_link_payroll_move()

    def action_post(self):
        """Contabilizar. Manual: genera el asiento. Nómina: vincula el asiento del recibo."""
        for record in self:
            if record.state != 'confirmed':
                raise UserError(_("Solo se contabilizan retenciones confirmadas (%s).", record.name))
            if record.origin == 'payroll':
                if not record._sv_link_payroll_move():
                    raise UserError(_("El recibo %s no tiene asiento publicado.", record.payslip_id.display_name))
            elif record.origin == 'manual':
                record._sv_create_manual_move()
            else:
                raise UserError(_("La retención %s ya está en el asiento de la factura.", record.name))

    def action_cancel(self):
        for record in self:
            if record.state in PROTECTED_STATES:
                raise UserError(_("La retención %s está en una declaración: reabra el período primero.", record.name))
            if record.origin == 'invoice' and record.invoice_id.state == 'posted' and \
                    not self.env.context.get('sv_retention_system'):
                raise UserError(_("La retención %s sale de la factura %s: para anularla, pase la factura a "
                                  "borrador o cancélela.", record.name, record.invoice_id.name))
            if record.move_generated and record.move_id.state == 'posted' and not record.reversal_move_id:
                record._sv_reverse_manual_move()
        self._sv_system().write({'state': 'cancel'})

    def action_draft(self):
        for record in self:
            if record.state not in ('confirmed', 'cancel'):
                raise UserError(_("Solo las retenciones confirmadas o canceladas vuelven a borrador (%s).", record.name))
            if record.origin == 'invoice':
                raise UserError(_("Las retenciones de facturas se generan al publicar la factura."))
            if record.move_generated and record.move_id and not record.reversal_move_id:
                raise UserError(_("Revierta primero el asiento de la retención %s.", record.name))
        self._sv_system().write({'state': 'draft', 'move_id': False, 'move_generated': False,
                                 'reversal_move_id': False})

    def action_reverse(self):
        """Revierte el asiento generado por una retención manual y la deja confirmada."""
        for record in self:
            if not record.move_generated or record.state != 'posted':
                raise UserError(_("Solo se revierte el asiento de una retención manual contabilizada (%s).",
                                  record.name))
            record._sv_reverse_manual_move()
            record._sv_system().state = 'confirmed'

    def action_open_move(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
        }

    # ---------------------------------------------------------------------------------------------
    # Contabilidad
    # ---------------------------------------------------------------------------------------------
    def _sv_payroll_isr_lines(self):
        """Líneas del recibo con el ISR retenido (empleados y honorarios)."""
        self.ensure_one()
        rules = self.company_id.sv_ret_isr_rule_ids | self.company_id.sv_ret_fees_rule_ids
        return self.payslip_id.line_ids.filtered(lambda l: l.salary_rule_id in rules)

    def _sv_payroll_move_lines(self):
        """Apuntes del asiento de nómina donde quedó el ISR: los de la cuenta acreedora de cada regla de
        ISR (por departamento si sv_rrhh la define así) con el nombre de la línea del recibo."""
        self.ensure_one()
        move = self.payslip_id.move_id
        result = self.env['account.move.line']
        if not move:
            return result
        slip = self.payslip_id
        department = slip.employee_id.department_id
        employee_types = slip._sv_account_employee_types() if hasattr(slip, '_sv_account_employee_types') else ()
        for line in self._sv_payroll_isr_lines():
            rule = line.salary_rule_id
            if hasattr(rule, '_sv_get_cuentas_departamento'):
                credit_account = rule._sv_get_cuentas_departamento(department, employee_types)[1]
            else:
                credit_account = rule.account_credit
            result |= move.line_ids.filtered(lambda ml: ml.account_id == credit_account and ml.name == line.name)
        return result

    def _sv_link_payroll_move(self):
        """Vincula el asiento del recibo (sin crear otro). True si quedó contabilizada."""
        self.ensure_one()
        move = self.payslip_id.move_id
        if move and move.state == 'posted':
            self._sv_system().write({'move_id': move.id, 'state': 'posted'})
            return True
        return False

    def _sv_create_manual_move(self):
        self.ensure_one()
        journal = self.company_id.sv_ret_journal_id
        if not journal:
            raise UserError(_("Configure el diario de retenciones manuales en Ajustes > Retenciones Renta."))
        liability = self.liability_account_id or self.retention_type_id.liability_account_id
        partner = self.partner_id.commercial_partner_id
        counterpart = self.counterpart_account_id or self.retention_type_id.counterpart_account_id or \
            partner.with_company(self.company_id).property_account_payable_id
        if not liability or not counterpart:
            raise UserError(_("Indique la cuenta de pasivo y la de contrapartida de la retención %s.", self.name))
        amount = self.currency_id.round(self.amount)
        if self.currency_id.is_zero(amount):
            raise UserError(_("La retención %s no tiene importe retenido.", self.name))
        debit, credit = (amount, 0.0) if amount > 0 else (0.0, -amount)
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'company_id': self.company_id.id,
            'date': self.date,
            'ref': _("Retención de renta %s", self.name),
            'line_ids': [
                (0, 0, {'name': _("Retención ISR %s", self.name), 'account_id': counterpart.id,
                        'partner_id': partner.id, 'debit': debit, 'credit': credit}),
                (0, 0, {'name': _("ISR por pagar %s", self.name), 'account_id': liability.id,
                        'partner_id': partner.id, 'debit': credit, 'credit': debit}),
            ],
        })
        move.action_post()
        self._sv_system().write({'move_id': move.id, 'move_generated': True, 'state': 'posted',
                                 'reversal_move_id': False})
        self._sv_reconcile_with_invoice(move, counterpart)
        return move

    def _sv_reconcile_with_invoice(self, move, counterpart):
        """Si la retención es de una factura publicada y la contrapartida es su cuenta por pagar, concilia el
        apunte de la retención con la factura: rebaja el saldo pendiente como un pago parcial."""
        invoice = self.invoice_id
        if not invoice or invoice.state != 'posted' or not counterpart.reconcile:
            return
        lines = (move.line_ids | invoice.line_ids).filtered(
            lambda l: l.account_id == counterpart and not l.reconciled)
        if len(lines.mapped('move_id')) == 2:
            lines.reconcile()

    def _sv_reverse_manual_move(self):
        self.ensure_one()
        move = self.move_id
        move.line_ids.remove_move_reconcile()
        reversal = move._reverse_moves(
            default_values_list=[{'date': fields.Date.context_today(self),
                                  'ref': _("Reversión de %s", move.ref or move.name)}],
            cancel=True)
        self._sv_system().write({'reversal_move_id': reversal.id})
        self.message_post(body=_("Se revirtió el asiento %s con %s.", move.name, reversal.name))
        return reversal

    def _sv_accounting_lines(self):
        """Apuntes contables de la retención para el reporte contable."""
        lines = self.env['account.move.line']
        for record in self:
            if record.origin == 'invoice':
                lines |= record.move_line_id
            elif record.origin == 'payroll':
                lines |= record._sv_payroll_move_lines()
            else:
                lines |= record.move_id.line_ids | record.reversal_move_id.line_ids
        return lines

    # ---------------------------------------------------------------------------------------------
    # Validaciones (antes de confirmar y de declarar)
    # ---------------------------------------------------------------------------------------------
    def _sv_declaration_ids(self):
        """(NIT, DUI) como van en las columnas D y E del F-14.

        Persona natural domiciliada desde enero 2022: si tiene DUI se informa el DUI y el NIT va vacío;
        un NIT de 9 dígitos es el DUI homologado. Los demás: NIT de 14 dígitos y DUI vacío."""
        self.ensure_one()
        nit, dui = self.beneficiary_nit or '', self.beneficiary_dui or ''
        if self.domicile == '2':
            return (nit or '0' * 14), ''
        if self.date and self.date.year >= 2022:
            if dui:
                return '', dui
            if len(nit) == 9:
                return '', nit
            return nit, ''
        return nit, ''

    def _sv_validation_messages(self):
        """(errores, advertencias) de la retención. Los errores impiden confirmarla y declararla."""
        self.ensure_one()
        errors, warnings = [], []
        if not self.beneficiary_name:
            errors.append(_("Falta el nombre o razón social del beneficiario."))
        elif len(self.beneficiary_name) > 100:
            errors.append(_("El nombre del beneficiario pasa de 100 caracteres."))
        nit, dui = self._sv_declaration_ids()
        if self.domicile == '1':
            if not nit and not dui:
                errors.append(_("El beneficiario %s no tiene NIT ni DUI.", self.beneficiary_name or ''))
            if dui and len(dui) != 9:
                errors.append(_("El DUI de %s debe tener 9 dígitos.", self.beneficiary_name or ''))
            if nit and len(nit) != 14:
                errors.append(_("El NIT de %s debe tener 14 dígitos.", self.beneficiary_name or ''))
        else:
            if not self.country_code:
                errors.append(_("Configure el código de país MH del país de %s (sujeto no domiciliado).",
                                self.beneficiary_name or ''))
            if len(nit) > 14:
                errors.append(_("El NIT/NIF de %s pasa de 14 caracteres.", self.beneficiary_name or ''))
        if not self.income_code_id:
            errors.append(_("Falta el código de ingreso."))
        if self.origin != 'payroll' and not self.retention_type_id:
            errors.append(_("Falta el tipo de retención (asigne el impuesto a un tipo de retención)."))
        rtype = self.retention_type_id
        if rtype and self.date:
            if not rtype._is_valid_on(self.date):
                errors.append(_("El tipo de retención %s no está vigente el %s.", rtype.name, self.date))
            if self.origin != 'payroll' and self.income_code_id.category in ('acreditable', 'definitiva'):
                rate = rtype._get_rate(self.date)
                if rate is None:
                    errors.append(_("El tipo de retención %s no tiene porcentaje vigente el %s.", rtype.name, self.date))
                else:
                    expected = self.currency_id.round(self.base_amount * rate / 100.0)
                    if abs(self.amount - expected) > _TOLERANCE + 1e-9:
                        errors.append(_(
                            "El retenido (%(amount).2f) no es el %(rate)s %% de la base (%(base).2f): Hacienda "
                            "rechaza retenciones distintas al porcentaje de ley.",
                            amount=self.amount, rate=rate, base=self.base_amount))
        if self.date and self.date >= fields.Date.to_date('2024-02-01'):
            problem = valid_fiscal_combination(self.operation_type, self.f14_classification, self.sector,
                                               self.cost_type)
            if problem:
                errors.append(_("Columnas S-V: %s", problem))
        if self.origin == 'invoice':
            if rtype.liability_account_id and self.move_line_id and \
                    self.move_line_id.account_id != rtype.liability_account_id:
                warnings.append(_("La factura registró el ISR en %(cuenta)s y el tipo indica %(tipo)s.",
                                  cuenta=self.move_line_id.account_id.display_name,
                                  tipo=rtype.liability_account_id.display_name))
        if self.origin == 'payroll' and self.payslip_id:
            if self.payslip_id.move_id and self.amount and not self._sv_payroll_move_lines():
                warnings.append(_("El ISR del recibo %s no aparece en su asiento: revise la cuenta acreedora de "
                                  "la regla de renta.", self.payslip_id.display_name))
            if not self.payslip_id.move_id:
                warnings.append(_("El recibo %s no tiene asiento contable.", self.payslip_id.display_name))
        return errors, warnings

    @api.constrains('base_amount', 'amount', 'origin')
    def _check_amounts(self):
        for record in self:
            if record.origin == 'manual' and record.base_amount and record.amount and \
                    (record.base_amount > 0) != (record.amount > 0):
                raise ValidationError(_("La base y el importe retenido deben tener el mismo signo (%s).", record.name))
