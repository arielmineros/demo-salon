"""Vacía la versión guardada de docfiscal_move_form_compras_campos si aún busca 'documento_unico'.

sv_caja ya no muestra ese campo en la factura. Los XML que se cargan antes de account_fields.xml
se validan junto con la vista guardada en la base, así que la actualización fallaría antes de
reemplazarla. account_fields.xml vuelve a escribir su contenido en esta misma actualización.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        UPDATE ir_ui_view v
           SET arch_db = jsonb_build_object('en_US', '<data/>')
          FROM ir_model_data d
         WHERE d.model = 'ir.ui.view'
           AND d.res_id = v.id
           AND d.module = 'sv_fe'
           AND d.name = 'docfiscal_move_form_compras_campos'
           AND v.arch_db::text LIKE '%documento_unico%'
    """)
    if cr.rowcount:
        _logger.info("sv_fe: vista docfiscal_move_form_compras_campos vaciada antes de recargarla.")
