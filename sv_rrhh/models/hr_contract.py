from odoo import fields, models


class HrContract(models.Model):
    _inherit = 'hr.contract'

    # om_hr_payroll no trae pago quincenal (dos veces al mes)
    schedule_pay = fields.Selection(
        selection_add=[('semi-monthly', 'Quincenal')],
        ondelete={'semi-monthly': 'set default'},
        default='semi-monthly')
    struct_id = fields.Many2one(
        default=lambda self: self.env.ref('sv_rrhh.structure_regular', raise_if_not_found=False))

    sv_housing_allowance = fields.Monetary(
        string="Viáticos (mensual)", tracking=True,
        help="Viáticos no gravados del mes; en planilla quincenal se paga la mitad en cada quincena. "
             "Se les retiene el bono renta (10 %) y entran en la base del aguinaldo y de las vacaciones.")
    sv_professional_services = fields.Boolean(
        string="Servicios profesionales (honorarios)", tracking=True,
        help="Sin relación de dependencia: no se descuenta ISSS ni AFP, no hay aportes patronales "
             "y la renta es una retención fija (10 %) sobre lo devengado en lugar de la tabla.")
