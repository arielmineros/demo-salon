from odoo import models, fields


class ResCompanyComprasDte(models.Model):
    _inherit = "res.company"

    dte_compra_doc_factura_id = fields.Many2one(
        "odoosv.fiscal.document",
        string="Documento para DTE 01 (Factura)",
        domain="[('tipo_movimiento', '=', 'in_invoice')]",
        help="Tipo de documento que se asigna a las facturas de proveedor creadas desde un DTE tipo 01.",
    )
    dte_compra_doc_ccf_id = fields.Many2one(
        "odoosv.fiscal.document",
        string="Documento para DTE 03 (CCF)",
        domain="[('tipo_movimiento', '=', 'in_invoice')]",
        help="Tipo de documento que se asigna a las facturas de proveedor creadas desde un DTE tipo 03.",
    )
    dte_compra_tax_iva_id = fields.Many2one(
        "account.tax",
        string="IVA para compras DTE",
        domain="[('type_tax_use', '=', 'purchase'), ('company_id', '=', id)]",
        help="Vacío: se usa el 'Impuesto de IVA Compras' de la configuración de El Salvador.",
    )
    dte_compra_tax_percepcion_id = fields.Many2one(
        "account.tax",
        string="Percepción/Retención IVA para compras DTE",
        domain="[('type_tax_use', '=', 'purchase'), ('company_id', '=', id)]",
        help="Vacío: se usa el 'Impuesto de Perseccion (Compras)' de la configuración de El Salvador.",
    )

    def _dte_compra_tax_iva(self):
        self.ensure_one()
        return self.dte_compra_tax_iva_id or self.tax_iva_compras_id

    def _dte_compra_tax_percepcion(self):
        self.ensure_one()
        return self.dte_compra_tax_percepcion_id or self.tax_perceccion_id
