# -*- coding: utf-8 -*-


def _restaurar_menus_facturacion(env):
    """Devuelve a Facturación los menús que cuelgan de la app Contabilidad.

    El padre de un menú se borra con ondelete="restrict": si los menús de
    account siguieran colgando de la raíz de este módulo, Odoo no podría
    borrarla y la desinstalación fallaría.
    """
    facturacion = env.ref('account.menu_finance', raise_if_not_found=False)
    contabilidad = env.ref('sv_contabilidad.menu_contabilidad_raiz', raise_if_not_found=False)
    if not facturacion or not contabilidad:
        return
    contabilidad.with_context(active_test=False).child_id.write({'parent_id': facturacion.id})
