from odoo import models, fields, api
from odoo.exceptions import UserError
class DonacionWizard(models.TransientModel):
    _name = 'sv_fe_donacion.wizard'
    _description = 'Wizard para crear documento de donación'

    move_id = fields.Many2one('account.move', string='Factura', required=True, readonly=True)
    fe_doc_asociado_id = fields.Many2one('sv_fe.docasociado', string="Documento Asociado", required=True)
    name = fields.Char(string="Identificación",  default='Nuevo')
    descripcion = fields.Char(string="Detalle")

    def crear_donacion(self):
        self.ensure_one()
        self.env['sv_fe.donacion_doc'].create({
            'move_id': self.move_id.id,
            'fe_doc_asociado_id': self.fe_doc_asociado_id.id,
            'name': self.name,
            'descripcion': self.descripcion,
        })
        return {'type': 'ir.actions.act_window_close'}
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = self.env['ir.sequence'].next_by_code('Donaciones_secuencia') or '/'
        return super().create(vals_list)
    
    def copy(self, default=None):
        default = dict(default or {})
        default['name'] = self.env['ir.sequence'].next_by_code('contingencia_secuencia') or '/'
        return super().copy(default)

class accountWizard(models.Model):
    _inherit='account.move'
    donacion_ids = fields.One2many('sv_fe_donacion.wizard', 'move_id', string="Donaciones")
    donacion_count = fields.Integer(string='Cantidad de Donaciones', compute='_compute_donacion_count')
    codigo_tipo_doc = fields.Char(related='tipo_documento_id.fe_tipo_doc_id.codigo', store=True)
    codigo_tipo_doc_bool=fields.Boolean(string='ocultar campos')
    
    @api.onchange('codigo_tipo_doc')
    def ocultar(self):
        for r in self:
            if r.codigo_tipo_doc=='15':
                r.codigo_tipo_doc_bool=True
            else:
                r.codigo_tipo_doc_bool=False


    @api.depends('donacion_ids')
    def _compute_donacion_count(self):
        for record in self:
            record.donacion_count = len(record.donacion_ids)
            
    def abrir_wizard_donacion(self):
        if self.sello:
            raise UserError('El Documento ya fue Tramitado')
        else:
            return {
            'name': 'Agregar Donación',
            'type': 'ir.actions.act_window',
            'res_model': 'sv_fe_donacion.wizard',  
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_move_id': self.id,
            }
        }
            
       

    def action_open_donaciones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Donaciones Asociadas',
            'res_model': 'sv_fe_donacion.wizard',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
        }
class sv_fe_donacion_doc(models.Model):
    _inherit='sv_fe.donacion_doc'
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = self.env['ir.sequence'].next_by_code('Donaciones_secuencia') or '/'
        return super().create(vals_list)
 