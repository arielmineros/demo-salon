from odoo import fields, models, api
from datetime import datetime
from odoo.exceptions import AccessError, UserError, ValidationError

class CorteZ(models.Model):
    _name = 'corte.z'
    _description = 'Corte Z'
    _order = 'fecha desc, id desc'
    _inherit = ['portal.mixin', 'mail.thread', 'mail.activity.mixin', 'utm.mixin']

    name = fields.Char(string='Nombre', readonly=True, copy=False)
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('confirmed', 'Confirmado'),
        ('done', 'Finalizado')
    ], string='Estado', default='draft', tracking=True)

    # RELACIONES
    cortezm_id = fields.Many2one('corte.zm', string='Corte ZM', readonly=True)
    company_id = fields.Many2one('res.company', string='Compañía', readonly=True, default=lambda self: self.env.company)
    config_id = fields.Many2one('pos.config', string='Configuración POS', readonly=True)
    cortex_ids = fields.One2many('corte.x', 'cortez_id', string='Cortes X', readonly=True)

    # ENCABEZADO
    fecha = fields.Date(string='Fecha de corte Z', readonly=True, required=True)
    fecha_impresion = fields.Datetime(string='Fecha de impresión', readonly=True, default=fields.Datetime.now)

    # FAC - FACTURAS
    fact_total_num_desde = fields.Char('Factura desde', readonly=True, help='Número de factura inicial')
    fact_total_num_hasta = fields.Char('Factura hasta', readonly=True, help='Número de factura final')
    fact_vent_grav = fields.Monetary('FAC. Ventas gravadas', readonly=True, currency_field='currency_id')
    fact_vent_exen = fields.Monetary('FAC. Ventas exentas', readonly=True, currency_field='currency_id')
    fact_vent_nosj = fields.Monetary('FAC. Ventas no sujetas', readonly=True, currency_field='currency_id')
    fact_total = fields.Monetary('Total Facturas', readonly=True, currency_field='currency_id')
    fac_nogravado = fields.Monetary('FAC. No gravado', readonly=True, currency_field='currency_id')

    # CCF - CRÉDITOS FISCALES
    ccf_total_num_desde = fields.Char('CCF desde', readonly=True, help='Número de CCF inicial')
    ccf_total_num_hasta = fields.Char('CCF hasta', readonly=True, help='Número de CCF final')
    ccf_vent_grav = fields.Monetary('CCF. Ventas gravadas', readonly=True, currency_field='currency_id')
    ccf_vent_exen = fields.Monetary('CCF. Ventas exentas', readonly=True, currency_field='currency_id')
    ccf_vent_nosj = fields.Monetary('CCF. Ventas no sujetas', readonly=True, currency_field='currency_id')
    ccf_total = fields.Monetary('Total CCF', readonly=True, currency_field='currency_id')
    ccf_nogravado = fields.Monetary('CCF. No gravado', readonly=True, currency_field='currency_id')

    # NDC - NOTAS DE DÉBITO
    ndc_total_num_desde = fields.Char('NDC desde', readonly=True, help='Número de NDC inicial')
    ndc_total_num_hasta = fields.Char('NDC hasta', readonly=True, help='Número de NDC final')
    ndc_vent_grav = fields.Monetary('NDC. Ventas gravadas', readonly=True, currency_field='currency_id')
    ndc_vent_exen = fields.Monetary('NDC. Ventas exentas', readonly=True, currency_field='currency_id')
    ndc_vent_nosj = fields.Monetary('NDC. Ventas no sujetas', readonly=True, currency_field='currency_id')
    ndc_total = fields.Monetary('Total NDC', readonly=True, currency_field='currency_id')

    # TOTALES GENERALES
    total_credito = fields.Monetary('Total Crédito', readonly=True, currency_field='currency_id')
    total_contado = fields.Monetary('Total Contado', readonly=True, currency_field='currency_id')
    total_tarjeta = fields.Monetary('Total Tarjeta', readonly=True, currency_field='currency_id')
    total_efectivo = fields.Monetary('Total Efectivo', readonly=True, currency_field='currency_id')
    total_consumo_social = fields.Monetary('Área Social', readonly=True, currency_field='currency_id')
    total_consumo_junta = fields.Monetary('Consumo de Junta', readonly=True, currency_field='currency_id')
    total_consumo_escrutinio = fields.Monetary('Archivo de Escrutinio', readonly=True, currency_field='currency_id')
    total_consumo_comites = fields.Monetary('Consumo de Comités', readonly=True, currency_field='currency_id')
    
    # CAMPOS CALCULADOS
    currency_id = fields.Many2one('res.currency', string='Moneda', readonly=True, default=lambda self: self.env.company.currency_id)
    total_general = fields.Monetary('Total General', compute='_compute_total_general', currency_field='currency_id')
    total_gravado = fields.Monetary('Total Gravado', compute='_compute_totals', currency_field='currency_id')
    total_exento = fields.Monetary('Total Exento', compute='_compute_totals', currency_field='currency_id')
    total_no_sujeto = fields.Monetary('Total No Sujeto', compute='_compute_totals', currency_field='currency_id')

    
          

    @api.depends('fact_total', 'ccf_total', 'ndc_total')
    def _compute_total_general(self):
        for record in self:
            record.total_general = record.fact_total + record.ccf_total + record.ndc_total

    @api.depends('fact_vent_grav', 'ccf_vent_grav', 'ndc_vent_grav')
    def _compute_totals(self):
        for record in self:
            record.total_gravado = record.fact_vent_grav + record.ccf_vent_grav + record.ndc_vent_grav
            record.total_exento = record.fact_vent_exen + record.ccf_vent_exen + record.ndc_vent_exen
            record.total_no_sujeto = record.fact_vent_nosj + record.ccf_vent_nosj + record.ndc_vent_nosj

    def action_confirm(self):
        """Confirmar el corte Z"""
        for record in self:
            if record.state == 'draft':
                record.state = 'confirmed'
                if not record.name:
                    self.name_cortez()
                

    def action_done(self):
        """Finalizar el corte Z"""
        for record in self:
            if record.state == 'confirmed':
                record.state = 'done'

    def action_reset(self):
        """Resetear a borrador"""
        for record in self:
            if record.state in ['confirmed', 'done']:
                record.state = 'draft'

    def action_print_report(self):
        """Imprimir reporte del corte Z"""
        return self.env.ref('sv_pos_reports_xzm.action_report_z').report_action(self)
    def name_cortez(self):
        for record in self:
            if not record.name:
                record.name = self.env['ir.sequence'].next_by_code('sv.CORTEz.model')
