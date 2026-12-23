"""Pasa los IDs que estaban fijos en el código a la configuración de la compañía.

Antes, las facturas creadas desde un DTE usaban siempre el tipo de documento 7 (01)
y 8 (03), y los impuestos 5 (IVA) y 7 (percepción). Se precargan esos valores solo
donde el registro existe y pertenece a la compañía, para que el comportamiento no
cambie al actualizar. Es idempotente: no sobrescribe lo ya configurado.
"""
import logging

_logger = logging.getLogger(__name__)

DOCUMENTOS = {
    "dte_compra_doc_factura_id": 7,
    "dte_compra_doc_ccf_id": 8,
}

IMPUESTOS = {
    "dte_compra_tax_iva_id": 5,
    "dte_compra_tax_percepcion_id": 7,
}


def migrate(cr, version):
    for columna, doc_id in DOCUMENTOS.items():
        cr.execute(
            f"""
            UPDATE res_company c
               SET {columna} = d.id
              FROM odoosv_fiscal_document d
             WHERE d.id = %s
               AND (d.company_id IS NULL OR d.company_id = c.id)
               AND c.{columna} IS NULL
            """,
            (doc_id,),
        )
        _logger.info("sv_compras_dte: %s=%s en %s compañía(s)", columna, doc_id, cr.rowcount)

    for columna, tax_id in IMPUESTOS.items():
        cr.execute(
            f"""
            UPDATE res_company c
               SET {columna} = t.id
              FROM account_tax t
             WHERE t.id = %s
               AND t.company_id = c.id
               AND c.{columna} IS NULL
            """,
            (tax_id,),
        )
        _logger.info("sv_compras_dte: %s=%s en %s compañía(s)", columna, tax_id, cr.rowcount)
