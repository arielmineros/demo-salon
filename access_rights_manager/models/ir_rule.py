from odoo import models, api, tools, _
from odoo.tools.safe_eval import safe_eval, wrap_module
from odoo.tools import config
from odoo.osv import expression
from odoo.exceptions import ValidationError
from datetime import datetime
import logging

_logger = logging.getLogger(__name__)

# Create a safe wrapper for expression module
safe_expression = wrap_module(expression, ['normalize_domain'])


class IrRule(models.Model):
    _inherit = 'ir.rule'

    @api.model
    @tools.conditional(
        'xml' not in config['dev_mode'],
        tools.ormcache(
            'self.env.uid',
            'self.env.su',
            'model_name',
            'mode',
            'tuple(self._compute_domain_context_values())'
        ),
    )
    def _compute_domain(self, model_name, mode="read"):
        original_domain = super(IrRule, self)._compute_domain(model_name, mode=mode)

        if self.env.su and original_domain == [(1, '=', 1)]:
            return original_domain

        user = self.env.user
        company = self.env.company

        domain_rules = self.env['user.domain.access'].sudo().search([
            ('access_rights_management_id.user_ids', 'in', user.ids),
            ('model_name', '=', model_name),
            ('access_rights_management_id.company_ids', 'in', company.id),
            ('access_rights_management_id.active', '=', True)
        ])

        eval_context = {
            'user': user,
            'current_company': company,
            'context': self.env.context,
            'uid': user.id,
            'time': datetime.now(),
        }

        custom_domains = []
        for rule in domain_rules:
            if not rule.assignment_domain:
                continue

            try:
                dom = safe_eval(
                    rule.assignment_domain,
                    eval_context,
                    {
                        'expression': safe_expression,
                        '_': _,
                    }
                )
                if dom:
                    custom_domains.append(safe_expression.normalize_domain(dom))
            except Exception as e:
                _logger.error(
                    "Failed to evaluate domain for rule ID %s (User: %s, Model: %s): %s",
                    rule.id, user.id, model_name, str(e)
                )
                continue

        if not custom_domains:
            return original_domain

        if original_domain == [(1, '=', 1)]:
            return expression.AND(custom_domains) if len(custom_domains) > 1 else custom_domains[0]
        return expression.AND([original_domain] + custom_domains)