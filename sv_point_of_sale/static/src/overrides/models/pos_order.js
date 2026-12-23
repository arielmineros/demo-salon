import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { patch } from "@web/core/utils/patch";

patch(PosOrder.prototype, {
    setup() {
        super.setup(...arguments);
       // console.log(this.is_paid())
        if(this.config.default_partner_id && !this.partner_id && !this.uiState.locked){
            this.update({ partner_id: this.config.default_partner_id });
        }
    },

    /**
     * Posición fiscal según el tipo de documento elegido (Factura 01 / CCF 03),
     * igual que en la factura del backend: la del documento, si no la del
     * cliente y si no la de la caja.
     */
    sv_fpos_documento() {
        const posiciones = this.models["account.fiscal.position"];
        const codigo = this.ccf ? "03" : this.factura ? "01" : null;
        const mapa = this.config.sv_fpos_por_documento || {};
        let fpos = codigo && mapa[codigo] ? posiciones.get(mapa[codigo]) : undefined;
        if (!fpos && this.partner_id?.property_account_position_id) {
            fpos = posiciones.get(this.partner_id.property_account_position_id.id);
        }
        if (!fpos && this.config.default_fiscal_position_id) {
            fpos = posiciones.get(this.config.default_fiscal_position_id.id);
        }
        return fpos || false;
    },

    sv_aplicar_fpos_documento() {
        const fpos = this.sv_fpos_documento();
        if ((this.fiscal_position_id?.id || false) !== (fpos?.id || false)) {
            this.update({ fiscal_position_id: fpos });
        }
    },

    // Al cambiar el cliente Odoo pone la posición fiscal del cliente; si ya se
    // eligió el tipo de documento, se vuelve a aplicar la del documento.
    updatePricelistAndFiscalPosition(newPartner) {
        super.updatePricelistAndFiscalPosition(...arguments);
        if (this.factura || this.ccf) {
            this.sv_aplicar_fpos_documento();
        }
    },
});
