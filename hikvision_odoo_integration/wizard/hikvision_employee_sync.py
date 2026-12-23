# -*- coding: utf-8 -*-
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _name_tokens(name):
    """Words of a name in lower case and without accents."""
    name = unicodedata.normalize('NFKD', name or '')
    name = ''.join(char for char in name if not unicodedata.combining(char))
    return set(re.findall(r'\w+', name.lower()))


class HikvisionEmployeeSync(models.TransientModel):
    """Screen to link the users of a Hikvision device with Odoo employees."""

    _name = 'hikvision.employee.sync'
    _description = 'Hikvision Employee Synchronization'

    device_id = fields.Many2one(
        'hikvision.device', string='Dispositivo', required=True, readonly=True)
    line_ids = fields.One2many(
        'hikvision.employee.sync.line', 'wizard_id', string='Usuarios')

    @api.model
    def _open_for_device(self, device):
        """Read the device users, prefill the employees and open the screen."""
        users = device._get_device_users()
        if not users:
            raise UserError(_("El dispositivo %s no tiene usuarios registrados.") % device.name)
        users.sort(key=lambda user: (
            not user['number'].isdigit(),
            int(user['number']) if user['number'].isdigit() else 0,
            user['number'],
        ))

        Employee = self.env['hr.employee'].with_context(active_test=False)
        numbers = [user['number'] for user in users]
        holders = {
            employee.hikvision_number: employee
            for employee in Employee.search([('hikvision_number', 'in', numbers)])
        }

        # Name suggestions only among active employees without a Hikvision ID.
        free_employees = [
            (employee, _name_tokens(employee.name))
            for employee in self.env['hr.employee'].search([('hikvision_number', '=', False)])
        ]
        suggestions = {}
        for user in users:
            if user['number'] in holders:
                continue
            tokens = _name_tokens(user['name'])
            if not tokens:
                continue
            candidates = [emp for emp, emp_tokens in free_employees if tokens <= emp_tokens]
            exact = [emp for emp, emp_tokens in free_employees if tokens == emp_tokens]
            if len(candidates) == 1:
                suggestions[user['number']] = candidates[0]
            elif len(exact) == 1:
                suggestions[user['number']] = exact[0]
        # An employee suggested for two users is left for the user to choose.
        suggested = list(suggestions.values())
        suggestions = {
            number: employee for number, employee in suggestions.items()
            if suggested.count(employee) == 1
        }

        lines = []
        for user in users:
            number = user['number']
            linked = holders.get(number, Employee)
            lines.append((0, 0, {
                'sequence': int(number) if number.isdigit() else 0,
                'hikvision_number': number,
                'hikvision_name': user['name'],
                'linked_employee_id': linked.id,
                'employee_id': (linked or suggestions.get(number, Employee)).id,
            }))
        wizard = self.create({'device_id': device.id, 'line_ids': lines})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Sincronizar empleados con %s') % device.name,
            'res_model': self._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
            'context': {'dialog_size': 'extra-large'},
        }

    def action_confirm(self):
        """Save the Hikvision ID of every employee chosen on the screen."""
        self.ensure_one()
        chosen = self.line_ids.filtered('employee_id')
        repeated = chosen.employee_id.filtered(
            lambda emp: len(chosen.filtered(lambda line: line.employee_id == emp)) > 1)
        if repeated:
            raise UserError(_(
                "Cada empleado solo puede tener un ID de Hikvision. "
                "Estos empleados están elegidos en más de una fila:\n%s"
            ) % '\n'.join(repeated.mapped('name')))

        Employee = self.env['hr.employee'].with_context(active_test=False)
        holders = Employee.search([
            ('hikvision_number', 'in', self.line_ids.mapped('hikvision_number'))])
        linked = created = unlinked = 0

        # First free the IDs that change owner or are left without employee.
        for line in self.line_ids:
            for holder in holders.filtered(lambda emp: emp.hikvision_number == line.hikvision_number):
                if holder != line.employee_id:
                    holder.hikvision_number = False
                    if not line.employee_id and not line.create_employee:
                        unlinked += 1

        for line in self.line_ids:
            if line.employee_id:
                if line.employee_id.hikvision_number != line.hikvision_number:
                    line.employee_id.hikvision_number = line.hikvision_number
                    linked += 1
            elif line.create_employee:
                Employee.create({
                    'name': line.hikvision_name or line.hikvision_number,
                    'hikvision_number': line.hikvision_number,
                })
                created += 1

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Sincronización terminada'),
                'message': _('Vinculados: %(linked)s, creados: %(created)s, desvinculados: %(unlinked)s.',
                             linked=linked, created=created, unlinked=unlinked),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class HikvisionEmployeeSyncLine(models.TransientModel):
    """One user of the Hikvision device and the Odoo employee it belongs to."""

    _name = 'hikvision.employee.sync.line'
    _description = 'Hikvision Employee Synchronization Line'
    _order = 'sequence, hikvision_number, id'

    wizard_id = fields.Many2one(
        'hikvision.employee.sync', required=True, ondelete='cascade')
    sequence = fields.Integer()
    hikvision_number = fields.Char(string='ID Hikvision', readonly=True)
    hikvision_name = fields.Char(string='Nombre en Hikvision', readonly=True)
    linked_employee_id = fields.Many2one(
        'hr.employee', string='Vinculado actualmente', readonly=True)
    employee_id = fields.Many2one('hr.employee', string='Empleado en Odoo')
    create_employee = fields.Boolean(
        string='Crear nuevo',
        help="Crea un empleado nuevo en Odoo con el nombre que tiene en el Hikvision.")
    state = fields.Selection([
        ('linked', 'Ya vinculado'),
        ('link', 'Se vinculará'),
        ('create', 'Se creará'),
        ('unlink', 'Se desvinculará'),
        ('none', 'Sin vincular'),
    ], string='Estado', compute='_compute_state')

    @api.depends('employee_id', 'create_employee', 'linked_employee_id')
    def _compute_state(self):
        for line in self:
            if line.employee_id:
                line.state = 'linked' if line.employee_id == line.linked_employee_id else 'link'
            elif line.create_employee:
                line.state = 'create'
            elif line.linked_employee_id:
                line.state = 'unlink'
            else:
                line.state = 'none'

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            self.create_employee = False

    @api.onchange('create_employee')
    def _onchange_create_employee(self):
        if self.create_employee:
            self.employee_id = False
