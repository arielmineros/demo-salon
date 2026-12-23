/** @odoo-module */
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { patch } from "@web/core/utils/patch";

// "Imprimir recibo" en Pedidos: si el pedido tiene factura, vuelve a imprimir el ticket DTE
// (se abre la pantalla de recibo del pedido, que arma el DTE y lo manda al puente).
patch(TicketScreen.prototype, {
    async print(order) {
        const facturado = order?.raw?.account_move || order?.account_move;
        if (!order || !facturado) {
            return super.print(...arguments);
        }
        order._dteReprint = true;
        order._dteAutoPrinted = false;
        this.pos.set_order(order);
        this.pos.showScreen("ReceiptScreen");
    },
});
