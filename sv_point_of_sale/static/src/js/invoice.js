/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _invoiceOrder as originalInvoiceOrder } from "@point_of_sale/static/src/app/screens/ticket_screen/invoice_button/invoice_button.js";

patch(OrderReceipt.prototype, {
    async _invoiceOrder() {
        const order = this.props.order;
        if (!order) return;

        const orderId = order.id;

        if (this.isAlreadyInvoiced) {
            await this._downloadInvoice(orderId);
            this.props.onInvoiceOrder(orderId);
            return;
        }

        let partner = order.get_partner();
        if (!partner) {
            const _confirmed = await ask(this.dialog, {
                title: _t("Need customer to invoice"),
                body: _t("Do you want to open the customer list to select customer?"),
            });
            if (!_confirmed) return;

            partner = await makeAwaitable(this.dialog, PartnerList);
            if (!partner) return;
        }

        // Escribir en la orden con el partner y el campo 'ccf'
        await this.pos.data.ormWrite("pos.order", [orderId], {
            partner_id: partner.id,
            ccf: order.ccf || false,
        });
       // console.log("--------------------------------------------------------");

        // Confirmación antes de proceder con la factura
        const confirmed = await this.onWillInvoiceOrder(order, partner);
        if (!confirmed) return;

        // Llamar la función original para crear la factura
        await this.pos.data.silentCall("pos.order", "action_pos_order_invoice", [orderId]);

        // Descargar la factura
        await this._downloadInvoice(orderId);
        this.props.onInvoiceOrder(orderId);
    },
});
/** @odoo-module */

import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { ConnectionLostError } from "@web/core/network/rpc";
import { serializeDateTime } from "@web/core/l10n/dates";


patch(PaymentScreen.prototype, {
    setup() {
        super.setup(...arguments);
    },
    async _finalizeValidation() {
        if (this.currentOrder.is_paid_with_cash() || this.currentOrder.get_change()) {
            this.hardwareProxy.openCashbox();
        }

        this.currentOrder.date_order = serializeDateTime(luxon.DateTime.now());
        for (const line of this.paymentLines) {
            if (!line.amount === 0) {
                this.currentOrder.remove_paymentline(line);
            }
        }

        this.pos.addPendingOrder([this.currentOrder.id]);
        this.currentOrder.state = "paid";

        this.env.services.ui.block();
        let syncOrderResult;
        try {
            // 1. Save order to server.
            syncOrderResult = await this.pos.syncAllOrders({ throw: true });
            if (!syncOrderResult) {
                return;
            }

            // 2. Invoice.
            if (this.pos.config.allow_pdf_download && this.currentOrder.is_to_invoice()) {
                if (this.currentOrder.raw.account_move) {
                    await this.invoiceService.downloadPdf(this.currentOrder.raw.account_move);
                } else {
                    throw {
                        code: 401,
                        message: "Backend Invoice",
                        data: { order: this.currentOrder },
                    };
                }
            }
        } catch (error) {
            if (error instanceof ConnectionLostError) {
                this.pos.showScreen(this.nextScreen);
                Promise.reject(error);
            } else if (error instanceof RPCError) {
                this.currentOrder.state = "draft";
                handleRPCError(error, this.dialog);
            } else {
                throw error;
            }
            return error;
        } finally {
            this.env.services.ui.unblock();
        }

        // 3. Post process.
        const postPushOrders = syncOrderResult.filter((order) => order.wait_for_push_order());
        if (postPushOrders.length > 0) {
            await this.postPushOrderResolve(postPushOrders.map((order) => order.id));
        }

        await this.afterOrderValidation(!!syncOrderResult && syncOrderResult.length > 0);
    }
})
