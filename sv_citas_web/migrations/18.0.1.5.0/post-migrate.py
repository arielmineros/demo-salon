"""Une en una visita las citas en línea que el cliente ya había agendado juntas.

Se crearon en la misma transacción, así que comparten la fecha de creación exacta.
"""


def migrate(cr, version):
    cr.execute("""
        UPDATE sv_cita c
           SET visita = v.visita
          FROM (SELECT partner_id, company_id, create_date,
                       (array_agg(name ORDER BY fecha_inicio, id))[1] AS visita
                  FROM sv_cita
                 WHERE agendada_en_linea
                 GROUP BY partner_id, company_id, create_date
                HAVING count(*) > 1) v
         WHERE c.agendada_en_linea AND c.visita IS NULL
           AND c.partner_id = v.partner_id AND c.company_id = v.company_id
           AND c.create_date = v.create_date
    """)
