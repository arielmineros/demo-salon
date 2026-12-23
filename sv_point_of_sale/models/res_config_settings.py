from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    is_display_stock = fields.Boolean(related="pos_config_id.is_display_stock",
                                      string="Mostrar Stock en POS",
                                      readonly=False,
                                      help="Enable if you want to show the "
                                           "quantity of products.")
    is_restrict_product = fields.Boolean(
        related="pos_config_id.is_restrict_product",
        string="Restringir producto sin stock en POS", readonly=False,
        help="Enable if you want restrict of stock product from POS")
    stock_type = fields.Selection(related="pos_config_id.stock_type",
                                  string="Stock Type", readonly=False,
                                  help="In which quantity type you"
                                       "have to restrict and display in POS")
    stock_alert_user_ids = fields.Many2many(
        related="pos_config_id.stock_alert_user_ids",
        string="Avisar de ingredientes agotados a", readonly=False)
    kitchen_warn_minutes = fields.Integer(
        related="pos_config_id.kitchen_warn_minutes", readonly=False)
    kitchen_late_minutes = fields.Integer(
        related="pos_config_id.kitchen_late_minutes", readonly=False)
    sv_takeout_fee_product_id = fields.Many2one(
        related="pos_config_id.sv_takeout_fee_product_id", readonly=False)

