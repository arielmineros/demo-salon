/** @odoo-module */
import { Component, useState, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { keyLabel, splitKeys } from "../kitchen_display/key_labels";

const MAX_KEYS = 3;
// Estas teclas solas no se pueden asignar: se espera a que se pulse otra.
const MODIFIERS = /^(Shift|Control|Alt|Meta|OS)(Left|Right)?$/;

/**
 * Campo de texto que guarda una o varias teclas ("Numpad4,ArrowLeft") y las
 * elige pulsándolas: "+ Agregar tecla" y luego la tecla que se quiere.
 */
export class SvKeyCapture extends Component {
    static template = "sv_point_of_sale.KeyCapture";
    static props = { ...standardFieldProps };

    setup() {
        this.state = useState({ capturing: false });
        this._onKey = this._onKey.bind(this);
        onWillUnmount(() => this.stop());
    }

    get codes() {
        return splitKeys(this.props.record.data[this.props.name]);
    }

    get canAdd() {
        return !this.props.readonly && !this.state.capturing && this.codes.length < MAX_KEYS;
    }

    label(code) {
        return keyLabel(code);
    }

    start() {
        if (this.props.readonly) {
            return;
        }
        this.state.capturing = true;
        // En la fase de captura, para que Odoo no use la tecla como atajo suyo.
        window.addEventListener("keydown", this._onKey, true);
    }

    stop() {
        this.state.capturing = false;
        window.removeEventListener("keydown", this._onKey, true);
    }

    _onKey(ev) {
        ev.preventDefault();
        ev.stopPropagation();
        if (!ev.code || MODIFIERS.test(ev.code)) {
            return;
        }
        this._save([...this.codes.filter((code) => code !== ev.code), ev.code]);
        this.stop();
    }

    remove(code) {
        this._save(this.codes.filter((c) => c !== code));
    }

    _save(codes) {
        this.props.record.update({ [this.props.name]: codes.join(",") });
    }
}

registry.category("fields").add("sv_key_capture", {
    component: SvKeyCapture,
    displayName: "Captura de teclas",
    supportedTypes: ["char"],
});
