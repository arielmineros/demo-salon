/** @odoo-module **/
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { patch } from "@web/core/utils/patch";

patch(PosOrder.prototype, {
    export_for_printing(baseUrl, headerData) {
        const result = super.export_for_printing(baseUrl, headerData);

        if (this.partner_id) {
            result.headerData.customer_name    = this.sv_customer_name || this.partner_id.name;
            result.headerData.customer_address = this.partner_id.contact_address;
            result.headerData.customer_mobile  = this.partner_id.mobile;
            result.headerData.customer_phone   = this.partner_id.phone;
            result.headerData.customer_email   = this.partner_id.email;
            result.headerData.customer_vat     = this.partner_id.vat;
        }
        
        


        return result;
    },

    // async fetchInvoiceNumberLater() {
    //     const order = this.currentOrder;
    //     const orderId = order?.id;
        

    //     if (!orderId) {
    //         console.warn("⚠️ La orden aún no tiene ID de backend para buscar factura");
    //         return;
    //     }
    //     console.log("------------------------------------------------------------------");
    //     console.log("🔖 Order ID en backend:", orderId);
    //     await new Promise(resolve => setTimeout(resolve, 10000));

    //     try {
    //         const response = await fetch('/pos/custom/invoice_info', {
    //             method: 'POST',
    //             headers: { 'Content-Type': 'application/json' },
    //             body: JSON.stringify({ order_id: orderId }),
    //         });

    //         const fetchResult = await response.json();
    //         if (fetchResult.name) {
    //             console.log("✅ Factura generada después de esperar:", fetchResult.name);
    //             this.invoice_number = fetchResult.name;
    //         } else {
    //             console.log("⛔️ No hay factura asociada después de esperar");
    //         }
    //     } catch (e) {
    //         console.error("❌ Error al obtener factura:", e);
    //     }
    // },
});
