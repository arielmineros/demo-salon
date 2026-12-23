# -*- coding: utf-8 -*-
# Asistente: reporte de faltas, vacaciones e incapacidades de los empleados
# incluidos en uno o más procesamientos de nómina.
from odoo import fields, models
from odoo.exceptions import UserError


class AusenciasReporteWizard(models.TransientModel):
    _name = 'sv.ausencias.reporte.wizard'
    _description = 'Asistente de reporte de faltas, vacaciones e incapacidades'

    payslip_run_ids = fields.Many2many(
        'hr.payslip.run', string='Procesamientos de nómina', required=True)
    incluir_faltas = fields.Boolean('Faltas', default=True)
    incluir_vacaciones = fields.Boolean('Vacaciones', default=True)
    incluir_incapacidades = fields.Boolean('Incapacidades', default=True)
    solo_aprobadas = fields.Boolean(
        'Solo aprobadas', default=True,
        help='Si se desmarca, se incluyen también las ausencias pendientes de aprobar.')

    def _categorias(self):
        categorias = []
        if self.incluir_faltas:
            categorias.append('falta')
        if self.incluir_vacaciones:
            categorias.append('vacacion')
        if self.incluir_incapacidades:
            categorias.append('incapacidad')
        return categorias

    def _ausencias(self):
        """Ausencias de los empleados de cada procesamiento que caen (aunque sea
        en parte) dentro del periodo de ese mismo procesamiento."""
        self.ensure_one()
        Leave = self.env['hr.leave']
        estados = ['validate'] if self.solo_aprobadas else ['validate', 'validate1', 'confirm']
        categorias = self._categorias()
        ausencias = Leave
        for corrida in self.payslip_run_ids:
            empleados = corrida.slip_ids.employee_id
            if not empleados or not corrida.date_start or not corrida.date_end:
                continue
            ausencias |= Leave.search([
                ('employee_id', 'in', empleados.ids),
                ('state', 'in', estados),
                ('sv_categoria', 'in', categorias),
                ('request_date_from', '<=', corrida.date_end),
                ('request_date_to', '>=', corrida.date_start),
            ])
        return ausencias

    def action_print(self):
        self.ensure_one()
        if not self._categorias():
            raise UserError('Seleccione al menos un tipo: faltas, vacaciones o incapacidades.')
        ausencias = self._ausencias()
        if not ausencias:
            raise UserError('No hay ausencias de los tipos elegidos en los procesamientos seleccionados.')
        return self.env.ref('sv_rrhh.sv_action_report_ausencias_empleado').report_action(
            ausencias, data={'ids': ausencias.ids, 'nominas': self.payslip_run_ids.mapped('name')})
