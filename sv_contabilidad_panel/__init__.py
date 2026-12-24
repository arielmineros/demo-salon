# -*- coding: utf-8 -*-


def _regresar_panel_a_facturacion(env):
    """Devuelve el Financial Dashboard a Facturación, donde lo pone sv_panel_eh."""
    facturacion = env.ref('account.menu_finance', raise_if_not_found=False)
    panel = env.ref('sv_panel_eh.menu_eh_account_dashboard', raise_if_not_found=False)
    if facturacion and panel:
        panel.parent_id = facturacion
