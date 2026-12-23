import json
import logging

from odoo import http
from odoo.http import content_disposition, request

_logger = logging.getLogger(__name__)


class jsonController(http.Controller):

    @http.route([
        '/reporte/json/<string:reportname>',
        '/reporte/json/<string:reportname>/<string:docids>',
    ], type='http', auth='user', website=True, csrf=False)
    def reporte_json(self, reportname, docids=None, **kwargs):

        report_obj = request.env['ir.actions.report']
        context = dict(request.env.context)

        if docids:
            docids = [int(i) for i in docids.split(',') if i.isdigit()]
        else:
            docids = []

        if kwargs.get('options'):
            kwargs.update(json.loads(kwargs.pop('options')))
        if kwargs.get('context'):
            kwargs['context'] = json.loads(kwargs['context'])
            context.update(kwargs['context'])

        content = report_obj.with_context(context)._render_qweb_text(reportname, docids, data=kwargs)[0]

        headers = [
            ('Content-Type', 'application/json'),
            ('Content-Disposition', content_disposition('%s.json' % reportname)),
            ('Content-Length', str(len(content))),
        ]

        return request.make_response(content, headers=headers)
