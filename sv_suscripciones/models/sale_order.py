# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools.misc import format_date

_logger = logging.getLogger(__name__)

SUBSCRIPTION_STATES = [
    ('1_draft', 'Cotización'),        # quotation for a new subscription
    ('2_renewal', 'Cotización de renovación'),
    ('3_progress', 'En progreso'),    # active subscription
    ('4_paused', 'Pausada'),          # active but invoicing paused
    ('5_renewed', 'Renovada'),
    ('6_churn', 'Cancelada'),         # closed / churned
    ('7_upsell', 'Venta adicional'),
]
SUBSCRIPTION_PROGRESS_STATE = ['3_progress', '4_paused']
SUBSCRIPTION_CLOSED_STATE = ['5_renewed', '6_churn']

# Number of months for each billing-period unit (to normalise to MRR).
_MONTHS_PER_UNIT = {'week': 12.0 / 52.0, 'month': 1.0, 'year': 12.0}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # --- Recurring core ---
    is_subscription = fields.Boolean(
        string="Es suscripción", compute='_compute_is_subscription',
        store=True, index=True)
    plan_id = fields.Many2one(
        'sale.subscription.plan', string="Plan recurrente",
        ondelete='restrict', tracking=True, index='btree_not_null')
    subscription_state = fields.Selection(
        SUBSCRIPTION_STATES, string="Estado de la suscripción",
        compute='_compute_subscription_state', store=True, readonly=False,
        copy=False, index='btree_not_null', tracking=True,
        group_expand='_group_expand_subscription_state')

    subscription_id = fields.Many2one(
        'sale.order', string="Contrato padre", ondelete='restrict', copy=False,
        index='btree_not_null')
    subscription_child_ids = fields.One2many(
        'sale.order', 'subscription_id', string="Renovaciones / ventas adicionales")

    # --- Dates ---
    start_date = fields.Date(
        string="Fecha de inicio", tracking=True, copy=False,
        help="Fecha en la que comienzan los periodos de la suscripción.")
    next_invoice_date = fields.Date(
        string="Próxima factura", tracking=True, copy=False,
        help="En esta fecha se generará la siguiente factura y se extenderá el periodo.")
    last_invoice_date = fields.Date(
        string="Última factura", compute='_compute_last_invoice_date')
    end_date = fields.Date(
        string="Fecha de fin", tracking=True, copy=False,
        help="Si se define, la suscripción se cerrará en esta fecha.")
    close_reason_id = fields.Many2one(
        'sale.order.close.reason', string="Razón de cierre", copy=False, tracking=True)

    # --- Payment ---
    payment_token_id = fields.Many2one(
        'payment.token', string="Token de pago", check_company=True, copy=False,
        domain="[('partner_id', 'child_of', commercial_partner_id), ('company_id', '=', company_id)]",
        help="Tarjeta guardada con la que se cobrará automáticamente. Si no se "
             "define, la factura se enviará para pago manual.")
    commercial_partner_id = fields.Many2one(
        'res.partner', related='partner_id.commercial_partner_id')
    payment_exception = fields.Boolean(
        string="Cobro en excepción", copy=False,
        help="El cobro automático con la tarjeta guardada falló. Revisa el "
             "proveedor de pago y el token.")
    last_reminder_date = fields.Date(
        string="Último recordatorio", copy=False,
        help="Fecha del último recordatorio de pago enviado al cliente.")

    # --- Amounts / MRR ---
    has_recurring_line = fields.Boolean(compute='_compute_has_recurring_line')
    recurring_total = fields.Monetary(
        string="Importe recurrente", compute='_compute_recurring_amounts', store=True,
        help="Importe que se cobra cada periodo de facturación.")
    recurring_monthly = fields.Monetary(
        string="MRR", compute='_compute_recurring_amounts', store=True, tracking=True,
        help="Ingreso recurrente mensual: el importe recurrente normalizado a un mes.")

    order_log_ids = fields.One2many(
        'sale.order.log', 'order_id', string="Registros de MRR", readonly=True, copy=False)

    # --- Self-service flags (from the plan) ---
    user_closable = fields.Boolean(related='plan_id.user_closable')
    user_extend = fields.Boolean(related='plan_id.user_extend')
    user_quantity = fields.Boolean(related='plan_id.user_quantity')

    _sql_constraints = [
        ('sub_state_coherence',
         "CHECK(NOT (is_subscription=TRUE AND state='sale' AND subscription_state='1_draft'))",
         "No puedes dejar en borrador una suscripción confirmada; crea una nueva cotización."),
        ('check_start_before_next_invoice',
         "CHECK(next_invoice_date IS NULL OR start_date IS NULL OR next_invoice_date >= start_date)",
         "La próxima fecha de factura debe ser posterior a la fecha de inicio."),
    ]

    # ------------------------------------------------------------------ #
    # Computes
    # ------------------------------------------------------------------ #
    @api.depends('plan_id')
    def _compute_is_subscription(self):
        for order in self:
            order.is_subscription = bool(order.plan_id)

    @api.depends('is_subscription')
    def _compute_subscription_state(self):
        """Default a new subscription to a draft quotation, but never overwrite
        a state that the flow (confirm / pause / close) already set."""
        for order in self:
            if not order.is_subscription:
                order.subscription_state = False
            elif not order.subscription_state:
                order.subscription_state = '1_draft'

    @api.depends('order_line.recurring_invoice', 'order_line.display_type')
    def _compute_has_recurring_line(self):
        for order in self:
            order.has_recurring_line = any(
                line.recurring_invoice and not line.display_type
                for line in order.order_line)

    @api.depends('order_line.recurring_subtotal', 'plan_id',
                 'plan_id.billing_period_value', 'plan_id.billing_period_unit')
    def _compute_recurring_amounts(self):
        for order in self:
            total = sum(order.order_line.mapped('recurring_subtotal'))
            order.recurring_total = total
            plan = order.plan_id
            if not plan or not plan.billing_period_value:
                order.recurring_monthly = 0.0
                continue
            months = plan.billing_period_value * _MONTHS_PER_UNIT.get(plan.billing_period_unit, 1.0)
            order.recurring_monthly = total / months if months else 0.0

    @api.depends('next_invoice_date', 'plan_id.billing_period_value',
                 'plan_id.billing_period_unit')
    def _compute_last_invoice_date(self):
        for order in self:
            last = False
            if order.next_invoice_date and order.plan_id.billing_period:
                last = order.next_invoice_date - order.plan_id.billing_period
            order.last_invoice_date = last

    @api.model
    def _group_expand_subscription_state(self, states, domain):
        # Show the meaningful pipeline columns even when empty.
        return [s[0] for s in SUBSCRIPTION_STATES if s[0] != '7_upsell']

    # ------------------------------------------------------------------ #
    # State machine
    # ------------------------------------------------------------------ #
    def action_confirm(self):
        for order in self:
            if order.is_subscription and not order.has_recurring_line:
                raise UserError(_(
                    "La suscripción «%s» no tiene ningún producto recurrente. "
                    "Marca al menos un producto como «Producto recurrente» o quita el plan.",
                    order.display_name))
        res = super().action_confirm()
        today = fields.Date.context_today(self)
        for order in self:
            if not order.is_subscription:
                continue
            vals = {'subscription_state': '3_progress'}
            if not order.start_date:
                vals['start_date'] = today
            if not order.next_invoice_date:
                vals['next_invoice_date'] = vals.get('start_date', order.start_date) or today
            order.write(vals)
            # Guard against a duplicate creation log if the order is confirmed
            # more than once.
            if not order.order_log_ids.filtered(lambda l: l.event_type == '0_creation'):
                order._create_subscription_log('0_creation', order.recurring_monthly)
        return res

    def action_subscription_pause(self):
        for order in self:
            if order.subscription_state != '3_progress':
                raise UserError(_("Solo puedes pausar una suscripción en progreso."))
            order.subscription_state = '4_paused'

    def action_subscription_resume(self):
        for order in self:
            if order.subscription_state != '4_paused':
                raise UserError(_("Solo puedes reanudar una suscripción pausada."))
            order.subscription_state = '3_progress'

    def action_subscription_close(self):
        """Open the close wizard to capture a churn reason."""
        self.ensure_one()
        if self.subscription_state not in SUBSCRIPTION_PROGRESS_STATE:
            raise UserError(_("Solo puedes cerrar una suscripción activa o pausada."))
        return {
            'name': _("Cerrar suscripción"),
            'type': 'ir.actions.act_window',
            'res_model': 'sv.subscription.close.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id},
        }

    def _subscription_set_closed(self, close_reason=None, end_date=None):
        """Internal: mark the subscription as churned (used by the wizard)."""
        for order in self:
            mrr = order.recurring_monthly
            order.write({
                'subscription_state': '6_churn',
                'close_reason_id': close_reason.id if close_reason else False,
                'end_date': end_date or fields.Date.context_today(order),
            })
            order._create_subscription_log('3_churn', -mrr)

    # ------------------------------------------------------------------ #
    # MRR logs (feeds the reports)
    # ------------------------------------------------------------------ #
    def _mrr_snapshot(self):
        """MRR of the running subscriptions in ``self``, keyed by id. Take it
        *before* a change to compare against afterwards."""
        return {
            order.id: order.recurring_monthly
            for order in self
            if order.is_subscription
            and order.subscription_state in SUBSCRIPTION_PROGRESS_STATE
        }

    def _log_mrr_change(self, before):
        """Log expansion/contraction for the running subscriptions whose MRR
        moved since the ``before`` snapshot. Called from order-line edits."""
        for order in self:
            if order.id not in before:
                continue
            if order.subscription_state not in SUBSCRIPTION_PROGRESS_STATE:
                continue  # churn is logged explicitly, not here
            delta = order.recurring_monthly - before[order.id]
            if order.currency_id and order.currency_id.compare_amounts(delta, 0) != 0:
                order._create_subscription_log(
                    '1_expansion' if delta > 0 else '15_contraction', delta)

    def _create_subscription_log(self, event_type, amount_signed):
        self.ensure_one()
        return self.env['sale.order.log'].sudo().create({
            'order_id': self.id,
            'event_date': fields.Date.context_today(self),
            'event_type': event_type,
            'recurring_monthly': self.recurring_monthly,
            'amount_signed': amount_signed,
        })

    # ------------------------------------------------------------------ #
    # Recurring invoicing + automatic payment
    # ------------------------------------------------------------------ #
    def action_subscription_generate_invoice(self):
        """Manual trigger: invoice this period now and open the invoice."""
        self.ensure_one()
        invoice = self._subscription_generate_invoice()
        if not invoice:
            raise UserError(_("No hay nada que facturar en esta suscripción."))
        return {
            'name': _("Factura"),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': invoice.id,
            'view_mode': 'form',
        }

    def _subscription_generate_invoice(self, with_payment=True):
        """Create, post and (try to) collect the invoice for the current period,
        then advance ``next_invoice_date`` by one billing period.

        Returns the created invoice, or False when there is nothing to invoice.
        """
        self.ensure_one()
        if self.subscription_state != '3_progress':
            return False
        recurring_lines = self.order_line.filtered(
            lambda l: l.recurring_invoice and not l.display_type)
        if not recurring_lines:
            return False

        period_start = self.next_invoice_date or fields.Date.context_today(self)
        period = self.plan_id.billing_period
        period_end = (period_start + period - relativedelta(days=1)) if period else period_start

        # Build the invoice from the recurring lines, one period each.
        move_vals = self._prepare_invoice()
        move_vals['invoice_date'] = period_start
        move_vals['invoice_line_ids'] = [
            Command.create(line._prepare_invoice_line(quantity=line.product_uom_qty))
            for line in recurring_lines
        ]
        invoice = self.env['account.move'].sudo().create(move_vals)
        invoice.message_post(body=_(
            "Factura de la suscripción para el periodo del %(start)s al %(end)s.",
            start=format_date(self.env, period_start),
            end=format_date(self.env, period_end)))

        # Advance the schedule before charging so a payment retry does not
        # double-invoice the same period.
        if period:
            self.next_invoice_date = period_start + period

        invoice.action_post()

        # Automatic collection with the saved card (off-session), if any.
        if with_payment and self.payment_token_id:
            tx = self._do_payment(self.payment_token_id, invoice)
            if not tx or tx.state not in ('done', 'authorized'):
                self._handle_payment_failure(invoice, tx)
                return invoice
            self.payment_exception = False

        self._subscription_send_invoice(invoice)
        return invoice

    def _do_payment(self, token, invoice):
        """Charge ``token`` off-session for ``invoice`` and return the transaction."""
        self.ensure_one()
        tx = self.env['payment.transaction'].sudo().create({
            'provider_id': token.provider_id.id,
            'payment_method_id': token.payment_method_id.id,
            'sale_order_ids': [Command.set(self.ids)],
            'amount': invoice.amount_total,
            'currency_id': invoice.currency_id.id,
            'partner_id': invoice.partner_id.id,
            'token_id': token.id,
            'operation': 'offline',
            'invoice_ids': [Command.set(invoice.ids)],
        })
        tx._charge_with_token()
        return tx

    def _handle_payment_failure(self, invoice, transaction):
        self.ensure_one()
        self.payment_exception = True
        reason = (transaction and transaction.state_message) or _(
            "No se encontró un método de pago válido.")
        self.message_post(body=_(
            "Falló el cobro automático de la factura %(inv)s. %(reason)s",
            inv=invoice.display_name, reason=reason))
        self._send_payment_reminder(invoice)

    def _subscription_send_invoice(self, invoice):
        """Send the invoice the standard way. When the timbrado addon
        (``c_invoice_cfdi``) is installed it stamps the CFDI automatically;
        otherwise the invoice is just emailed. Never breaks the cron."""
        self.ensure_one()
        # 1) CFDI stamping — soft dependency, only if the addon is present.
        if hasattr(invoice, 'action_cfdi_timbrar'):
            send_model = self.env['account.move.send']
            applicable = True
            if hasattr(send_model, '_is_cfdi_applicable'):
                applicable = send_model._is_cfdi_applicable(invoice)
            if applicable:
                try:
                    invoice.action_cfdi_timbrar()
                except Exception as err:  # noqa: BLE001 - cron must survive
                    _logger.warning("Suscripción %s: timbrado CFDI falló: %s",
                                    self.name, err)
        # 2) Email the invoice using the plan template (if any).
        template = self.plan_id.invoice_mail_template_id
        if template:
            try:
                template.sudo().send_mail(invoice.id, force_send=False)
                invoice.is_move_sent = True
            except Exception as err:  # noqa: BLE001
                _logger.warning("Suscripción %s: envío de factura falló: %s",
                                self.name, err)

    def _send_payment_reminder(self, invoice=None):
        self.ensure_one()
        template = self.env.ref(
            'sv_suscripciones.mail_template_payment_reminder', raise_if_not_found=False)
        if template:
            try:
                template.sudo().send_mail(self.id, force_send=False)
            except Exception as err:  # noqa: BLE001
                _logger.warning("Suscripción %s: recordatorio falló: %s", self.name, err)
        self.last_reminder_date = fields.Date.context_today(self)

    # ------------------------------------------------------------------ #
    # Crons
    # ------------------------------------------------------------------ #
    @api.model
    def _cron_recurring_create_invoice(self, batch_size=50):
        """Daily: invoice (and collect) every subscription whose next invoice
        date has arrived."""
        today = fields.Date.context_today(self)
        subscriptions = self.search([
            ('is_subscription', '=', True),
            ('subscription_state', '=', '3_progress'),
            ('next_invoice_date', '!=', False),
            ('next_invoice_date', '<=', today),
        ], limit=batch_size)
        testing = getattr(self.env.registry, 'in_test_mode', lambda: False)()
        for subscription in subscriptions:
            try:
                subscription._subscription_generate_invoice()
                if not testing:
                    self.env.cr.commit()
            except Exception:  # noqa: BLE001 - one bad sub must not stop the batch
                if not testing:
                    self.env.cr.rollback()
                _logger.exception("Falló la facturación de la suscripción %s",
                                  subscription.name)
        # Re-trigger if more remain than the batch.
        if len(subscriptions) == batch_size:
            self.env.ref('sv_suscripciones.cron_recurring_create_invoice')._trigger()

    @api.model
    def _cron_recurring_send_payment_reminder(self):
        """Daily: remind customers with a failed automatic payment."""
        today = fields.Date.context_today(self)
        subscriptions = self.search([
            ('is_subscription', '=', True),
            ('subscription_state', '=', '3_progress'),
            ('payment_exception', '=', True),
        ])
        for subscription in subscriptions:
            unpaid = subscription.invoice_ids.filtered(
                lambda m: m.state == 'posted'
                and m.payment_state in ('not_paid', 'partial'))
            if unpaid and (not subscription.last_reminder_date
                           or subscription.last_reminder_date < today):
                subscription._send_payment_reminder(unpaid[:1])

    @api.model
    def _cron_subscription_expiration(self):
        """Daily: close subscriptions past their end date or stuck in payment
        exception beyond the plan's automatic-closing limit."""
        today = fields.Date.context_today(self)
        other_reason = self.env.ref(
            'sv_suscripciones.close_reason_other', raise_if_not_found=False)

        # 1) Reached their end date.
        for subscription in self.search([
            ('is_subscription', '=', True),
            ('subscription_state', 'in', SUBSCRIPTION_PROGRESS_STATE),
            ('end_date', '!=', False),
            ('end_date', '<=', today),
        ]):
            subscription._subscription_set_closed(other_reason, today)

        # 2) Failing payment for too long.
        for subscription in self.search([
            ('is_subscription', '=', True),
            ('subscription_state', '=', '3_progress'),
            ('payment_exception', '=', True),
            ('next_invoice_date', '!=', False),
        ]):
            limit = subscription.plan_id.auto_close_limit or 15
            if subscription.next_invoice_date + relativedelta(days=limit) <= today:
                subscription._subscription_set_closed(other_reason, today)
                subscription.message_post(body=_(
                    "Suscripción cerrada automáticamente por falta de pago "
                    "después de %s días.", limit))
