"""Una cita puede tener varios servicios: los correos ya guardados deben mostrarlos todos.

Las plantillas son noupdate, así que se cambia solo esa expresión para no perder
lo que se haya personalizado.
"""


def migrate(cr, version):
    cr.execute("""
        UPDATE mail_template
           SET body_html = replace(body_html::text, %s, %s)::jsonb
         WHERE id IN (SELECT res_id FROM ir_model_data
                       WHERE model = 'mail.template' AND module = %s)
    """, ['c.tipo_id.name', 'c.servicios', 'sv_citas_web'])
