/** @odoo-module **/
// Gráfica de barras por mes para el Panel contable SV.
// Solo presentación: recibe la misma serie que antes usaba la gráfica de línea
// ([{date: "YYYY-MM-DD", value: Number}, ...]) y la dibuja como barras con
// líneas guía, etiquetas de mes y el valor al pasar el mouse.

import { Component } from "@odoo/owl";

const MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
const MESES_LARGO = [
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
];

// Redondea hacia arriba a un valor "bonito" (1, 2, 2.5, 5 × 10^n) para las guías.
function techoBonito(valor) {
    if (!(valor > 0)) return 0;
    const potencia = Math.pow(10, Math.floor(Math.log10(valor)));
    for (const m of [1, 2, 2.5, 5, 10]) {
        if (m * potencia >= valor) return m * potencia;
    }
    return 10 * potencia;
}

function compacto(valor) {
    const abs = Math.abs(valor);
    const signo = valor < 0 ? "-" : "";
    if (abs >= 1e6) return `${signo}$${(abs / 1e6).toFixed(abs >= 1e7 ? 0 : 1).replace(/\.0$/, "")}M`;
    if (abs >= 1e3) return `${signo}$${Math.round(abs / 1e3)}K`;
    return `${signo}$${Math.round(abs)}`;
}

export class SvBarChart extends Component {
    static template = "sv_reportes_eh.SvBarChart";
    static props = {
        series: {
            type: Array,
            element: { type: Object, shape: { date: String, value: Number } },
            optional: true,
        },
        formatLabel: { type: Function, optional: true },
        height: { type: Number, optional: true },
        tone: { type: String, optional: true },
    };
    static defaultProps = {
        series: [],
        height: 160,
        tone: "accent",
    };

    get hasData() {
        return Array.isArray(this.props.series) && this.props.series.length > 0;
    }

    formatValue(valor) {
        return this.props.formatLabel
            ? this.props.formatLabel(valor)
            : Number(valor || 0).toLocaleString();
    }

    get chart() {
        if (!this.hasData) return null;
        const serie = this.props.series;
        const valores = serie.map((p) => p.value || 0);
        const techo = techoBonito(Math.max(0, ...valores));
        const piso = -techoBonito(Math.abs(Math.min(0, ...valores)));
        const rango = techo - piso || 1;
        const cero = (-piso / rango) * 100; // % desde abajo
        const ultimo = serie.length - 1;

        const barras = serie.map((p, i) => {
            const v = p.value || 0;
            const alto = (Math.abs(v) / rango) * 100;
            const mes = Number((p.date || "").slice(5, 7)) || i + 1;
            return {
                key: p.date || String(i),
                mes: MESES[mes - 1] || "",
                mesLargo: MESES_LARGO[mes - 1] || "",
                valor: this.formatValue(v),
                negativo: v < 0,
                actual: i === ultimo,
                vacio: v === 0,
                estilo: v < 0
                    ? `bottom:${cero - Math.max(alto, 1.5)}%;height:${Math.max(alto, 1.5)}%;`
                    : `bottom:${cero}%;height:${Math.max(alto, v ? 1.5 : 0)}%;`,
            };
        });

        const guias = [];
        if (techo > 0) {
            guias.push({ key: "t", pos: 100, label: compacto(techo) });
            guias.push({ key: "m", pos: cero + (100 - cero) / 2, label: compacto(techo / 2) });
        }
        guias.push({ key: "0", pos: cero, label: "$0", cero: true });
        if (piso < 0) {
            // Si el piso queda muy pegado al cero, se dibuja la línea sin monto
            // para que las etiquetas no se encimen.
            guias.push({ key: "p", pos: 0, label: cero >= 14 ? compacto(piso) : "" });
        }

        const total = valores.reduce((a, b) => a + b, 0);
        let idxMax = 0;
        valores.forEach((v, i) => { if (v > valores[idxMax]) idxMax = i; });

        return {
            barras,
            guias,
            resumen: [
                { key: "actual", label: `Este mes (${barras[ultimo].mes})`, valor: this.formatValue(valores[ultimo]) },
                { key: "total", label: "Total del año", valor: this.formatValue(total) },
                { key: "max", label: `Más alto (${barras[idxMax].mes})`, valor: this.formatValue(valores[idxMax]) },
            ],
        };
    }
}
