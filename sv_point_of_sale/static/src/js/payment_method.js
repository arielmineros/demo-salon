import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";

patch(PaymentScreen.prototype, {
    setup() {
        super.setup();
        this.tipo_documento('Factura');
        this.tipo_documento_factura = this.tipo_documento.bind(this, 'Factura');
        this.tipo_documento_credito = this.tipo_documento.bind(this, 'Crédito Fiscal');
    },
     


    tipo_documento(tipo) {
        if (!this.currentOrder) {
            console.error('No hay una orden actual');
            return;
        }

        this.currentOrder.factura = (tipo === 'Factura');
        this.currentOrder.ccf = (tipo === 'Crédito Fiscal');
        // Cambia los impuestos de las líneas según la posición fiscal del documento.
        this.currentOrder.sv_aplicar_fpos_documento();
         //console.log(this.currentOrder)

        //console.log('Estado actualizado:', this.currentOrder.factura, this.currentOrder.ccf);
        if (this.currentOrder.amount_total > 0) {
            if (!this.currentOrder.is_to_invoice()) {
                this.currentOrder.set_to_invoice(true);
                //console.log("⚠️ El valor 'to_invoice' estaba desactivado, se ha corregido a true.");
            }

            if (typeof this.currentOrder.save_to_db === 'function') {
                this.currentOrder.save_to_db();
            }

            if (this.env.pos && this.env.pos.trigger) {
                this.env.pos.trigger('change:order', this.currentOrder);
            }
        } else {
            this.currentOrder.set_to_invoice(false);
            // console.log("⚠️ El valor 'to_invoice' se ha desactivado porque el monto pagado es 0.");
        }



        this.render(true);
        //console.log(this.currentOrder);
    },
    async removeTipLine() {
        const order = this.pos.get_order();
        if (!order) {
            console.warn("No hay orden activa.");
            return;
        }

        const propinaId = order.config_id.producto_propina.id;
        const line = order.lines.find(
            l => (typeof l.product_id === 'object' ? l.product_id.id : l.product_id) === propinaId
        );

        if (!line) {
           /// console.log("No se encontró línea de propina en la orden.");
            return;
        }

        order.removeOrderline(line);
        //console.log("Propina eliminada de la orden.");
    },





    // async _finalizeValidation() {
    //     if (!this.currentOrder) {
    //         return super._finalizeValidation();
    //     }

    //     console.log('Finalizando validación de la orden:');

    //     const orderName = this.currentOrder.name;
    //     const factura = this.currentOrder.factura || false;
    //     const ccf = this.currentOrder.ccf || false;

    //     console.log('Finalizando validación con valores:', factura, ccf);

    //     const result = await super._finalizeValidation();

    //     if (orderName) {
    //         this._updateCustomFields(orderName, factura, ccf).catch(error => {
    //             console.error('Error al actualizar campos:', error);
    //         });
    //     }

    //     return result;
    // },
    // async _updateCustomFields(orderName, factura, ccf) {
    //     try {
    //         await new Promise(resolve => setTimeout(resolve, 300));

    //         const rpc = this.env.services?.rpc;

    //         // if (!rpc) {
    //         //     console.error("❌ Servicio RPC no está disponible en 'this.env.services'");
    //         //     return;
    //         // }

    //         const orders = await rpc({
    //             model: "pos.order",
    //             method: "search_read",
    //             args: [[["pos_reference", "=", orderName]], ["id"]],
    //             context: this.env.pos.user_context || {},
    //         });

    //         if (orders?.length > 0) {
    //             const orderId = orders[0].id;

    //             await rpc({
    //                 model: "pos.order",
    //                 method: "write",
    //                 args: [[orderId], { factura, ccf }],
    //                 context: this.env.pos.user_context || {},
    //             });

    //             console.log("✅ Campos actualizados correctamente");
    //         }
    //     } catch (error) {
    //         console.error("❌ Error en actualización:", error);
    //     }
    // }




});

