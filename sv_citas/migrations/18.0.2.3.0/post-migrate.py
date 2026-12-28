"""Una factura puede cobrar varias citas: pasa a la tabla nueva el vínculo de las
facturas que ya existían, para que las citas no aparezcan sin factura."""


def migrate(cr, version):
    cr.execute("""
        INSERT INTO sv_cita_factura_rel (move_id, cita_id)
        SELECT id, sv_cita_id FROM account_move WHERE sv_cita_id IS NOT NULL
         UNION
        SELECT aml.move_id, l.cita_id
          FROM account_move_line aml
          JOIN sv_cita_linea l ON l.id = aml.sv_cita_linea_id
            ON CONFLICT DO NOTHING
    """)
