from odoo import fields, models, api, _
from odoo.http import request

class ir_ui_menu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def search(self, args, offset=0, limit=None, order=None):
        ids = super(ir_ui_menu, self).search(args, offset=0, limit=None, order=order)
        user = self.env.user
        # Fuera de una petición web (consola, cron, actualización de módulos) no
        # hay cookie: se usa la empresa actual, igual que cuando falta la cookie.
        cookie_cids = request and request.httprequest.cookies.get('cids')
        cids = cookie_cids and int(cookie_cids.split('-')[0]) or self.env.company.id
        for menu_id in user.access_rights_management_ids.filtered(lambda line: cids in line.company_ids.ids).mapped('hide_menu_ids.menu_id'):
            menu_id = self.browse(menu_id)
            if menu_id in ids:
                ids = ids - menu_id
        if offset:
            ids = ids[offset:]
        if limit:
            ids = ids[:limit]
        return ids

    @api.model_create_multi
    def create(self, vals_list):
        res = super(ir_ui_menu, self).create(vals_list)
        menu_item_obj = self.env['menu.item']
        for record in res:
            menu_item_obj.create({'name':record.display_name,'menu_id':record.id})
        return res

    def unlink(self):
        menu_item_obj = self.env['menu.item']
        for record in self:
            menu_item_obj.search([('menu_id','=',record.id)]).unlink()
        return super(ir_ui_menu, self).unlink()

