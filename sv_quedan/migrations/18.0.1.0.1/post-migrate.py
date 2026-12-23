"""Recalcula el monto de los quedan de proveedor que quedaron guardados en 0.

El monto compartía método de cómputo con document/payment_term (editables en
proveedores), así que al guardar Odoo lo protegía y nunca se calculaba.
Solo toca los que tienen monto 0 para no alterar quedan ya correctos.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Quedan = env['sv.quedan'].with_context(active_test=False)
    quedans = Quedan.search([('type', '=', 'supplier'), ('amount', '=', 0)])
    if not quedans:
        return
    env.add_to_compute(Quedan._fields['amount'], quedans)
    env.flush_all()
    _logger.info("sv_quedan: monto recalculado en %s quedan de proveedor", len(quedans))
