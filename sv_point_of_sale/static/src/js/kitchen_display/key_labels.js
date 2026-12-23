/** @odoo-module */

const NAMES = {
    ArrowLeft: "←",
    ArrowRight: "→",
    ArrowUp: "↑",
    ArrowDown: "↓",
    Enter: "Enter",
    NumpadEnter: "Num Enter",
    Escape: "Esc",
    Delete: "Supr",
    Backspace: "Retroceso",
    Space: "Espacio",
    Tab: "Tab",
    Insert: "Insert",
    Home: "Inicio",
    End: "Fin",
    PageUp: "Re Pág",
    PageDown: "Av Pág",
    NumpadAdd: "Num +",
    NumpadSubtract: "Num −",
    NumpadMultiply: "Num *",
    NumpadDivide: "Num /",
    NumpadDecimal: "Num .",
    Minus: "-",
    Equal: "=",
    Period: ".",
    Comma: ",",
};

/** Nombre corto y legible de una tecla (KeyboardEvent.code): "NumpadAdd" -> "Num +". */
export function keyLabel(code) {
    code = (code || "").trim();
    if (!code) {
        return "";
    }
    if (NAMES[code]) {
        return NAMES[code];
    }
    let match = /^Numpad(\d)$/.exec(code);
    if (match) {
        return `Num ${match[1]}`;
    }
    match = /^Key([A-Z])$/.exec(code);
    if (match) {
        return match[1];
    }
    match = /^Digit(\d)$/.exec(code);
    if (match) {
        return match[1];
    }
    return code;
}

/** "Numpad4,ArrowLeft" -> ["Numpad4", "ArrowLeft"] */
export function splitKeys(value) {
    return (value || "")
        .split(",")
        .map((code) => code.trim())
        .filter(Boolean);
}
