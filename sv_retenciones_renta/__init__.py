# -*- coding: utf-8 -*-
from . import models
from . import reports
from . import wizard


def post_init_hook(env):
    """Valores por defecto de la configuración en todas las compañías: reglas salariales de sv_rrhh,
    tipos de retención de nómina y código de país MH de El Salvador. Solo llena lo que está vacío."""
    env['res.company'].search([])._sv_ret_apply_defaults()
