# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import _, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request
from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager


class SubscriptionPortal(CustomerPortal):

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _subscription_domain(self, partner):
        return [
            ('is_subscription', '=', True),
            ('subscription_state', 'in', ['3_progress', '4_paused', '6_churn']),
            ('partner_id', 'child_of', partner.commercial_partner_id.id),
        ]

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'subscription_count' in counters:
            partner = request.env.user.partner_id
            values['subscription_count'] = request.env['sale.order'].search_count(
                self._subscription_domain(partner)) if not request.env.user._is_public() else 0
        return values

    def _get_subscription(self, order_id):
        """Return the subscription if the current user may access it, else raise."""
        order_sudo = request.env['sale.order'].sudo().browse(order_id)
        if not order_sudo.exists() or not order_sudo.is_subscription:
            raise MissingError(_("Esta suscripción ya no existe."))
        partner = request.env.user.partner_id.commercial_partner_id
        if order_sudo.partner_id.commercial_partner_id != partner:
            raise AccessError(_("No tienes acceso a esta suscripción."))
        return order_sudo

    # ------------------------------------------------------------------ #
    # List
    # ------------------------------------------------------------------ #
    @http.route(['/my/subscriptions', '/my/subscriptions/page/<int:page>'],
                type='http', auth="user", website=True)
    def my_subscriptions(self, page=1, sortby=None, **kw):
        partner = request.env.user.partner_id
        SaleOrder = request.env['sale.order']
        domain = self._subscription_domain(partner)

        sortings = {
            'date': {'label': _('Más recientes'), 'order': 'create_date desc'},
            'name': {'label': _('Referencia'), 'order': 'name'},
            'state': {'label': _('Estado'), 'order': 'subscription_state'},
        }
        sortby = sortby if sortby in sortings else 'date'

        count = SaleOrder.search_count(domain)
        pager = portal_pager(
            url='/my/subscriptions', total=count, page=page, step=self._items_per_page,
            url_args={'sortby': sortby})
        subscriptions = SaleOrder.search(
            domain, order=sortings[sortby]['order'],
            limit=self._items_per_page, offset=pager['offset'])
        request.session['my_subscriptions_history'] = subscriptions.ids[:100]

        values = {
            'subscriptions': subscriptions,
            'page_name': 'subscription',
            'pager': pager,
            'default_url': '/my/subscriptions',
            'sortby': sortby,
            'sortings': sortings,
        }
        return request.render('sv_suscripciones.portal_my_subscriptions', values)

    # ------------------------------------------------------------------ #
    # Detail
    # ------------------------------------------------------------------ #
    @http.route(['/my/subscriptions/<int:order_id>'], type='http', auth="user", website=True)
    def my_subscription_detail(self, order_id, **kw):
        try:
            order_sudo = self._get_subscription(order_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        close_reasons = request.env['sale.order.close.reason'].sudo().search([])
        values = {
            'subscription': order_sudo,
            'close_reasons': close_reasons,
            'page_name': 'subscription',
            'history_back_url': '/my/subscriptions',
        }
        return request.render('sv_suscripciones.portal_subscription_page', values)

    # ------------------------------------------------------------------ #
    # Close (self-service)
    # ------------------------------------------------------------------ #
    @http.route(['/my/subscriptions/<int:order_id>/close'], type='http',
                methods=['POST'], auth="user", website=True)
    def my_subscription_close(self, order_id, close_reason_id=None, **kw):
        try:
            order_sudo = self._get_subscription(order_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        if not order_sudo.plan_id.user_closable:
            return request.redirect(f'/my/subscriptions/{order_id}?message=not_closable')
        if order_sudo.subscription_state not in ('3_progress', '4_paused'):
            return request.redirect(f'/my/subscriptions/{order_id}')
        reason = request.env['sale.order.close.reason'].sudo().browse(
            int(close_reason_id)) if close_reason_id else None
        order_sudo._subscription_set_closed(close_reason=reason)
        return request.redirect(f'/my/subscriptions/{order_id}?message=closed')
