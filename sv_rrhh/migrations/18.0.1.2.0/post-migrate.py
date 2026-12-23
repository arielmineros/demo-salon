"""El DUI del empleado pasa a guardarse sin guion (9 dígitos): limpia los ya registrados."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        UPDATE hr_employee
           SET sv_dui = regexp_replace(sv_dui, '[[:space:]-]', '', 'g')
         WHERE sv_dui ~ '[[:space:]-]'
    """)
    _logger.info("sv_rrhh: DUI sin guion en %s empleados.", cr.rowcount)
