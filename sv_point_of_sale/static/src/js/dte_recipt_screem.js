/** @odoo-module **/

import { ReceiptScreen } from "@point_of_sale/app/screens/receipt_screen/receipt_screen";
import { patch } from "@web/core/utils/patch";
import { useState, onMounted, onWillUnmount } from "@odoo/owl";

patch(ReceiptScreen.prototype, {
    setup() {
        super.setup();
        
        this.state = useState({
            isReceiptLoading: true,
            invoiceDataReceived: false,
            invoice: {}, 
            renderKey: 0,
        });

        const handler = (event) => {
            const data = event.detail;
            if (data) {
                this.state.invoice = data;
                this.state.invoiceDataReceived = true;
                this.state.isReceiptLoading = false;
                this.state.renderKey += 1; 
               // console.log("Datos recibidos:", data);
            }
        };

        onMounted(() => {
            window.addEventListener("factura-dte", handler);
        });

        onWillUnmount(() => {
            window.removeEventListener("factura-dte", handler);
        });
    },

   
});