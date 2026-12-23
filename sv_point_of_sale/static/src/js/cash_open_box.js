import { patch } from "@web/core/utils/patch";
import { OpeningControlPopup } from "@point_of_sale/app/store/opening_control_popup/opening_control_popup";
import { onMounted } from "@odoo/owl";

patch(OpeningControlPopup.prototype, {
    setup() {
        super.setup();

        const defaultCash = this.env.utils.formatCurrency(
            this.pos.config.default_opening_cash || 57.15,
            false
        );
        
        this.state.openingCash = defaultCash;
        
        const today = new Date();
        const formattedDate = today.toLocaleDateString('es-ES', { 
            year: 'numeric', 
            month: '2-digit', 
            day: '2-digit' 
        });
        this.state.notes = `Apertura de caja ${formattedDate}`;

        // deshabilitar el campo
        onMounted(() => {
            setTimeout(() => {
                let inputElement = document.getElementById('opening_cash');
                

                if (!inputElement) {
                    inputElement = document.querySelector('input[id="opening_cash"]');
                }
                if (!inputElement) {
                    inputElement = document.querySelector('.opening-cash-input input');
                }
                
                if (inputElement) {
                    inputElement.setAttribute('readonly', 'readonly');
                    inputElement.setAttribute('disabled', 'disabled');
                    inputElement.style.backgroundColor = '#f0f0f0';
                    inputElement.style.cursor = 'not-allowed';
                    inputElement.style.opacity = '0.7';
                }
            }, 100);
        });
    },
    
    //esto evita que se modifique el campo
    handleInputChange() {
        // Restaurar el valor por defecto si intentan cambiarlo
        const defaultCash = this.env.utils.formatCurrency(
            this.pos.config.default_opening_cash || 50.0,
            false
        );
        this.state.openingCash = defaultCash;
        return;
    }
});