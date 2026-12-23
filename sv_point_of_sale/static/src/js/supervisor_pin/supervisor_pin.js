/** @odoo-module */
/* global Sha1 */
import { _t } from "@web/core/l10n/translation";
import { NumberPopup } from "@point_of_sale/app/utils/input_popups/number_popup";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";

/**
 * Pide el PIN de un supervisor antes de una acción sensible. Supervisor = empleado de
 * "Empleados avanzados" de la caja (rol gerente de Punto de venta RRHH); su PIN es el mismo
 * con el que se identifica. Devuelve true si se puede continuar.
 * Sin Empleados activo en la caja, o si quien atiende ya es supervisor, no se pide nada.
 */
export async function supervisorAutoriza(pos, dialog, notification) {
    if (!pos.config.module_pos_hr || pos.get_cashier()?._role === "manager") {
        return true;
    }
    const pin = await makeAwaitable(dialog, NumberPopup, {
        formatDisplayedValue: (x) => x.replace(/./g, "•"),
        title: _t("PIN del supervisor"),
    });
    if (!pin) {
        return false;
    }
    const hash = Sha1.hash(pin);
    const supervisor = pos.models["hr.employee"].find(
        (emp) => emp._role === "manager" && emp._pin && emp._pin === hash
    );
    if (!supervisor) {
        notification.add(_t("PIN de supervisor incorrecto"), { type: "warning" });
        return false;
    }
    return true;
}
