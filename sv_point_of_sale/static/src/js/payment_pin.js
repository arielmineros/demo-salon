import { Component, useState, onMounted, onWillUnmount } from "@odoo/owl";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { supervisorAutoriza } from "./supervisor_pin/supervisor_pin";

/**
 * Componente modal numpad para ingresar PIN de método de pago.
 * Se usa vía useService("dialog") / this.dialog.add(PaymentPinDialog, { onClose }).
 */
export class PaymentPinDialog extends Component {
    static template = "sv_point_of_sale.PaymentPinDialog";
    static props = {
        close: Function,
        resolve: Function,
    };

    setup() {
        this.state = useState({ pin: "" });

        this._onKeyDown = (ev) => {
            ev.stopImmediatePropagation();
            if (ev.key >= "0" && ev.key <= "9") {
                ev.preventDefault();
                this.pressDigit(ev.key);
            } else if (ev.key === "Backspace") {
                ev.preventDefault();
                this.pressBackspace();
            } else if (ev.key === "Enter") {
                ev.preventDefault();
                this.confirm();
            } else if (ev.key === "Escape") {
                ev.preventDefault();
                this.cancel();
            }
        };

        this._onKeyUp = (ev) => {
            ev.stopImmediatePropagation();
            ev.preventDefault();
        };

        onMounted(() => {
            window.addEventListener("keydown", this._onKeyDown, { capture: true });
            window.addEventListener("keyup", this._onKeyUp, { capture: true });
        });

        onWillUnmount(() => {
            window.removeEventListener("keydown", this._onKeyDown, { capture: true });
            window.removeEventListener("keyup", this._onKeyUp, { capture: true });
        });
    }

    get pinDisplay() {
        return this.state.pin.replace(/./g, "●") || "─";
    }

    pressDigit(digit) {
        if (this.state.pin.length < 20) {
            this.state.pin += String(digit);
        }
    }

    pressBackspace() {
        this.state.pin = this.state.pin.slice(0, -1);
    }

    confirm() {
        this.props.resolve(this.state.pin);
        this.props.close();
    }

    cancel() {
        this.props.resolve(null);
        this.props.close();
    }
}

// ─── Patch PaymentScreen ────────────────────────────────────────────────────

patch(PaymentScreen.prototype, {
    /**
     * Intercepta addNewPaymentLine.
     * Si el método requiere PIN, muestra el modal antes de agregar.
     */
    async addNewPaymentLine(paymentMethod) {
        // Método con "PIN de supervisor" (ej. Total Alimentación): lo autoriza un supervisor.
        if (
            paymentMethod.requires_supervisor_pin &&
            !(await supervisorAutoriza(this.pos, this.dialog, this.env.services.notification))
        ) {
            return false;
        }
        if (!paymentMethod.requires_pin) {
            return super.addNewPaymentLine(paymentMethod);
        }

        const configPin = paymentMethod.payment_pin;
        if (!configPin) {
            this.dialog.add(AlertDialog, {
                title: "PIN no configurado",
                body: "Este método de pago requiere PIN pero no tiene ninguno asignado.",
            });
            return false;
        }

        const enteredPin = await new Promise((resolve) => {
            this.dialog.add(PaymentPinDialog, { resolve });
        });

        if (enteredPin === null) {
            return false;
        }

        if (enteredPin !== configPin) {
            this.dialog.add(AlertDialog, {
                title: "PIN incorrecto",
                body: "El PIN ingresado no es correcto.",
            });
            return false;
        }

        return super.addNewPaymentLine(paymentMethod);
    },
});
