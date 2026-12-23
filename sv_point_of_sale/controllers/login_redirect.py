from odoo.addons.web.controllers.home import Home
from odoo.http import request


class HomeCajaAsignada(Home):

    def _login_redirect(self, uid, redirect=None):
        """Un usuario con una sola caja asignada entra directo a su punto de venta."""
        # Al abrir el sitio sin sesión Odoo manda a /web/login?redirect=/odoo: eso
        # también cuenta como "sin destino" (un enlace a otra página sí se respeta).
        destino = (redirect or '').split('?')[0].rstrip('/')
        if destino in ('', '/odoo', '/web'):
            user = request.env['res.users'].sudo().browse(uid)
            if len(user.sv_pos_config_ids) == 1:
                return '/pos/ui?config_id=%d' % user.sv_pos_config_ids.id
        return super()._login_redirect(uid, redirect=redirect)
