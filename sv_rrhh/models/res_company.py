from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    sv_isss_employer_number = fields.Char(string="Número patronal ISSS")
    sv_insaforp_applies = fields.Boolean(
        string="Cotiza INSAFORP", default=True,
        help="Aplica el aporte patronal a INSAFORP (empresas con 10 o más empleados).")

    # Firmas de la planilla (Elaborado por / Revisado por / Autorizado por)
    sv_payroll_prepared_name = fields.Char(string="Elaborado por")
    sv_payroll_prepared_job = fields.Char(string="Cargo (elaborado por)")
    sv_payroll_reviewed_name = fields.Char(string="Revisado por")
    sv_payroll_reviewed_job = fields.Char(string="Cargo (revisado por)")
    sv_payroll_authorized_name = fields.Char(string="Autorizado por")
    sv_payroll_authorized_job = fields.Char(string="Cargo (autorizado por)")
