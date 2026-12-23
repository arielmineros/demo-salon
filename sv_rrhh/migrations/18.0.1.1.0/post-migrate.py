"""Préstamos como en el Odoo 14 (pestaña Préstamos del empleado).

* Las instituciones que ya existían reciben su tipo de descuento (al crear la columna Odoo les puso
  "Préstamo bancario"): FSV y Procuraduría tienen el suyo.
* Antes, "Monto 2.ª quincena" vacío descontaba lo mismo que la 1.ª; ahora la Quincena 2 en cero no
  descuenta (como "Quincena2" del Odoo 14). A los préstamos que ya estaban se les copia la Quincena 1
  para que sigan descontando igual.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for institution_xmlid, input_xmlid in [('sv_rrhh.financial_institution_fsv', 'sv_rrhh.input_fsv'),
                                           ('sv_rrhh.financial_institution_pgr', 'sv_rrhh.input_pgr')]:
        institution = env.ref(institution_xmlid, raise_if_not_found=False)
        input_type = env.ref(input_xmlid, raise_if_not_found=False)
        if institution and input_type:
            institution.input_type_id = input_type
    cr.execute("""
        UPDATE sv_salary_attachment
           SET amount_second_half = monthly_amount
         WHERE COALESCE(amount_second_half, 0) = 0
    """)
