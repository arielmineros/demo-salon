/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { supervisorAutoriza } from "../supervisor_pin/supervisor_pin";

/**
 * Abre el cajón portamonedas. Odoo lanza el aviso al puente de la impresora sin atrapar el error:
 * si el puente no responde (apagado, sin permiso del navegador) sale el diálogo "¡Uy!". Aquí el
 * fallo solo avisa con un mensaje.
 */
export function abrirCajonSeguro(hardwareProxy, notification, accion = false) {
    const printer = hardwareProxy.printer;
    if (!printer) {
        return hardwareProxy.openCashbox(accion);
    }
    const envio = printer.sendPrintingJob;
    const propio = Object.hasOwn(printer, "sendPrintingJob");
    printer.sendPrintingJob = async (...args) => {
        try {
            return await envio.apply(printer, args);
        } catch (error) {
            console.warn("No se pudo abrir el cajón:", error);
            notification.add(
                _t("No se pudo abrir el cajón. Revise que el puente de la impresora esté encendido."),
                { type: "warning" }
            );
        }
    };
    try {
        // El envío ocurre dentro de esta llamada, antes de restaurar el método original.
        hardwareProxy.openCashbox(accion);
    } finally {
        if (propio) {
            printer.sendPrintingJob = envio;
        } else {
            delete printer.sendPrintingJob;
        }
    }
}

// Botón "Abrir cajón" de la barra de botones (donde estaba "Nota de cocina"): se abre en cualquier momento con el PIN de un supervisor.
patch(ControlButtons.prototype, {
    async abrirCajonConPin() {
        if (!(await supervisorAutoriza(this.pos, this.dialog, this.notification))) {
            return;
        }
        abrirCajonSeguro(this.pos.hardwareProxy, this.notification, _t("Apertura manual del cajón"));
    },
});
