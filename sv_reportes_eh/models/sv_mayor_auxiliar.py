# -*- coding: utf-8 -*-
"""Mayor Auxiliar (sv_reportes_pandas) en el visor interactivo eh.

Misma estructura que Consulta por Cuenta, pero para TODAS las cuentas con
movimientos; los apuntes de cada asiento incluyen sus contrapartidas y los
saldos se muestran en valor absoluto, como el Excel.
"""
from odoo import models

from odoo.addons.sv_reportes_pandas.models.reports.mayor_auxiliar import MayorAuxiliar

from .sv_handler_base import SV_UNSUPPORTED_OPTIONS


class SvMayorAuxiliarHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_mayor_auxiliar'
    _inherit = 'eh.account.dynamic.report.handler.sv_consulta_cuenta'
    _description = "Mayor Auxiliar (El Salvador)"

    REPORT_CODE = 'sv_mayor_auxiliar'
    REPORT_NAME = "Mayor Auxiliar"
    SV_REPORT_CLASS = MayorAuxiliar
    SV_WIZARD_REPORT_TYPE = 'mayor_auxiliar'
    _UNSUPPORTED_OPTION_KEYS = SV_UNSUPPORTED_OPTIONS  # sin selector de cuentas
    SV_REQUIERE_CUENTAS = False
    SV_SALDO_ABS = True
