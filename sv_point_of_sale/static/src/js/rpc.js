/** @odoo-module **/

export async function fetchDteFactura(orderId, maxRetries = 10, delayMs = 5000) {
    let retries = 0;

    while (retries < maxRetries) {
        if (!orderId) {
            console.warn(`⚠️ Intento ${retries + 1}: La orden aún no tiene ID. Reintentando...`);
            await sleep(delayMs);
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
                return {
                    name: result.name,
                    uuid: result.uuid || '',
                    date: result.date_invoice || '',
                };
            } else {
                console.warn(`⛔️ No hay factura asociada aún. Reintentando...`);
            }
        } catch (e) {
            console.error("❌ Error consultando la factura:", e);
        }

        await sleep(delayMs);
        retries++;
    }

    console.error("❌ No se pudo obtener el número de factura tras varios intentos.");
    return null;
}

function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}
