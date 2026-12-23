# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class sv_quedan(models.Model):
    _name = 'sv.quedan'
    _inherit = ['mail.thread']
    _description = 'Quedan clientes'
    _order = 'create_date desc, id desc'

    name = fields.Char('Número de quedan', readonly=True, copy=False)
    document = fields.Char('Número de documento', compute='compute_amount', store=True, readonly=False, copy=False)
    # Cómputo propio: si compartiera método con document/payment_term (editables),
    # al guardar esos campos Odoo protege también el monto y queda en 0.
    amount = fields.Float('Monto cliente', compute='_compute_amount_total', store=True)
    descripcionxd = fields.Char('Descripción', copy=False)

    partner_id = fields.Many2one(comodel_name='res.partner', string="Contacto", copy=False)
    partner_shipping_id = fields.Many2one(comodel_name='res.partner', string="Sucursal", copy=False)
    payment_term = fields.Char("Condición de pago", compute='compute_amount', store=True, readonly=False)
    breakdown = fields.Boolean("Desglosar Facturas", copy=False)
    type = fields.Selection([
        ('client', 'Cliente'),
        ('supplier', 'Proveedor')
    ], string="Tipo de quedan", copy=False)
    url = fields.Char(string="URL", compute='compute_url')
    invoice_ids = fields.Many2many('account.move', 'sv_quedan_invoice_rel', 'quedan_id', 'invoice_id', string="Facturas")
    bill_ids = fields.Many2many('account.move', 'sv_quedan_bill_rel', 'quedan_id', 'bill_id', string="Facturas")
    fields_to_show = fields.Selection([
        ('control', 'Número de control'),
        ('uui', 'Código de generación'),
        ('both', 'Ambos')
    ], default='control', string="Campos a mostrar")
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    print_count = fields.Integer('Veces impreso', readonly=True, copy=False, default=0,
                                 help="Cantidad de veces que se ha generado el PDF del quedan de proveedor. "
                                      "La primera impresión es ORIGINAL, las siguientes son COPIA.")

    @api.model_create_multi
    def create(self, vals_list):
        # La secuencia es "no_gap": se toma el número al guardar, no en el onchange.
        for vals in vals_list:
            if not vals.get('name'):
                code_sequence = 'QP' if vals.get('type', self.env.context.get('default_type')) == 'supplier' else 'QC'
                vals['name'] = self.env['ir.sequence'].next_by_code(code_sequence)
        return super().create(vals_list)

    def _get_report_xmlid(self):
        types = set(self.mapped('type'))
        if len(types) > 1:
            raise UserError(_("No puede imprimir quedan de clientes y de proveedores al mismo tiempo."))
        if types == {'supplier'}:
            return 'sv_quedan.supplier_document'
        return 'sv_quedan.client_document'

    def print_client_document(self):
        return self.env.ref(self._get_report_xmlid()).report_action(self)

    def open_report(self):
        self.ensure_one()
        return self.print_client_document()

    @api.model
    def _get_invoice_number(self, move):
        """Número de factura a mostrar: en proveedores la referencia del proveedor, si existe."""
        if move.move_type == 'in_invoice' and move.ref:
            return move.ref
        return move.name

    def _get_document_label(self, move):
        number = self._get_invoice_number(move) or ''
        if move.control and move.control != number:
            return '%s (%s)' % (number, move.control) if number else move.control
        return number

    @api.model
    def _get_bill_payment_term(self, move):
        """Condición de pago de la factura de proveedor; si no tiene, su fecha de vencimiento."""
        if move.invoice_payment_term_id:
            return move.invoice_payment_term_id.name
        if move.invoice_date_due:
            return move.invoice_date_due.strftime("%d-%m-%Y")
        return ''

    @api.depends('invoice_ids', 'bill_ids', 'invoice_ids.name', 'invoice_ids.control',
                 'bill_ids.name', 'bill_ids.ref', 'bill_ids.control',
                 'invoice_ids.invoice_date_due', 'bill_ids.invoice_date_due',
                 'bill_ids.invoice_payment_term_id')
    def compute_amount(self):
        today = fields.Date.context_today(self)
        for r in self:
            moves = r.invoice_ids | r.bill_ids
            if not moves:
                r.document = r.document
                r.payment_term = r.payment_term or today.strftime("%d-%m-%Y")
                continue
            due_date = today
            numbers = []
            for i in moves:
                label = r._get_document_label(i)
                if label:
                    numbers.append(label)
                if i.invoice_date_due and i.invoice_date_due > due_date:
                    due_date = i.invoice_date_due
            r.document = ', '.join(numbers)
            if r.type == 'supplier':
                # Una entrada por condición/fecha distinta, en el orden de las facturas.
                terms = list(dict.fromkeys(filter(None, (r._get_bill_payment_term(b) for b in r.bill_ids))))
                r.payment_term = ', '.join(terms) or due_date.strftime("%d-%m-%Y")
            else:
                r.payment_term = due_date.strftime("%d-%m-%Y")

    @api.depends('invoice_ids', 'bill_ids')
    def _compute_amount_total(self):
        for r in self:
            total = 0.0
            for i in r.invoice_ids | r.bill_ids:
                if i.payment_state in ('not_paid', 'partial'):
                    total += round(i.amount_residual, 2)
            r.amount = round(total, 2)

    def get_report_document(self):
        """Números de factura a imprimir en el quedan.

        En clientes siempre se toman de las facturas asociadas. En proveedores
        se respeta el texto si el usuario lo editó manualmente.
        """
        self.ensure_one()
        numbers = ', '.join(filter(None, (self._get_document_label(m) for m in self.invoice_ids | self.bill_ids)))
        if self.type == 'supplier':
            return self.document or numbers
        return numbers or self.document or ''

    @api.depends('type')
    def compute_url(self):
        for r in self:
            report = 'supplier_document' if r.type == 'supplier' else 'client_document'
            r.url = '/report/pdf/sv_quedan.%s/%s' % (report, r.id)


    def _register_supplier_print(self):
        """Incrementa el contador de impresiones de forma atómica y lo deja en el chatter."""
        quedans = self.filtered(lambda q: q.type == 'supplier')
        if not quedans:
            return
        self.env.cr.execute(
            "UPDATE sv_quedan SET print_count = COALESCE(print_count, 0) + 1 WHERE id IN %s RETURNING id, print_count",
            [tuple(quedans.ids)],
        )
        counts = dict(self.env.cr.fetchall())
        quedans.invalidate_recordset(['print_count'])
        for quedan in quedans.sudo():
            count = counts.get(quedan.id, 0)
            label = _('ORIGINAL') if count == 1 else _('COPIA (%s)', count - 1)
            quedan.message_post(body=_('Quedan impreso como %(label)s por %(user)s.',
                                       label=label, user=self.env.user.name))


