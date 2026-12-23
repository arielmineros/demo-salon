import { ReceiptScreen } from "@point_of_sale/app/screens/receipt_screen/receipt_screen";
import { patch } from "@web/core/utils/patch";
import { useErrorHandlers, useTrackedAsync } from "@point_of_sale/app/utils/hooks";
import { AccountMoveService } from "@account/services/account_move_service";
import { isIosApp, isIOS } from "@web/core/browser/feature_detection";
import { useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

import { onMounted, onWillUnmount, useEffect } from "@odoo/owl";

// Facturas con una transmisión en curso: no se manda otra hasta que responda.
const dteEnviando = new Set();

patch(ReceiptScreen.prototype, {
    setup() {
        super.setup();
        this.dteExportData = null;
        this.parent_sv = null;
        this.pos_exportedDataFe = null;
        this.state = useState({ isLoadingDTE: true });

        // Impresión automática del DTE Ticket: cuando termina de cargar,
        // si la config del POS tiene "Imprimir recibos automáticamente".
        useEffect(
            (loading) => {
                const order = this.pos.get_order();
                if (loading || (!this.pos.config.iface_print_auto && !order?._dteReprint) || !order || order._dteAutoPrinted) {
                    return;
                }
                order._dteAutoPrinted = true;
                setTimeout(() => this.printScreenTicketOnPrinter(), 300);
            },
            () => [this.state.isLoadingDTE]
        );


        // Los listeners se quitan al cerrar la pantalla: si no, cada venta deja uno más y una
        // factura dispara una transmisión por cada recibo que se abrió en la sesión.
        const onExportForPrinting = (ev) => {
            //console.log('export for:', ev.detail);
            this.dteExportData = ev.detail;
        };
        const onFacturaDteReady = (ev) => {
            this.pos_exportedDataFe = ev.detail;
            //console.log('📦 DTE: datos de factura exportados', this.pos_exportedDataFe);
            //console.log(this.pos_exportedDataFe.invoice_id);
            this.AsynEnviarDte(this.pos_exportedDataFe.invoice_id);
        };
        window.addEventListener('pos_export_for_printing', onExportForPrinting);
        window.addEventListener('factura-dte-ready', onFacturaDteReady);
        onWillUnmount(() => {
            window.removeEventListener('pos_export_for_printing', onExportForPrinting);
            window.removeEventListener('factura-dte-ready', onFacturaDteReady);
        });



        onMounted(async () => {
            try {
                const order = this.pos.get_order();
                if (order?._dteReprint) {
                    await this._cargarFacturaReimpresion(order);
                }
                this.dteExportData = await this.pos.orderExportForPrinting(order);
                // console.log('DTE: datos exportados', this.dteExportData);
                // console.log('DTE: datos de factura exportados', this.pos_exportedDataFe);
                // console.log(this.parent_sv = await this.partnerfe(this.dteExportData.headerData.company.id));

                if (!this.dteExportData) {
                    console.warn('DTE: datos no disponibles, generando...');
                } else {
                    this.parent_sv = await this.partnerfe(this.dteExportData.headerData.company.id);

                }
                if (this.dteExportData && this.parent_sv && this.pos_exportedDataFe) {
                    this.state.isLoadingDTE = false;


                }
                if (this.state.isLoadingDTE == true) {
                    this.esperarValidacionDTE();
                }

            } catch (e) {
                console.error('❌ Error al obtener dteExportData:', e);
            }
        });



    },
    /** Reimpresión desde Pedidos: pide al servidor la factura del pedido (no se vuelve a transmitir). */
    async _cargarFacturaReimpresion(order) {
        try {
            const response = await fetch('/pos/custom/invoice_info', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ order_id: order.id }),
            });
            const result = await response.json();
            if (result.name) {
                this.pos_exportedDataFe = result;
                window.pos_exportedDataFe = result;
            } else {
                this.showNotification("⚠️ Este pedido no tiene factura para reimprimir.");
            }
        } catch (e) {
            console.error('❌ Error consultando la factura para reimprimir:', e);
        }
    },
    esperarValidacionDTE() {
        let segundosEsperados = 0;

        const intervalo = setInterval(() => {
            segundosEsperados += 1;

            if (this.dteExportData && this.parent_sv && this.pos_exportedDataFe) {
                this.state.isLoadingDTE = false;
                clearInterval(intervalo);
                console.log('✅ DTE listo');

            }

            if (segundosEsperados >= 10) {
                clearInterval(intervalo);
                console.warn('⚠️ Tiempo de espera agotado. DTE incompleto.');
            }

        }, 1000);
    },
    async AsynEnviarDte(invoice_id) {
        if (dteEnviando.has(invoice_id)) {
            return;
        }
        dteEnviando.add(invoice_id);
        console.log('📦 DTE: enviando datos de factura para generar DTE', invoice_id);

        try {
            const response = await fetch('/factura/generar_dte', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest'
                },
                body: JSON.stringify({ factura_id: invoice_id }),
            });

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const result = await response.json();

            if (result.success) {
                console.log('✅ DTE generado exitosamente:', result.message);

                if (result.dte_estado === 'PROCESADO') {
                    console.log('DTE generado exitosamente:', result);
                    this.showNotificationSuces("✅ La factura fue tramitada exitosamente.");

                } else if (result.dte_estado === 'RECHAZADO') {
                    console.warn('⚠️ DTE rechazado:', result.message || result.error);
                } else {
                    console.warn('⚠️ DTE generado, estado:', result.dte_estado);
                }
            } else {
                console.warn('⚠️ Error o factura ya tenía sello:', result.message || result.error);
                this.showNotification("⚠️ Error al generar el DTE: " + (result.message || result.error));
            }

        } catch (err) {
            //console.error('❌ Error al generar DTE:', err);

            //this.showNotification("❌ Error inesperado al generar el DTE.");
        } finally {
            dteEnviando.delete(invoice_id);
        }
    },

    showNotificationSuces(message) {
        this.env.services.notification.add(message, { type: "success" });
    },
    showNotification(message) {
        this.env.services.notification.add(message, { type: "danger" });
    },



    /**
     * Imprime por la impresora de tickets del POS (Epson / puente ESC/POS) el MISMO ticket
     * electrónico que se ve en pantalla. Devuelve true si se imprimió.
     */
    get dteCustomerName() {
        const order = this.pos.get_order();
        return order?.sv_customer_name || order?.get_partner()?.name || '';
    },
    _dteParseMoney(str) {
        const clean = String(str ?? '').replace(/[^\d,.-]/g, '');
        const idx = Math.max(clean.lastIndexOf('.'), clean.lastIndexOf(','));
        if (idx < 0) { return parseFloat(clean) || 0; }
        return parseFloat(clean.slice(0, idx).replace(/[.,]/g, '') + '.' + clean.slice(idx + 1)) || 0;
    },
    /** Notas de la línea para el ticket: "Sin: …", porciones, hielo y notas manuales (los extras ya salen aparte). */
    dteNoteParts(line) {
        return (line.internalNote || "")
            .split(/[;\n]/)
            .map((part) => part.trim())
            .filter((part) => part && !part.startsWith("+"));
    },

    // Precio mostrado en el ticket: el combo lleva el total de sus componentes
    // y cada componente sale en 0 (igual que en el POS).
    dteLinePrice(lines, index) {
        const line = lines[index];
        const fmt = (n) => this.env.utils.formatCurrency(n);
        if (line.comboParent) { return fmt(0); }
        // El precio del producto/combo sale sin extras: estos se muestran aparte
        // y se suman recién en el TOTAL.
        let extras = line.svExtrasAmount || 0;
        let total = this._dteParseMoney(line.price);
        let childrenTotal = 0;
        for (let i = index + 1; i < lines.length && lines[i].comboParent; i++) {
            childrenTotal += this._dteParseMoney(lines[i].price);
            extras += lines[i].svExtrasAmount || 0;
        }
        if (!total) { total = childrenTotal; }
        // Una línea negativa (la del descuento) se muestra tal cual: sin esto salía en $0.00.
        if (total < 0) { return fmt(total); }
        return fmt(Math.max(total - extras, 0));
    },
    // Precio unitario sin extras, coherente con el precio de la línea.
    dteLineUnitPrice(lines, index) {
        const line = lines[index];
        const base = this._dteParseMoney(this.dteLinePrice(lines, index));
        if (line.comboParent || base === this._dteParseMoney(line.price)) {
            return line.unitPrice;
        }
        const qty = parseFloat(String(line.qty).replace(',', '.')) || 1;
        return this.env.utils.formatCurrency(base / qty);
    },
    async printScreenTicketOnPrinter() {
        const hwPrinter = this.pos.hardwareProxy?.printer;
        const screenTicket = document.querySelector('.sv-dte-screen-ticket');
        if (!hwPrinter || !hwPrinter.printReceipt || !screenTicket || this.state.isLoadingDTE) {
            return false;
        }
        // Odoo arma la dirección con el protocolo de la página: en la demo (https)
        // sería https://localhost:8008 y el puente local solo habla http.
        // Chrome permite http://localhost aun desde una página https.
        if (/^https:\/\/(localhost|127\.0\.0\.1)(:|\/)/.test(hwPrinter.address || '')) {
            hwPrinter.address = hwPrinter.address.replace('https:', 'http:');
        }
        try {
            // En pantalla el ticket mide ~480 px y las letras son chicas: se amplía todo
            // (letras, márgenes e imágenes) para llenar los 576 puntos del papel de 80 mm.
            const factor = 2.3;
            const scale = (text) =>
                text
                    .replace(/(\d+(?:\.\d+)?)px/g, (_, n) => `${Math.round(parseFloat(n) * factor)}px`)
                    .replace(/\b(width|height)="(\d+)"/g, (_, k, n) => `${k}="${Math.round(parseInt(n, 10) * factor)}"`);
            const wrapper = document.createElement('div');
            wrapper.className = 'sv-dte-ticket';
            wrapper.style.cssText = "width: 576px; box-sizing: border-box; padding: 12px; background: #fff; color: #000; font-family: 'Montserrat', sans-serif; font-size: 26px;";
            // Los emojis no se imprimen en una térmica (salen como un cuadro).
            wrapper.innerHTML = scale(screenTicket.innerHTML).replace(/🧾\s*/g, '');
            await Promise.all(
                [...wrapper.querySelectorAll('img')].map((img) =>
                    img.complete ? null : new Promise((resolve) => { img.onload = img.onerror = resolve; })
                )
            );
            const result = await hwPrinter.printReceipt(wrapper);
            if (result?.successful) {
                return true;
            }
            this.showNotification('⚠️ No se pudo imprimir en la impresora de tickets.');
        } catch (error) {
            console.error('DTE: error al imprimir el ticket de pantalla', error);
        }
        return false;
    },

    async onClickPrintDte() {
        if (await this.printScreenTicketOnPrinter()) {
            return;
        }
        let receiptData = this.dteExportData;
        if (!receiptData) {
            const order = this.pos.get_order();
            // console.log('DTE: orden activa', order);
            if (!order) {
                //console.error('DTE: no hay orden activa');
                return;
            }
            //  console.log("order:", order);
            console.log(receiptData.orderlines);

            const datos = await this.pos.orderExportForPrinting(order, { dte: true });

            if (!datos) {
                //console.error('DTE: no se pudieron obtener los datos');
                return;
            }

            this.dteExportData = datos;
            receiptData = datos;
        }

        const parent_sv = await this.partnerfe(receiptData.headerData.company.id);
        this.parent_sv = parent_sv;
        const url_img_logo = this.dteExportData.base_url;

        //const parent_sv = this.partner;


        const formatCurrency = (amount) => {
            return new Intl.NumberFormat('es-SV', { style: 'currency', currency: 'USD' }).format(amount);
        };

        const itemsHtml = (receiptData.orderlines || []).map(line => {
            return `
                <div style="margin-bottom: 5px;">
                    <div style="display: flex; justify-content: space-between; font-size: 12px; font-weight: bold;">
                        <span>${line.productName}</span>
                        <span> ${line.price}</span>
                    </div>
                    <div style="font-size: 11px; color: #333; margin-top: 3px; display: flex; align-items: center;font-weight: bold;">
                        <span style="border: 1px solid #999; padding: 1px 4px; margin-right: 5px; font-weight: bold; font-size: 10px; color: #333;">${line.qty}</span>
                        <span style="font-weight: bold;">x  ${line.unitPrice} / ${line.unit}</span>
                    </div>
                    ${this.dteNoteParts(line).map(part => `<div style="font-size: 10px; margin-left: 15px; margin-top: 2px; font-weight: bold;">${part}</div>`).join('')}
                </div>
            `;
        }).join('');

        const taxHtml = (receiptData.taxTotals?.subtotals || []).map(sub => {
            const subRow = `
                <div style="display:flex; justify-content:space-between; font-size:12px; font-weight:bold; margin-bottom:2px;">
                    <span>${sub.name}</span>
                    <span>${formatCurrency(sub.base_amount_currency)}</span>
                </div>
            `;
            const groupsRows = (sub.tax_groups || []).map(g => `
                <div style="display:flex; justify-content:space-between; font-size:12px; margin-bottom:2px;">
                    <span>${g.group_name}</span>
                    <span>${formatCurrency(g.tax_amount_currency)}</span>
                </div>
            `).join('');
            return subRow + groupsRows;
        }).join('');

        const paymentsHtml = (receiptData.paymentlines || []).map(payment => {
            return `
                <div style="display:flex; justify-content:space-between; font-weight:bold; font-size:10px;margin-top: 5px;">
                    <span>${payment.name}</span>
                    <span style=" font-size:10px;">${formatCurrency(payment.amount)}</span>
                </div>
            `;
        }).join('');

        const orderChangeHtml = receiptData.order_change > 0
            ? `
        <div style="display:flex; justify-content:space-between; font-weight:bold; font-size:10px; margin-top: 5px;">
            <span>CAMBIO</span>
            <span>${formatCurrency(receiptData.order_change)}</span>
        </div>
    `
            : '';

        const htmlContent = `
<!DOCTYPE html>
<html>
<head>
    <title>Ticket DTE</title>
    <style>
        @page { size: 80mm auto; margin: 0; }
        body {
            font-family: Arial, sans-serif;
            padding: 10px;
            margin: 0;
            width: 76mm;
            font-size: 12px;
        }
        .divider {
            border-top: 1px dashed #000;
            margin: 4px 0;
        }
        .text-center {
            text-align: center;
        }
        .section {
            margin: 2px 0;
        }
        .bold {
            font-weight: bold;
        }
        .product-line {
            margin-bottom: 5px;
        }
        .product-line .header {
            display: flex;
            justify-content: space-between;
            font-size: 12px;
            font-weight: bold;
        }
        .product-line .details {
            font-size: 10px;
            color: #333;
            margin-top: 3px;
            display: flex;
            align-items: center;
        }
        .product-line .qty {
            border: 1px solid #999;
            padding: 1px 4px;
            margin-right: 5px;
            font-weight: bold;
        }
        .qr-box {
            text-align: center;
            margin-top: 10px;
        }
        .highlight-box {
            font-size: 30px;
            font-weight: bold;
            background-color: #f0f0f0;
            padding: 4px 0;
            margin: 6px 0;
            display: inline-block;
        }
    </style>
</head>
<body>
    <div class="text-center" style="margin-bottom:10px;">

              <img src="${url_img_logo}/web/image?model=res.company&id=1&field=logo" alt="Logo" style="max-height:60px; margin-bottom:5px; display:block; margin-left:auto; margin-right:auto;"/>

        <div class="bold" style="font-size:14px;">${receiptData.headerData?.company?.name || ''}</div>
        <div class="section">Tel.: ${receiptData.headerData?.company?.phone || ''}</div>
        <div class="section">${receiptData.headerData?.company?.email || ''}</div>
        <div class="section">Km. 10 1/2 Carretera al puerto</div>

        <div class="divider"></div>

        <div class="section"><strong>Fecha:</strong> ${receiptData.date || ''}</div>
        <div class="section"><strong>Numero de control:</strong> ${pos_exportedDataFe.uuid || ''}</div>
        <div class="section"><strong>Control:</strong> ${pos_exportedDataFe.control || ''}</div>

        <div class="qr-box">
            <img src="${pos_exportedDataFe.qr || ''}" width="90" height="90" />
        </div>
       <!-- <div class="qr-box">
            <span style="font-size: 10px;">QR PARA CONSULTA DE SU FACTURA EN LÍNEA</span>
            <img src="${pos_exportedDataFe.qr_invoice || ''}" width="125" height="125" />
        </div>-->

        <div class="section">Servidor: ${receiptData.cashier || ''}</div>
        <div class="section">Caja: ${this.pos.config.name || ''}</div>
        ${receiptData.headerData?.sv_order_type_label ? `<div class="bold" style="font-size:14px;">${receiptData.headerData.sv_order_type_label}</div>` : ''}

        <div class="highlight-box">${receiptData.headerData?.trackingNumber || ''}</div>
    </div>

    <div class="divider"></div>

    <!-- Líneas de productos -->
    ${itemsHtml}

    <div class="divider"></div>

    <!-- Impuestos -->

   

    <!-- Total -->
    <div style="display:flex; justify-content:space-between; font-weight:bold; font-size:12px;">
        <span>${receiptData.label_total}</span>
        <span>${formatCurrency(receiptData.amount_total)}</span>
    </div>


    <!-- Pagos -->
    ${paymentsHtml}

    <!-- Cambio -->
       ${orderChangeHtml}

    <div class="section text-center bold">
        ${receiptData.name || ''}
    </div>

</body>
</html>
`;


        const iframe = document.createElement('iframe');
        Object.assign(iframe.style, { position: 'absolute', width: '0', height: '0', border: 'none', visibility: 'hidden' });
        document.body.appendChild(iframe);

        const doc = iframe.contentWindow.document;
        doc.open(); doc.write(htmlContent); doc.close();

        setTimeout(() => {
            iframe.contentWindow.focus();
            iframe.contentWindow.print();
            setTimeout(() => document.body.removeChild(iframe), 500);
        }, 300);
    },

    async partnerfe(company_id) {
        try {
            const response = await fetch('/pos/custom/company_info', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ company_id }),
            });
            const data = await response.json();

            if (data.error) {
                console.error('Error del servidor:', data.error);
                return null;
            }

            return data.result;
        } catch (err) {
            console.error('Error en la solicitud:', err);
            return null;
        }
    },
    async downloadFactura() {
        const recordId = this.pos_exportedDataFe.invoice_id;
        const tipo_documento_id = this.pos_exportedDataFe.tipo_documento;
        let doc;

        if (tipo_documento_id == "01") {
            doc = "factura";
        } else if (tipo_documento_id == "03") {
            doc = "ccf";
        }

        //console.log('ID de la factura:', recordId);
        const url = `/account/descargar_factura/${recordId}/${doc}`;

        if (isIosApp() || isIOS()) {
            return await this.action.doAction({
                type: "ir.actions.act_url",
                url,
                target: "self",
            });
        }

        try {
            const xhr = new XMLHttpRequest();
            xhr.open('GET', url, true);
            xhr.responseType = 'blob';

            xhr.onload = function () {
                if (this.status === 200) {
                    const blob = new Blob([this.response], { type: 'application/pdf' });
                    const blobUrl = URL.createObjectURL(blob);

                    const iframe = document.createElement('iframe');
                    iframe.style.position = 'fixed';
                    iframe.style.right = '0';
                    iframe.style.bottom = '0';
                    iframe.style.width = '0';
                    iframe.style.height = '0';
                    iframe.style.border = '0';
                    iframe.src = blobUrl;

                    document.body.appendChild(iframe);

                    iframe.onload = function () {
                        setTimeout(() => {
                            try {
                                iframe.contentWindow.focus();
                                iframe.contentWindow.print();

                                const cleanupButton = document.createElement('button');
                                cleanupButton.textContent = 'Limpiar';
                                cleanupButton.style.position = 'fixed';
                                cleanupButton.style.bottom = '5px';
                                cleanupButton.style.right = '5px';
                                cleanupButton.style.zIndex = '9999';
                                cleanupButton.style.padding = '3px 6px';
                                cleanupButton.style.fontSize = '10px';
                                cleanupButton.style.backgroundColor = '#4CAF50';
                                cleanupButton.style.color = 'white';
                                cleanupButton.style.border = 'none';
                                cleanupButton.style.borderRadius = '2px';
                                cleanupButton.style.cursor = 'pointer';
                                cleanupButton.style.opacity = '0.7';

                                cleanupButton.onclick = function () {
                                    try {
                                        document.body.removeChild(iframe);
                                        document.body.removeChild(cleanupButton);
                                        URL.revokeObjectURL(blobUrl);
                                    } catch (e) {
                                        console.error('Error al limpiar:', e);
                                    }
                                };

                                document.body.appendChild(cleanupButton);

                            } catch (e) {
                                console.error('Error al imprimir:', e);

                                const pdfWindow = window.open(blobUrl, '_blank');
                                if (pdfWindow) {
                                    pdfWindow.addEventListener('load', function () {
                                        pdfWindow.print();
                                    });
                                } else {
                                    const link = document.createElement('a');
                                    link.href = blobUrl;
                                    link.download = `documento_${recordId}.pdf`;
                                    link.click();

                                    setTimeout(() => {
                                        document.body.removeChild(iframe);
                                        URL.revokeObjectURL(blobUrl);
                                    }, 1000);
                                }
                            }
                        }, 500);
                    };
                } else {
                    window.open(url, '_self');
                }
            };

            xhr.onerror = function () {
                console.error('Error al obtener el documento');
                window.open(url, '_self');
            };

            xhr.send();
        } catch (e) {
            console.error('Error general:', e);
            window.open(url, '_self');
        }
    },

});
