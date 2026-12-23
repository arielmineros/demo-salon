# -*- coding: utf-8 -*-
from odoo import models

class CustomMailTemplate(models.Model):
    _inherit = 'mail.template'

    def _generate_template_attachments(self, res_ids, render_fields, render_results=None):
        """ Sobreescritura completa para cambiar extensiones .txt/.text a .json """
        self.ensure_one()
        if render_results is None:
            render_results = {}

        super_results = super(CustomMailTemplate, self)._generate_template_attachments(res_ids, render_fields, render_results)
        if res_ids and 'report_template_ids' in render_fields and self.report_template_ids:
            for res_id in res_ids:
                record = self.env[self.model].browse(res_id)
                values = super_results.setdefault(res_id, {})

                if 'report_template_ids' in render_fields and self.report_template_ids:
                    for i, (report_name, report_content) in enumerate(values.get('attachments', [])):
                        report = self.report_template_ids[i]
                        if report.report_type in ['qweb-html', 'qweb-pdf']:
                            report_format = 'pdf'  
                        else:
                            report_format = report.report_type.split('-')[-1]

                        extension_map = {
                            'txt': '.json',
                            'text': '.json',  
                            'pdf': '.pdf',
                            'html': '.html'
                        }
                        
                        extension = extension_map.get(report_format, f".{report_format}")
                        
                        if report_name.endswith(('.txt', '.text')):
                            base_name = report_name.rsplit('.', 1)[0]
                            new_name = f"{base_name}{extension}"
                        else:
                            new_name = report_name if report_name.endswith(extension) else f"{report_name}{extension}"
                        
                        values['attachments'][i] = (new_name, report_content)

        return super_results