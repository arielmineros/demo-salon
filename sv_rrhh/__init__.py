from . import models
from . import tools
from . import wizard


def uninstall_hook(env):
    """Devuelve los tipos de ausencia estándar de Odoo a su estado original."""
    env['hr.leave.type']._sv_set_generic_leave_types_active(True)
