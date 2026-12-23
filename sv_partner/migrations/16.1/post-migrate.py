# -*- coding: utf-8 -*-
"""NIT y DUI pasan a guardarse sin guiones ni espacios: limpia los que ya estaban registrados.

Si al quitar los guiones dos contactos de la misma compañía quedarían con el mismo NIT o DUI (la
restricción NIT_Unico / DUI_Unico lo impide), esos no se tocan y se listan en el log para
revisarlos a mano.
"""
import logging

_logger = logging.getLogger(__name__)


def _limpiar(cr, campo):
    cr.execute(f"""
        WITH c AS (
            SELECT id, company_id,
                   regexp_replace({campo}, '[[:space:]-]', '', 'g') AS limpio,
                   {campo} ~ '[[:space:]-]' AS sucio
              FROM res_partner
             WHERE {campo} IS NOT NULL
        ), n AS (
            SELECT id, company_id, limpio, sucio,
                   COUNT(*) OVER (PARTITION BY company_id, limpio) AS repetidos
              FROM c
        )
        UPDATE res_partner p
           SET {campo} = n.limpio
          FROM n
         WHERE p.id = n.id AND n.sucio AND n.limpio <> ''
           AND (n.company_id IS NULL OR n.repetidos = 1)
    """)
    _logger.info("sv_partner: %s %s limpiados (sin guiones).", cr.rowcount, campo.upper())
    cr.execute(f"SELECT id, name, {campo} FROM res_partner WHERE {campo} ~ '[[:space:]-]'")
    for partner_id, nombre, valor in cr.fetchall():
        _logger.warning("sv_partner: %s de '%s' (id %s) quedó con guiones (%s): al limpiarlo se repetiría "
                        "con otro contacto. Revíselo a mano.", campo.upper(), nombre, partner_id, valor)


def migrate(cr, version):
    _limpiar(cr, 'nit')
    _limpiar(cr, 'dui')
    # account.move.nit es related(partner_id.nit) guardado: lo alinea con el contacto.
    cr.execute("""
        UPDATE account_move m
           SET nit = p.nit
          FROM res_partner p
         WHERE m.partner_id = p.id AND m.nit IS DISTINCT FROM p.nit AND m.nit ~ '[[:space:]-]'
    """)
    _logger.info("sv_partner: NIT actualizado en %s asientos.", cr.rowcount)
