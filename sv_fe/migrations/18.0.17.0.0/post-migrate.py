"""Registro de esquemas DTE (sv_fe.esquema_dte).

Corre después de cargar data_normativa.xml, que ya dejó a cada empresa con normativa
(1.0 si ya emitía DTE). Es idempotente: se puede volver a ejecutar sin efectos.
"""
import json
import logging

_logger = logging.getLogger(__name__)

LOTE = 2000


def _esquemas(cr):
    cr.execute("""
        SELECT e.id, e.codigo, e.version, e.implementado, n.codigo
          FROM sv_fe_esquema_dte e
          JOIN sv_fe_normativa n ON n.id = e.normativa_id
    """)
    return {(codigo, version): (esquema_id, implementado, normativa)
            for esquema_id, codigo, version, implementado, normativa in cr.fetchall()}


def _columna_existe(cr, tabla, columna):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
               (tabla, columna))
    return bool(cr.fetchone())


def _fijar_versiones_configuradas(cr, esquemas):
    """`version` del tipo de documento era un entero editable; ahora se calcula de la normativa.
    Si el valor configurado difiere del vigente en 1.0, se fija como override para no cambiar nada."""
    if not _columna_existe(cr, 'odoosv_fiscal_document', 'version'):
        return
    vigente_legacy = {}
    for (codigo, version), (esquema_id, implementado, normativa) in esquemas.items():
        if normativa == '1.0' and implementado and version > vigente_legacy.get(codigo, (0, None))[0]:
            vigente_legacy[codigo] = (version, esquema_id)
    cr.execute("""
        SELECT d.id, d.name, t.codigo, d.version
          FROM odoosv_fiscal_document d
          JOIN sv_fe_tipo_doc t ON t.id = d.fe_tipo_doc_id
         WHERE d.fe_esquema_id IS NULL AND COALESCE(d.version, 0) > 0
    """)
    for doc_id, nombre, codigo, version in cr.fetchall():
        if vigente_legacy.get(codigo, (None,))[0] == version:
            continue
        esquema_id, implementado, _normativa = esquemas.get((codigo, version), (None, False, None))
        if esquema_id and implementado:
            cr.execute("UPDATE odoosv_fiscal_document SET fe_esquema_id = %s WHERE id = %s", (esquema_id, doc_id))
            _logger.info("sv_fe: %s conserva la versión %s del DTE %s como esquema fijado.", nombre, version, codigo)
        else:
            _logger.warning(
                "sv_fe: %s tenía la versión %s del DTE %s, que el módulo no construye; "
                "se emitirá con la versión vigente de la normativa de la empresa.", nombre, version, codigo)


def _backfill(cr, tabla, esquemas):
    """Esquema de los DTE ya generados, leído de doc_json.identificacion."""
    ultimo_id, total = 0, 0
    while True:
        cr.execute(f"""
            SELECT id, doc_json FROM {tabla}
             WHERE id > %s AND doc_json IS NOT NULL AND doc_json != '' AND fe_esquema_id IS NULL
             ORDER BY id LIMIT %s
        """, (ultimo_id, LOTE))
        filas = cr.fetchall()
        if not filas:
            break
        ultimo_id = filas[-1][0]
        updates = []
        for record_id, raw_json in filas:
            try:
                identificacion = json.loads(raw_json).get('identificacion') or {}
                clave = (identificacion.get('tipoDte'), int(identificacion.get('version')))
            except (AttributeError, TypeError, ValueError):
                continue
            esquema = esquemas.get(clave)
            if esquema:
                updates.append((esquema[0], record_id))
        if updates:
            cr.executemany(f"UPDATE {tabla} SET fe_esquema_id = %s WHERE id = %s", updates)
            total += len(updates)
    _logger.info("sv_fe: %s registros de %s con esquema DTE identificado.", total, tabla)


def migrate(cr, version):
    esquemas = _esquemas(cr)
    _fijar_versiones_configuradas(cr, esquemas)
    _backfill(cr, 'account_move', esquemas)
    _backfill(cr, 'stock_picking', esquemas)
