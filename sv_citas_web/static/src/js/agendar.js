/** @odoo-module **/

import publicWidget from "@web/legacy/js/public/public_widget";

// Tira de días: centra el día elegido y la desplaza con las flechas.
publicWidget.registry.SvCitasDias = publicWidget.Widget.extend({
    selector: ".o_sv_dias",
    events: { "click .o_sv_dias_mover": "_onMover" },

    start() {
        this.tira = this.el.querySelector(".o_sv_dias_tira");
        const elegido = this.tira.querySelector("[aria-current]");
        if (elegido) {
            this.tira.scrollLeft =
                elegido.offsetLeft - (this.tira.clientWidth - elegido.offsetWidth) / 2;
        }
        return this._super(...arguments);
    },

    _onMover(ev) {
        const sentido = Number(ev.currentTarget.dataset.sentido);
        this.tira.scrollBy({ left: sentido * this.tira.clientWidth * 0.8 });
    },
});
