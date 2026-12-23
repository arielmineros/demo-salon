/** @odoo-module **/
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { ReceiptScreen } from "@point_of_sale/app/screens/receipt_screen/receipt_screen";
import { patch } from "@web/core/utils/patch";
import { onMounted } from "@odoo/owl";

patch(PosOrder.prototype, {
    export_for_printing(baseUrl, headerData) {
        const result = super.export_for_printing(baseUrl, headerData);
        // Odoo quita la nota interna del ticket; aquí se devuelve (sin los extras,
        // que ya salen aparte) para que se vea "Sin: …", las porciones y el hielo.
        const lines = this.getSortedOrderlines();
        result.orderlines.forEach((data, index) => {
            const note = (lines[index]?.getNote() || "")
                .split(/[;\n]/)
                .map((part) => part.trim())
                .filter((part) => part && !part.startsWith("+"))
                .join("\n");
            if (note) {
                data.internalNote = note;
            }
        });
        this.dteData = result;
        window.pos_exportedData = result;
        window.dispatchEvent(new CustomEvent('pos_export_for_printing', { detail: result }));
        return result;
    },
});

// patch(ReceiptScreen.prototype, {
//     setup() {
//         super.setup();

//         onMounted(() => {
//             try {
//                 const order = this.currentOrder;
//                 if (order) {
//                     const result = this.callExportForPrinting(order);
//                     return result;
//                 } else {
//                     console.warn('⚠️ No hay orden actual');
//                 }
//             } catch (e) {
//                 console.error('❌ Error al ejecutar export_for_printing automáticamente:', e);
//             }
//         });
//     },

//     callExportForPrinting(order) {
//         const baseUrl = this.env.session._base_url;
//         const headerData = typeof this.getReceiptHeaderData === 'function' ? this.getReceiptHeaderData(order) : {};
//         return order.export_for_printing(baseUrl, headerData);
//     },
// });
