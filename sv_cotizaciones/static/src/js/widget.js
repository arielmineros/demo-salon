odoo.define('sv_cotizaciones.tax_totals_widget', function (require) {
'use strict';

var AbstractField = require('web.AbstractField');
var fieldRegistry = require('web.field_registry');
var QWeb = require('web.QWeb');

var CotizacionTaxTotalsWidget = AbstractField.extend({
    className: 'cotizacion_tax_totals',
    supportedFieldTypes: ['text'],
    
    init: function () {
        this._super.apply(this, arguments);
        this.totals = {};
    },

    _render: function () {
        var self = this;
        try {
            this.totals = this.value ? JSON.parse(this.value) : {};
        } catch (e) {
            this.totals = {};
        }
        
        this.$el.empty();
        this.$el.html(this._renderTotals());
    },

    _renderTotals: function () {
        var self = this;
        var $html = $('<div>');
        
        if (!this.totals.amount_untaxed && this.totals.amount_untaxed !== 0) {
            return $html;
        }
        
        // Subtotal sin impuestos
        var $untaxedRow = $('<div class="oe_subtotal_footer_separator">').append(
            $('<span>').text('Subtotal: '),
            $('<span class="float-right">').text(this.totals.formatted_amount_untaxed || '$ 0.00')
        );
        $html.append($untaxedRow);
        
        // Impuestos por grupo
        var groups = this.totals.groups_by_subtotal || {};
        Object.keys(groups).forEach(function(subtotalKey) {
            if (subtotalKey !== 'Untaxed Amount') return;
            
            var taxGroups = groups[subtotalKey] || {};
            Object.keys(taxGroups).forEach(function(groupKey) {
                var taxes = taxGroups[groupKey];
                if (!Array.isArray(taxes)) return;
                
                taxes.forEach(function(tax) {
                    var $taxRow = $('<div>').append(
                        $('<span>').text(tax.name + ': '),
                        $('<span class="float-right">').text(tax.formatted_amount || '$ 0.00')
                    );
                    $html.append($taxRow);
                });
            });
        });
        
        // Total final
        var $totalRow = $('<div class="oe_subtotal_footer_separator" style="font-weight: bold; border-top: 1px solid #ddd; padding-top: 5px; margin-top: 5px;">').append(
            $('<span>').text('Total: '),
            $('<span class="float-right">').text(this.totals.formatted_amount_total || '$ 0.00')
        );
        $html.append($totalRow);
        
        return $html;
    }
});

fieldRegistry.add('cotizacion_tax_totals', CotizacionTaxTotalsWidget);

return CotizacionTaxTotalsWidget;

});