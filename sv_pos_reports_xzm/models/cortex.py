from odoo import fields, models, api


class CorteX(models.Model):
    _name = 'corte.x'
    _description = 'Corte X'
    _order = 'fecha desc, id desc'
    _inherit = ['portal.mixin', 'mail.thread', 'mail.activity.mixin', 'utm.mixin']

    name = fields.Char(string='Nombre', readonly=True)
    # name = fields.Char(string='Nombre', readonly=True)
    #RELACIONES
    account_move_id = fields.Many2one('account.move', string='Facturas de Clientes')
    pos_sesion_id = fields.Many2one('pos.session', string='Sesion de POS', readonly=True)
    cortez_id = fields.Many2one('corte.z', string='Corte Z', readonly=True)
    company_id = fields.Many2one('res.company', string='Compañía', readonly=True)

    #ENCABEZADO
    fecha = fields.Date(string='Fecha de corte', readonly=True)
    fecha_impresion = fields.Date(string='Fecha de impresion', readonly=True)
    config_id=fields.Many2one('pos.config',"punto de venta" )

    #FAC
    fact_total_num_desde = fields.Char('#Fac desde', readonly=True)
    fact_total_num_hasta = fields.Char('#Fac hasta', readonly=True)
    fact_vent_grav = fields.Float('FAC. Total ventas gravadas', readonly=True)
    fact_vent_exen = fields.Float('FAC. Total ventas exentas', readonly=True)
    fact_vent_nosj = fields.Float('FAC. Total ventas no sujetas', readonly=True)
    fact_total = fields.Float('Total de Facturas', readonly=True)
    fac_nogravado=fields.Float('ventas no gravadas(propinas)', readonly=True)
    total_contado=fields.Float('ventas no gravadas(propinas)', readonly=True)
    #CCF
    ccf_total_num_desde = fields.Char('#CCF desde', readonly=True)
    ccf_total_num_hasta = fields.Char('#CCF hasta', readonly=True)
    ccf_vent_grav = fields.Float('CCF. Total ventas gravadas', readonly=True)
    ccf_vent_exen = fields.Float('CCF. Total ventas exentas', readonly=True)
    ccf_vent_nosj = fields.Float('CCF. Total ventas no sujetas', readonly=True)
    ccf_total = fields.Float('Total de CCF', readonly=True)
    ccf_nogravado=fields.Float('ventas no gravadas(propinas)', readonly=True)
    total_tarjeta=fields.Float('Total Tarjeta', readonly=True)
    total_efectivo=fields.Float('Total efectivo', readonly=True)
    total_consumo_social = fields.Float('Área Social', readonly=True)
    total_consumo_junta = fields.Float('Consumo de Junta', readonly=True)
    total_consumo_escrutinio = fields.Float('Archivo de Escrutinio', readonly=True)
    total_consumo_comites = fields.Float('Consumo de Comités', readonly=True)
    total_empleado = fields.Float('Alimentación Empleados', readonly=True)
    

    #TK
    tk_total_num_desde = fields.Char('#TK desde', readonly=True)
    tk_total_num_hasta = fields.Char('#TK hasta', readonly=True)
    tk_vent_grav = fields.Float('TK. Total ventas gravadas', readonly=True)
    tk_vent_exen = fields.Float('TK. Total ventas exentas', readonly=True)
    tk_vent_nosj = fields.Float('TK. Total ventas no sujetas', readonly=True)
    tk_total = fields.Float('Total de TK', readonly=True)

    # NDC
    ndc_total_num_desde = fields.Char('#NDC  desde', readonly=True)
    ndc_total_num_hasta = fields.Char('#NDC hasta', readonly=True)
    ndc_vent_grav = fields.Float('NDC. Total ventas gravadas', readonly=True)
    ndc_vent_exen = fields.Float('NDC. Total ventas exentas', readonly=True)
    ndc_vent_nosj = fields.Float('NDC. Total ventas no sujetas', readonly=True)
    ndc_total = fields.Float('Total de NDC', readonly=True)

    total_credito = fields.Float('Total credito', readonly=True)
    total_contado = fields.Float('Total contado', readonly=True)
    facturas_rechazadas=fields.Many2many('account.move','cortex_account_move_rel','cortex_id','account_move_id',string='Facturas Rechazadas', store=False, compute='_compute_facturas_rechazadas')



    def name_cortex(self):
        for record in self:
            if not record.name:
                record.name = self.env['ir.sequence'].next_by_code('sv.CORTEX.model')
    def create(self, vals_list):
        result = super(CorteX, self).create(vals_list)
        return result

    def imprimir_cortex(self):
        self.ensure_one()
        return self.env.ref('sv_pos_reports_xzm.action_report_x').report_action(self)
        

    def _compute_facturas_rechazadas(self):
        for record in self:
            facturas_rechazadas = self.env['account.move'].search([('state', '=', 'posted'), ('pos_order_ids.session_id', '=', self.pos_sesion_id.id),('dte_estado','=','RECHAZADO')])
            record.facturas_rechazadas = facturas_rechazadas
            
