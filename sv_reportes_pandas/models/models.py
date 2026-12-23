from . import fields, models

class CustomReportMain(Model.models):
    _name = 'custom.report.main'
    _description = 'Custom Report Main'

    name = fields.Char('Nombre del reporte')