/** @odoo-module */

import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { patch } from "@web/core/utils/patch";

patch(ProductScreen.prototype, {
    setup() {
        super.setup();
    },

    async EnviarAcocina() {
        const order = this.pos.get_order();
        //console.log("Orden actual:", order);

        if (!order) return;

        const lines = order.get_orderlines();
        const idsPermitidos = this.pos.config.categorias_permitidas_ids || [];

        const productos_nuevos = [];
        const productos_enviados = [];

        lines.forEach(line => {
            // Si la linea es una linea hija dentro de un combo, la omitimos como item independiente
            const isChild = Boolean(line.combo_parent_id);
            if (isChild) {
                return;
            }

            const product = line.get_product();

            // Los servicios (cargos por delivery o empaque) no se cocinan
            if (product.type === 'service') {
                return;
            }

            // Filtrar por categoría
            if (!idsPermitidos.some(categ => categ.id === (product.categ_id.id || null))) {
                return;
            }

            const qty_total = line.get_quantity();
            const qty_sent = line.cantidad_enviada_cocina || 0;
            const qty_pending = qty_total - qty_sent;

            const posCateg = product.pos_categ_ids?.at(-1);

            // Buscar lineas hijas del combo si existen
            // En Odoo 18 combo_line_ids / combo_parent_id son registros, no ids
            const childLines = line.combo_line_ids?.length
                ? [...line.combo_line_ids]
                : lines.filter(l => l !== line && l.combo_parent_id === line);
            const combo_details = childLines.map(c => {
                let name = c.get_full_product_name() || c.get_product().display_name;
                if (c.note) {
                    name += ` (${c.note})`;
                }
                return name;
            });

            // Cada componente lleva su propia categoria para que llegue a la
            // estacion que lo prepara (hamburguesas, papas, bebidas, etc.)
            const combo_components = childLines.map((c, i) => {
                const cProduct = c.get_product();
                const cCateg = cProduct.pos_categ_ids?.at(-1);
                return {
                    name: combo_details[i],
                    category_name: cCateg?.name || cProduct.categ_id?.name || '',
                };
            });

            const baseItem = {
                nombre: line.get_full_product_name(),
                linea_original: line,
                child_lines: childLines,
                combo_details: combo_details,
                combo_components: combo_components,
                categoria: posCateg?.name || product.categ_id.name || 'Sin categoría',
                id_categ: posCateg?.id || product.categ_id.id || null,
                notas: line.note || '',
            };

            if (qty_pending > 0) {
                productos_nuevos.push({
                    ...baseItem,
                    cantidad: qty_pending,
                    es_nuevo: true
                });
            }

            if (qty_sent > 0) {
                productos_enviados.push({
                    ...baseItem,
                    cantidad: qty_sent,
                    es_nuevo: false
                });
            }
        });

        // console.log("Productos nuevos (Delta):", productos_nuevos);
        // console.log("Productos ya enviados:", productos_enviados);

        if (productos_nuevos.length === 0 && productos_enviados.length === 0) {
            this.mostrarAlerta("Envío a cocina", "No hay productos para enviar a cocina según las categorías permitidas.");
            return;
        }

        // Mostrar modal HTML puro (siempre)
        this.mostrarModalReporte(order, productos_nuevos, productos_enviados);
    },

    mostrarModalReporte(order, productosNuevos, productosEnviados) {
        let currentNuevos = [...productosNuevos];
        let currentEnviados = [...productosEnviados];
        
        const renderModalContent = () => {
            const htmlTicket = this.generarHTMLReporte(order, currentNuevos);
            
            let enviadosHTML = '';
            if (currentEnviados && currentEnviados.length > 0) {
                let filas = '';
                currentEnviados.forEach((p, index) => {
                    filas += `
                        <tr style="border-bottom: 1px solid #eee;">
                            <td style="padding: 8px; color: #666;">${p.cantidad}</td>
                            <td style="padding: 8px; color: #666;">${p.nombre}</td>
                            <td style="padding: 8px; color: #666;">${p.categoria}</td>
                            <td style="padding: 8px; text-align: center;">
                                <button class="btn-reagregar" data-index="${index}" style="
                                    cursor: pointer; 
                                    background: #eff6ff; 
                                    border: 1px solid #bfdbfe; 
                                    color: #2563eb; 
                                    border-radius: 4px; 
                                    padding: 4px 8px;
                                    font-size: 12px;
                                    font-weight: bold;
                                    transition: all 0.2s;
                                " title="Re-imprimir este producto">
                                    Agregar
                                </button>
                            </td>
                        </tr>
                    `;
                });

                enviadosHTML = `
                    <div style="margin-top: 30px; border-top: 2px dashed #ccc; padding-top: 20px;">
                        <h3 style="font-size: 16px; color: #666; margin-bottom: 10px;">Productos ya enviados (historial)</h3>
                        <table style="width: 100%; border-collapse: collapse; font-size: 14px; background: #f5f5f5; border-radius: 6px;">
                            <thead>
                                <tr style="background: #e0e0e0; text-align: left;">
                                    <th style="padding: 8px; border-radius: 6px 0 0 0;">Cant.</th>
                                    <th style="padding: 8px;">Producto</th>
                                    <th style="padding: 8px;">Cat.</th>
                                    <th style="padding: 8px; border-radius: 0 6px 0 0; text-align: center;">Acción</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${filas}
                            </tbody>
                        </table>
                    </div>
                `;
            } else {
                enviadosHTML = `
                    <div style="margin-top: 30px; padding: 20px; text-align: center; color: #999; border: 1px dashed #ccc; border-radius: 6px;">
                        No hay productos en el historial de envíos.
                    </div>
                `;
            }
            
            return { htmlTicket, enviadosHTML };
        };

        // Crear estructura base del modal
        const modalHTML = `
            <div id="kitchen-modal-overlay" style="
                position: fixed;
                top: 0;
                left: 0;
                width: 100%;
                height: 100%;
                background: rgba(0, 0, 0, 0.5);
                z-index: 10000;
                display: flex;
                justify-content: center;
                align-items: center;
                animation: fadeIn 0.2s;
            ">
                <div style="
                    background: white;
                    border-radius: 8px;
                    box-shadow: 0 4px 20px rgba(0,0,0,0.15);
                    max-width: 900px;
                    width: 95%;
                    max-height: 95vh;
                    display: flex;
                    flex-direction: column;
                    animation: slideUp 0.2s;
                ">
                    <!-- Header -->
                    <div style="
                        padding: 24px 32px;
                        border-bottom: 1px solid #e5e7eb;
                        background: #f9fafb;
                        border-radius: 8px 8px 0 0;
                    ">
                        <h2 style="
                            margin: 0;
                            color: #111827;
                            font-size: 24px;
                            font-weight: 600;
                            text-align: left;
                        ">Vista Previa - Orden de Cocina</h2>
                    </div>
                    
                    <!-- Body con scroll -->
                    <div id="kitchen-modal-body" style="
                        padding: 32px;
                        overflow-y: auto;
                        flex: 1;
                        background: white;
                    ">
                        <!-- Contenido dinámico aquí -->
                    </div>
                    
                    <!-- Footer con botones -->
                    <div style="
                        padding: 20px 32px;
                        border-top: 1px solid #e5e7eb;
                        display: flex;
                        justify-content: flex-end;
                        gap: 12px;
                        background: #f9fafb;
                        border-radius: 0 0 8px 8px;
                    ">
                        <button id="kitchen-modal-cancel" style="
                            padding: 10px 24px;
                            font-size: 15px;
                            font-weight: 500;
                            border: 1px solid #d1d5db;
                            background: white;
                            color: #374151;
                            border-radius: 6px;
                            cursor: pointer;
                            transition: all 0.2s;
                        ">
                            Cancelar
                        </button>
                        <button id="kitchen-modal-screen" style="
                            padding: 10px 24px;
                            font-size: 15px;
                            font-weight: 500;
                            border: none;
                            background: #2e8b57;
                            color: white;
                            border-radius: 6px;
                            cursor: pointer;
                            transition: all 0.2s;
                        ">
                            Enviar a pantalla
                        </button>
                        <button id="kitchen-modal-print" style="
                            padding: 10px 24px;
                            font-size: 15px;
                            font-weight: 500;
                            border: none;
                            background: #111827;
                            color: white;
                            border-radius: 6px;
                            cursor: pointer;
                            transition: all 0.2s;
                        ">
                            Imprimir
                        </button>
                    </div>
                </div>
            </div>
            
            <style>
                @keyframes fadeIn {
                    from { opacity: 0; }
                    to { opacity: 1; }
                }
                
                @keyframes slideUp {
                    from { transform: translateY(20px); opacity: 0; }
                    to { transform: translateY(0); opacity: 1; }
                }
                
                #kitchen-modal-cancel:hover {
                    background: #f3f4f6;
                    border-color: #9ca3af;
                }
                
                #kitchen-modal-print:hover {
                    background: #1f2937;
                }
                
                .btn-reagregar:hover {
                    background: #dbeafe !important;
                    border-color: #93c5fd !important;
                }

                #kitchen-modal-body::-webkit-scrollbar {
                    width: 6px;
                }
                
                #kitchen-modal-body::-webkit-scrollbar-track {
                    background: transparent;
                }
                
                #kitchen-modal-body::-webkit-scrollbar-thumb {
                    background: #d1d5db;
                    border-radius: 3px;
                }
                
                #kitchen-modal-body::-webkit-scrollbar-thumb:hover {
                    background: #9ca3af;
                }
            </style>
        `;
        
        // Insertar modal en el DOM
        const modalContainer = document.createElement('div');
        modalContainer.innerHTML = modalHTML;
        document.body.appendChild(modalContainer);
        
        // Referencias DOM
        const modalBody = document.getElementById('kitchen-modal-body');
        const cancelBtn = document.getElementById('kitchen-modal-cancel');
        const screenBtn = document.getElementById('kitchen-modal-screen');
        const printBtn = document.getElementById('kitchen-modal-print');
        const overlay = document.getElementById('kitchen-modal-overlay');
        
        // Función para actualizar la vista y listeners
        const updateView = () => {
            const { htmlTicket, enviadosHTML } = renderModalContent();
            modalBody.innerHTML = htmlTicket + enviadosHTML;
            
            // Re-asignar listeners a botones de re-agregar
            const reAddButtons = document.querySelectorAll('.btn-reagregar');
            reAddButtons.forEach(btn => {
                btn.addEventListener('click', (e) => {
                    const index = parseInt(e.target.closest('button').dataset.index);
                    const item = currentEnviados[index];
                    
                    // Mover de enviados a nuevos
                    currentEnviados.splice(index, 1);
                    currentNuevos.push(item);
                    
                    // Actualizar vista
                    updateView();
                });
            });
        };

        // Render inicial
        updateView();
        
        const cerrarModal = () => {
            if (modalContainer && modalContainer.parentNode) {
                modalContainer.parentNode.removeChild(modalContainer);
            }
        };
        
        cancelBtn.addEventListener('click', cerrarModal);
        
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) {
                cerrarModal();
            }
        });
        
        printBtn.addEventListener('click', () => {
            // Generar reporte final con el estado actual de currentNuevos
            const finalHTML = this.generarHTMLReporte(order, currentNuevos);
            this.imprimirReporte(finalHTML);
            this.marcarProductosEnviados(currentNuevos);
            cerrarModal();
        });

        screenBtn.addEventListener('click', async () => {
            await this.enviarAPantallaCocina(order, currentNuevos);
            this.marcarProductosEnviados(currentNuevos);
            cerrarModal();
        });
    },

    async enviarAPantallaCocina(order, productos) {
        if (!productos || productos.length === 0) {
            return;
        }
        const posReference = order.pos_reference || order.name || order.uid;
        const items = productos.map(p => ({
            product_name: p.nombre,
            quantity: p.cantidad,
            category_name: p.categoria,
            notes: p.notas,
            combo_details: p.combo_details && p.combo_details.length ? p.combo_details.join('\n') : false,
            combo_components: p.combo_components || [],
        }));
        const partnerName = order.sv_customer_name || order.get_partner()?.name || null;
        try {
            await this.pos.data.call('pos.kitchen.ticket', 'create_from_pos', [
                this.pos.config.id,
                String(posReference),
                items,
                partnerName,
                order.sv_order_type || 'dine_in',
            ]);
        } catch (error) {
            console.error('Error enviando a la pantalla de cocina:', error);
            this.mostrarAlerta('Pantalla de cocina', 'No se pudo enviar el pedido a la pantalla de cocina.');
        }
    },

    generarHTMLReporte(order, productos) {
        const ahora = new Date();
        const fecha = ahora.toLocaleDateString('es-ES');
        const hora = ahora.toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });
        
        // Obtener datos del cliente
        const clienteNombre = order.sv_customer_name || order.get_partner()?.name || order.partner?.name || 'Cliente General';
        const posReference = order.pos_reference || order.name || order.uid;
        const posName = this.pos.config.name;
        const cashierName = this.pos.get_cashier() ? this.pos.get_cashier().name : this.pos.user.name;
        
        // Agrupar por categoría
        const productosPorCategoria = {};
        productos.forEach(item => {
            if (!productosPorCategoria[item.categoria]) {
                productosPorCategoria[item.categoria] = [];
            }
            productosPorCategoria[item.categoria].push(item);
        });

        let productosHTML = '';
        
        Object.keys(productosPorCategoria).forEach(categoria => {
            productosHTML += `
                <div style="margin: 8px 0 4px 0; padding-top: 4px; border-top: 1px dashed #000;">
                    <div style="font-weight: bold; font-size: 13px; text-transform: uppercase;">${categoria}</div>
                </div>
            `;
            
            productosPorCategoria[categoria].forEach(item => {
                let comboDetailsHTML = '';
                if (item.combo_details && item.combo_details.length > 0) {
                    comboDetailsHTML = item.combo_details.map(cd => `<div style="font-size: 11px; margin-left: 20px; color: #333;">- ${cd}</div>`).join('');
                }
                productosHTML += `
                    <div style="margin: 2px 0; padding: 2px 0;">
                        <div style="display: flex; gap: 8px;">
                            <span style="font-weight: bold; min-width: 25px;">${item.cantidad}x</span>
                            <span style="flex: 1; font-weight: bold;">${item.nombre}</span>
                        </div>
                        ${comboDetailsHTML}
                        ${item.notas ? `<div style="font-size: 11px; margin: 2px 0 2px 33px; font-style: italic;">* ${item.notas}</div>` : ''}
                    </div>
                `;
            });
        });

        const totalItems = productos.reduce((sum, p) => sum + p.cantidad, 0);

        return `
            <div style="font-family: 'Courier New', monospace; font-size: 12px; line-height: 1.3; max-width: 300px; margin: 0 auto;">
                <div style="text-align: center; margin-bottom: 8px;">
                    <div style="font-weight: bold; font-size: 14px; margin-bottom: 4px;">ORDEN DE COCINA</div>
                    <div style="font-size: 11px; border-top: 1px solid #000; border-bottom: 1px solid #000; padding: 4px 0; margin: 4px 0;">
                        <div>Ref: ${posReference}</div>
                        <div>Caja: ${posName}</div>
                        <div>Cajero: ${cashierName}</div>
                        <div>Cliente: ${clienteNombre}</div>
                        <div>${fecha} ${hora}</div>
                    </div>
                </div>
                
                ${productosHTML}
              
                <div style="margin-top: 8px; padding-top: 4px; border-top: 1px dashed #000; text-align: center;">
                    <div style="font-weight: bold;">TOTAL: ${totalItems} items</div>
                </div>
                
            
            </div>
        `;
    },

    imprimirReporte(htmlContent) {
        const ventanaImpresion = window.open('', '_blank', 'width=800,height=600');
        
        ventanaImpresion.document.write(`
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <title>Orden de Cocina</title>
                <style>
                    @media print {
                        body { margin: 0; padding: 10px; }
                        @page { margin: 1cm; }
                    }
                    body {
                        font-family: 'Courier New', monospace;
                        font-size: 12px;
                        padding: 20px;
                        background: #f8f9fa;
                    }
                </style>
            </head>
            <body>
                ${htmlContent}
                <script>
                    window.onload = function() {
                        window.print();
                        setTimeout(function() {
                            window.close();
                        }, 100);
                    };
                </script>
            </body>
            </html>
        `);
        
        ventanaImpresion.document.close();
    },

    marcarProductosEnviados(productos) {
        productos.forEach(item => {
            if (item.linea_original && item.es_nuevo) {
                const current_sent = item.linea_original.cantidad_enviada_cocina || 0;
                item.linea_original.cantidad_enviada_cocina = current_sent + item.cantidad;
                item.linea_original.sent_to_kitchen = true; // Mantener flag por compatibilidad
                if (item.child_lines && item.child_lines.length > 0) {
                    item.child_lines.forEach(cl => {
                        cl.cantidad_enviada_cocina = (cl.cantidad_enviada_cocina || 0) + item.cantidad;
                        cl.sent_to_kitchen = true;
                    });
                }
            }
        });
        
        console.log(`Se actualizaron las cantidades enviadas.`);
    },

    mostrarAlerta(titulo, mensaje) {
        const alertHTML = `
            <div id="alert-modal-overlay" style="
                position: fixed;
                top: 0;
                left: 0;
                width: 100%;
                height: 100%;
                background: rgba(0, 0, 0, 0.5);
                z-index: 10001;
                display: flex;
                justify-content: center;
                align-items: center;
                animation: fadeIn 0.2s;
            ">
                <div style="
                    background: white;
                    border-radius: 8px;
                    box-shadow: 0 4px 20px rgba(0,0,0,0.15);
                    max-width: 400px;
                    width: 90%;
                    animation: slideUp 0.2s;
                ">
                    <div style="
                        padding: 20px 24px;
                        border-bottom: 1px solid #e5e7eb;
                        background: #f9fafb;
                        border-radius: 8px 8px 0 0;
                    ">
                        <h2 style="
                            margin: 0;
                            color: #111827;
                            font-size: 18px;
                            font-weight: 600;
                            text-align: center;
                        ">${titulo}</h2>
                    </div>
                    
                    <div style="
                        padding: 24px;
                        text-align: center;
                        font-size: 15px;
                        color: #374151;
                        line-height: 1.5;
                    ">
                        ${mensaje}
                    </div>
                    
                    <div style="
                        padding: 16px 24px;
                        border-top: 1px solid #e5e7eb;
                        display: flex;
                        justify-content: center;
                        background: #f9fafb;
                        border-radius: 0 0 8px 8px;
                    ">
                        <button id="alert-modal-ok" style="
                            padding: 10px 32px;
                            font-size: 14px;
                            font-weight: 500;
                            border: none;
                            background: #111827;
                            color: white;
                            border-radius: 6px;
                            cursor: pointer;
                            transition: all 0.2s;
                        ">
                            OK
                        </button>
                    </div>
                </div>
            </div>
        `;
        
        const alertContainer = document.createElement('div');
        alertContainer.innerHTML = alertHTML;
        document.body.appendChild(alertContainer);
        
        const cerrarAlerta = () => {
            if (alertContainer && alertContainer.parentNode) {
                alertContainer.parentNode.removeChild(alertContainer);
            }
        };
        
        const okBtn = document.getElementById('alert-modal-ok');
        const overlay = document.getElementById('alert-modal-overlay');
        
        okBtn.addEventListener('click', cerrarAlerta);
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) {
                cerrarAlerta();
            }
        });
        
        okBtn.addEventListener('mouseenter', () => {
            okBtn.style.background = '#1f2937';
        });
        okBtn.addEventListener('mouseleave', () => {
            okBtn.style.background = '#111827';
        });
    },
});