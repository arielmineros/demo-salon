import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";

patch(PaymentScreen.prototype, {

    async imprimirFacturaPreCuenta() {

        const order = this.pos.get_order();
        const data = order.export_for_printing();
        console.log("Imprimiendo Pre Cuenta DTE", data);
        const imprimir = this.dteExportData = await this.pos.orderExportForPrinting(order);
        console.log("Data DTE Exportada:", this.dteExportData);
        const baseUrl = this.dteExportData.base_url;




        console.log("Datos a imprimir:", data);
        const formatCurrency = (amount) => {
            return new Intl.NumberFormat('es-SV', { style: 'currency', currency: 'USD' }).format(amount);
        };

        const itemsHtml = (data.orderlines || []).map(line => {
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
                </div>
            `;
        }).join('');

        const taxHtml = (data.taxTotals?.subtotals || []).map(sub => {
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

        const paymentsHtml = (data.paymentlines || []).map(payment => {
            return `
                <div style="display:flex; justify-content:space-between; font-weight:bold; font-size:10px;margin-top: 5px;">
                    <span>${payment.name}</span>
                    <span style=" font-size:10px;">${formatCurrency(payment.amount)}</span>
                </div>
            `;
        }).join('');

        const orderChangeHtml = data.order_change > 0
            ? `
        <div style="display:flex; justify-content:space-between; font-weight:bold; font-size:10px; margin-top: 5px;">
            <span>CAMBIO</span>
            <span>${formatCurrency(data.order_change)}</span>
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
            margin: 10px 0;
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
       
        <img src="${baseUrl}/web/image?model=res.company&id=1&field=logo" alt="Logo" style="max-height:90px; margin-bottom:5px; display:block; margin-left:auto; margin-right:auto;"/>

        <div class="bold" style="font-size:14px;">${imprimir.headerData?.company?.name || ''}</div>
        <div class="section">${imprimir.headerData?.company?.phone || ''}</div>
        <div class="section"> ${imprimir.headerData?.company?.email || ''}</div>
        <div class="section">Servidor Por: ${imprimir.cashier || ''}</div>




      



        <div class="highlight-box">${imprimir.headerData?.trackingNumber || ''}</div>

    <div class="divider"></div>

    <!-- Líneas de productos -->
    ${itemsHtml}

    <div class="divider"></div>

    <!-- Impuestos -->

   

    <!-- Total -->
    <div style="display:flex; justify-content:space-between; font-weight:bold; font-size:12px;">
        <span>${data.label_total}</span>
        <span>${formatCurrency(data.amount_total)}</span>
    </div>


    <!-- Pagos -->
    ${paymentsHtml}

    <!-- Cambio -->
       ${orderChangeHtml}

    <div class="section text-center bold">
        ${data.name || ''}
    <div class="section">${imprimir.date || ''}</div>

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

    }


});


