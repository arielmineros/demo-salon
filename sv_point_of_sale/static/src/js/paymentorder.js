/** @odoo-module **/

import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

patch(PaymentScreen.prototype, {
    setup() {
        super.setup();

        this.orm = useService("orm");

        this.data = useState({
            invoice: {
                name: '',
                uuid: '',
                date: '',
            },
            ready: false,
        });
    },

    async afterOrderValidation(...args) {
        // Si la orden va facturada y hay impresora, el ticket que se imprime es el
        // DTE Ticket (lo imprime la pantalla de recibo al cargar los datos de la FE),
        // así que se omite la impresión automática del recibo estándar.
        const order = this.currentOrder;
        const skipNative = this.pos.config.iface_print_auto && order.is_to_invoice() &&
            this.pos.hardwareProxy?.printer && order.nb_print === 0;
        if (skipNative) {
            order.nb_print = 1;
        }
        try {
            return await super.afterOrderValidation(...args);
        } finally {
            if (skipNative) {
                order.nb_print = 0;
            }
        }
    },

    async _finalizeValidation(...args) {
        await super._finalizeValidation(...args);
        this.fechDteFactura();
        const order = this.currentOrder;
+       this.reloadProductStock(order);
        return;
    },

    async reloadProductStock(order) {
        try {
            console.log("������ Recargando stock para orden:", order);
            
            const orderLines = order.get_orderlines();
           // console.log("������ Líneas de orden:", orderLines);
            
            const productIds = [...new Set(orderLines.map(line => line.product_id.id))];
            
            if (productIds.length > 0) {
              // console.log("������ IDs de productos a actualizar:", productIds);
            //    console.log("������ Usando pos.data.read()...");
                
                // Usar pos.data en lugar de orm.call
                // El stock se lee de la ubicación de ESTA sucursal (sin esto,
                // sumaría las existencias de todas las bodegas de la compañía).
                const locationId = this.pos.config.picking_type_id?.pos_location_src_id || false;
                const updatedStock = await this.pos.data.call(
                    'product.product',
                    'read',
                    [productIds, ['qty_available', 'virtual_available']],
                    locationId ? { context: { location: locationId } } : {}
                );
                
               // console.log("✅ Stock actualizado desde servidor:", updatedStock);
                
                const productModel = this.pos.models['product.product'];
                for (const stockData of updatedStock) {
                    const product = productModel.get(stockData.id);
                    if (product) {
                        //console.log(`������ Actualizando ${product.display_name}: ${product.qty_available} → ${stockData.qty_available}`);
                        product.qty_available = stockData.qty_available;
                        product.virtual_available = stockData.virtual_available;
                    }
                }
                
                //console.log("✅ Stock recargado exitosamente");
            } else {
                console.log("⚠️ No hay productos para actualizar");
            }
        } catch (error) {
            console.error('❌ Error recargando stock:', error);
            console.error('❌ Detalles del error:', error.message, error.stack);
        }
    },

    async fechDteFactura(maxRetries = 10, delayMs = 5000) {
        let retries = 0;
        if (this.currentOrder.amount_total <= 0) {
            console.warn("⚠️ La orden no tiene monto total, no se puede generar factura.");
            this.data.ready = true;
            return;
        }

        while (retries < maxRetries) {
            const order = this.currentOrder;
            const orderId = order?.id;

            if (!orderId) {
                console.warn(`⚠️ Intento ${retries + 1}: La orden aún no tiene ID asignado. Reintentando...`);
                await this.sleep(delayMs);
                retries++;
                continue;
            }

            try {
                const response = await fetch('/pos/custom/invoice_info', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ order_id: orderId }),
                });

                const result = await response.json();

                if (result.name) {
                    this.data.invoice.name = result.name;
                    this.data.invoice.uuid = result.uuid || '';
                    this.data.invoice.date = result.date_invoice || '';
                    this.data.ready = true;
                    window.invoiceData = {
                      name: result.name,
                      uuid: result.uuid || '',
                      date: result.date_invoice || '',
                  };
                  window.pos_exportedDataFe = result;
                  window.dispatchEvent(new CustomEvent("factura-dte-ready", {detail:result}));
                  
                    


                    return;
                } else {
                    console.warn(`⛔️ No hay factura asociada aún. Reintentando...`);
                }
            } catch (e) {
                console.error("❌ Error consultando la factura:", e);
            }

            await this.sleep(delayMs);
            retries++;
        }

        console.error("❌ No se pudo obtener el número de factura tras varios intentos.");
    },

    sleep(ms) {
        return new Promise(resolve => setTimeout(resolve, ms));
    }
});