class AccountMove(models.Model):
    _inherit = 'account.move'

    quedan_ids = fields.Many2many('sv.quedan', 'sv_quedan_bill_rel', 'bill_id', 'quedan_id',
                                  string="Quedan", copy=False, readonly=True)
    quedan_count = fields.Integer('Cantidad de quedan', compute='_compute_quedan_count')

    @api.depends('quedan_ids')
    def _compute_quedan_count(self):
        for move in self:
            move.quedan_count = len(move.quedan_ids)

    def action_view_quedan(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_quedan.sv_quedan_supplier_action')
        action['context'] = {'default_type': 'supplier', 'create': False}
        if len(self.quedan_ids) == 1:
            action.update({
                'view_mode': 'form',
                'views': [(self.env.ref('sv_quedan.quedan_form_view').id, 'form')],
                'res_id': self.quedan_ids.id,
            })
        else:
            action['domain'] = [('id', 'in', self.quedan_ids.ids)]
        return action


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        result = super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)
        report = self._get_report(report_ref)
        if report.report_name == 'sv_quedan.report_supplier_document' and res_ids:
            ids = [res_ids] if isinstance(res_ids, int) else res_ids
            self.env['sv.quedan'].browse(ids).exists()._register_supplier_print()
        return result


class ResCompany(models.Model):
    _inherit = 'res.company'

    my_image = fields.Image(string="Logo Secundario", max_width=1024, max_height=1024)
