"""Facturas de proveedor ya registradas: el número de control se completa con el número de documento.

Desde esta versión, en compras el número de documento y el número de control se copian entre sí al
llenarlos en el formulario. Las facturas y notas de crédito de proveedor que ya tenían número de
documento pero el número de control vacío se completan igual. No toca las que ya tienen número de
control.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute(
        """
        UPDATE account_move
           SET "numControl" = btrim(doc_numero)
         WHERE move_type IN ('in_invoice', 'in_refund')
           AND NULLIF(btrim(doc_numero), '') IS NOT NULL
           AND NULLIF(btrim("numControl"), '') IS NULL
        """
    )
    _logger.info(
        "sv_compras_dte: número de control completado desde el número de documento en %s facturas de proveedor",
        cr.rowcount,
    )
