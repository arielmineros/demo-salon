from odoo import models, fields, api, SUPERUSER_ID
from odoo.exceptions import UserError
from datetime import datetime
import ast
import base64
import json
import logging
import re
import logging
import traceback


class ComprasInherit(models.Model):
    _inherit = "account.move"
    purchase_id = fields.Many2one(
        "purchase.order", string="Orden de Compra", readonly=False, copy=True
    )
    invoice_origin = fields.Text(string="Origen")
    fechaEmision = fields.Text(string="Fecha Emisión")
    tipoDeDocumento = fields.Text(string="Tipo de documento")
    nrc = fields.Text(string="NRC")
    comprasInternas = fields.Text(string="Compras internas exentas")
    internacionesExentas = fields.Text(string="Internaciones exentas Y/O no sujetas")
    importacionesExentas = fields.Text(string="Importaciones Exentas Y/O no sujetas")
    comprasInternasGravadas = fields.Text(string="Compras internas gravadas")
    internacionesGravadas = fields.Text(string="Internaciones gravadas de bienes")
    importacionesGravadasBie = fields.Text(string="Importaciones gravadas de bienes")
    importacionesGravadasServ = fields.Text(
        string="Importaciones gravadas de servicios"
    )
    creditoFiscal = fields.Text(string="Credito fiscal")
    totalCompras = fields.Text(string="Total de compras")
    duiDelProveedor = fields.Text(string="Dui del proveedor")
    tipoDeOperacion = fields.Text(string="Tipo de operación")
    clasificacion22 = fields.Text(string="Clasificación", default="2")
    sector22 = fields.Text(string="Sector", default="2")
    tipoCostoGasto = fields.Text(string="Tipo de Costo Gasto", default="1")
    numeroDeAnexo = fields.Text(string="Número de Anexo", default="3")
    codigoGen = fields.Text(string="Código de generación")
    numControl = fields.Text(string="Número de control")
    selloRecep = fields.Text(string="Sello de recepción")
    totalNoSuj = fields.Text(string="Total no sujeto")
    totalExenta = fields.Text(string="Total exenta")
    totalGravada = fields.Text(string="Total gravada")
    subTotalVentas = fields.Text(string="Subtotal ventas")
    descuNoSuj = fields.Text(string="Descuento no sujeto")
    descuExenta = fields.Text(string="Descuento exenta")
    descuGravada = fields.Text(string="Descuento gravada")
    porcentajeDescuento = fields.Text(string="Porcentaje descuento")
    totalDescu = fields.Text(string="Total descuento")
    tributos = fields.Text(string="Tributos")
    subTotal = fields.Text(string="Subtotal")
    ivaRete1 = fields.Text(string="Iva Retenido")
    reteRenta = fields.Text(string="Retención renta")
    montoTotalOperacion = fields.Text(string="Monto total operción")
    totalNoGravado = fields.Text(string="Total no gravado")
    totalPagar = fields.Text(string="Total pagar")
    totalIva = fields.Text(string="Total Iva")
    saldoFavor = fields.Text(string="Saldo a favor")
    condicionOperacion = fields.Text(string="Condición operación")
    pagos = fields.Text(string="Pagos")
    numPagoElectronico = fields.Text(string="Número pago electronico")
    purchase_text = fields.Text(string="Referencia de Compra")
    compraHosp = fields.Many2one("acs.compras.hospital", string="Id de la compra")
    compraProp = fields.Text(string="Propuesta seleccionada")
    proveedorname = fields.Char(string="Nombre del Proveedor")
    is_proveedor_dte = fields.Boolean(string="Es Proveedor DTE")
    emisor_json_data = fields.Text(string="Datos JSON del Emisor")
    emisor_html_display = fields.Html(string="Información del Emisor")
    proveedor_pdf = fields.Binary(string="PDF del Proveedor")
    proveedor_pdf_filename = fields.Char(string="Nombre del PDF del Proveedor")
    proveedor_json = fields.Binary(string="JSON del Proveedor")
    proveedor_json_filename = fields.Char(string="Nombre del JSON del Proveedor")

    # Código de generación y sello de recepción se copian del PDF del DTE: se les quitan los espacios
    # y saltos de línea que se cuelan al pegar, y el código de generación va en mayúsculas.
    @api.model
    def _limpiar_ids_dte(self, vals):
        for campo in ("codigoGen", "selloRecep"):
            if isinstance(vals.get(campo), str):
                limpio = re.sub(r"\s+", "", vals[campo])
                vals[campo] = limpio.upper() if campo == "codigoGen" else limpio
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._limpiar_ids_dte(dict(vals)) for vals in vals_list])

    def write(self, vals):
        return super().write(self._limpiar_ids_dte(dict(vals)))

    # En compras, el número de documento y el número de control del DTE del proveedor son el mismo:
    # al llenar uno se copia al otro.
    @api.onchange("doc_numero")
    def _onchange_doc_numero_num_control(self):
        for move in self:
            if move.move_type in ("in_invoice", "in_refund") and move.doc_numero \
                    and move.numControl != move.doc_numero:
                move.numControl = move.doc_numero

    @api.onchange("numControl")
    def _onchange_num_control_doc_numero(self):
        for move in self:
            if move.move_type in ("in_invoice", "in_refund") and move.numControl \
                    and move.doc_numero != move.numControl and not move.numeracion_automatica:
                move.doc_numero = move.numControl

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """
        Override de message_new para procesar correos con JSON adjuntos.
        Almacena JSON y PDF en campos Binary de la factura.
        Los correos siempre crean facturas sin validar duplicados.
        """

        _logger = logging.getLogger(__name__)

        _logger.info("=" * 80)
        _logger.info("🚀 [DTE] message_new LLAMADO desde account.py")
        _logger.info("=" * 80)

        try:
            print("=" * 100)
            print(
                "🚀 [DTE] *** message_new EJECUTÁNDOSE desde sv_compras_dte/models/account.py ***"
            )
            print("=" * 100)

            attachments = msg_dict.get("attachments", [])
            print(f"📩 [DTE] Correo recibido con {len(attachments)} adjuntos")

            if not attachments:
                print("No hay adjuntos, ignorando correo")
                return None  # No crear nada

            # Variables para almacenar archivos
            json_data = None
            json_filename = None
            json_content_binary = None

            pdf_filename = None
            pdf_content_binary = None

            # Procesar adjuntos
            for idx, attachment in enumerate(attachments):
                filename = getattr(attachment, "fname", "")
                content = getattr(attachment, "content", b"")

                _logger.info(
                    f"📎 [DTE] Adjunto {idx + 1}: {filename} ({len(content)} bytes)"
                )
                print(f"📎 [DTE] Adjunto {idx + 1}: {filename} ({len(content)} bytes)")

                # Procesar JSON
                if filename.lower().endswith(".json") and not json_data:
                    print(f"✅ [DTE] Archivo JSON encontrado: {filename}")

                    try:
                        file_content = None
                        encodings = [
                            "utf-8-sig",
                            "utf-8",
                            "latin-1",
                            "cp1252",
                            "iso-8859-1",
                        ]

                        if isinstance(content, bytes):
                            for encoding in encodings:
                                try:
                                    file_content = content.decode(encoding).lstrip()
                                    _logger.info(
                                        f"✅ [DTE] Decodificado exitosamente con {encoding}"
                                    )
                                    print(f"✅ [DTE] Decodificado con {encoding}")
                                    break
                                except (UnicodeDecodeError, AttributeError):
                                    continue

                            if not file_content:
                                _logger.warning(
                                    "⚠️ [DTE] Usando decodificación con errores='ignore'"
                                )
                                file_content = content.decode(
                                    "utf-8", errors="ignore"
                                ).lstrip()
                        else:
                            file_content = content

                        file_content = re.sub(
                            r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]", "", file_content
                        )

                        json_data = json.loads(file_content)
                        json_filename = filename
                        # Guardar contenido binario ORIGINAL (no decodificado)
                        json_content_binary = base64.b64encode(content).decode("utf-8")
                        print(f"✅ [DTE] JSON parseado y almacenado: {filename}")

                    except json.JSONDecodeError as e:
                        print(f"⚠️ [DTE] JSON inválido: {filename} - {str(e)[:100]}")
                    except Exception as e:
                        print(f"⚠️ [DTE] Error procesando {filename}: {e}")

                # Procesar PDF (solo el primero)
                elif filename.lower().endswith(".pdf") and not pdf_content_binary:
                    print(f"📄 [DTE] Archivo PDF encontrado: {filename}")
                    try:
                        pdf_filename = filename
                        pdf_content_binary = base64.b64encode(content).decode("utf-8")
                        print(f"✅ [DTE] PDF almacenado: {filename}")
                    except Exception as e:
                        print(f"⚠️ [DTE] Error almacenando PDF {filename}: {e}")

            if not json_data:
                print("❌ [DTE] No se encontró JSON válido, ignorando correo")
                return None

            print("🚀 [DTE] Creando factura desde correo...")

            factura = self.crear_factura_dte(json_data, forzar_duplicado=True)

            # Almacenar archivos en campos Binary
            valores_archivos = {}

            if json_content_binary and json_filename:
                valores_archivos["proveedor_json"] = json_content_binary
                valores_archivos["proveedor_json_filename"] = json_filename
                print(f"💾 [DTE] JSON almacenado en campo Binary: {json_filename}")

            if pdf_content_binary and pdf_filename:
                valores_archivos["proveedor_pdf"] = pdf_content_binary
                valores_archivos["proveedor_pdf_filename"] = pdf_filename
                print(f"💾 [DTE] PDF almacenado en campo Binary: {pdf_filename}")

            if valores_archivos:
                factura.write(valores_archivos)
                _logger.info(
                    f"✅ [DTE] Archivos almacenados en factura ID={factura.id}"
                )

            print(f"✅ [DTE] Factura creada: {factura.name or factura.id}")
            print("=" * 100)

            return factura

        except Exception as e:
            print(f"🔥 [DTE] Error inesperado en message_new: {e}")

            traceback.print_exc()
            return super().message_new(msg_dict, custom_values)

    def _buscar_sello_raiz(self, json_data):
        def buscar_en_nivel(data, nivel=0, max_nivel=2):
            if nivel > max_nivel or not isinstance(data, dict):
                return None

            for key, value in data.items():
                if key.lower() in [
                    "cuerpodocumento",
                    "cuerpo_documento",
                    "items",
                    "productos",
                ]:
                    continue

                if "sello" in key.lower() and isinstance(value, str) and value.strip():
                    return value.strip()

            for key, value in data.items():
                if key.lower() in [
                    "cuerpodocumento",
                    "cuerpo_documento",
                    "items",
                    "productos",
                ]:
                    continue
                if isinstance(value, dict):
                    resultado = buscar_en_nivel(value, nivel + 1, max_nivel)
                    if resultado:
                        return resultado

            return None

        return buscar_en_nivel(json_data) or ""

    def _extract_tributos_iva(self, resumen):
        tributos = resumen.get("tributos", [])
        if isinstance(tributos, list):
            for tributo in tributos:
                if isinstance(tributo, dict):
                    codigo = tributo.get("codigo", "")
                    if codigo == "20":
                        return tributo.get("valor", 0.0)
        return 0.0

    def _buscar_proveedor_por_nit(self, emisor):
        """
        Busca un proveedor en res.partner usando el NIT del emisor.
        Limpia caracteres especiales del NIT y busca solo números.
        IMPORTANTE: Si hay duplicados, toma solo el primero para evitar Singleton error.

        Returns:
            tuple: (partner_id, nombre_emisor)
                - partner_id: ID del partner encontrado o False
                - nombre_emisor: Nombre del emisor para proveedorname
        """

        nit_original = emisor.get("nit", "")
        nombre_emisor = emisor.get("nombre", "")

        if not nit_original:
            return False, nombre_emisor

        nit_limpio = re.sub(r"[^0-9]", "", nit_original)

        if not nit_limpio:
            return False, nombre_emisor

        partners = self.env["res.partner"].search(
            [("nit", "=", nit_limpio), ("supplier_rank", ">", 0)],
            limit=1,
            order="id asc",
        )

        if partners:
            return partners[:1].id, nombre_emisor

        partners = self.env["res.partner"].search(
            [("nit", "ilike", nit_limpio), ("supplier_rank", ">", 0)],
            limit=1,
            order="id asc",
        )

        if partners:
            # Asegurar que retorna solo el primero
            return partners[:1].id, nombre_emisor

        return False, nombre_emisor

    def _obtener_tipo_documento_id(self, identificacion):
        """
        Mapea el código de tipo de documento DTE al tipo de documento
        configurado en la compañía (pestaña "Compras DTE").

        Args:
            identificacion (dict): Sección de identificación del JSON

        Returns:
            int or False: ID del tipo de documento o False si no se encuentra
        """
        tipo_dte = identificacion.get("tipoDte", "")
        company = self.env.company

        mapeo_tipos = {
            "01": company.dte_compra_doc_factura_id,
            "03": company.dte_compra_doc_ccf_id,
        }

        return mapeo_tipos.get(tipo_dte, self.env["odoosv.fiscal.document"]).id or False

    def _generar_html_emisor(self, emisor):
        """
        Genera HTML formateado profesional para mostrar información del emisor
        """
        if not emisor:
            return ""

        html = f"""
        <div style="font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; max-width: 1200px; margin: 0 auto 20px;">
            <!-- Header -->
            <div style="background: white; border: 2px solid #e0e0e0; padding: 25px 30px; border-radius: 12px 12px 0 0; border-bottom: none;">
                <h2 style="margin: 0; font-size: 24px; font-weight: 600; color: #2c3e50; display: flex; align-items: center; gap: 12px;">
                    <i class="fa fa-building" style="font-size: 28px; color: #667eea;"></i>
                    {emisor.get("nombre", "Nombre no disponible")}
                </h2>
            </div>
            
            <!-- Body -->
            <div style="background: white; border: 2px solid #e0e0e0; border-top: none; border-radius: 0 0 12px 12px; padding: 25px 30px;">
                <!-- Grid de cards -->
                <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-bottom: 25px;">
                    <!-- Card NIT -->
                    <div style="background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #667eea; padding: 15px 18px; border-radius: 8px;">
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #6c757d; font-weight: 600; margin-bottom: 6px;">NIT</div>
                        <div style="font-size: 15px; color: #212529; font-weight: 500;">{emisor.get("nit", "No especificado")}</div>
                    </div>
                    
                    <!-- Card NRC -->
                    <div style="background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #667eea; padding: 15px 18px; border-radius: 8px;">
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #6c757d; font-weight: 600; margin-bottom: 6px;">NRC</div>
                        <div style="font-size: 15px; color: #212529; font-weight: 500;">{emisor.get("nrc", "No especificado")}</div>
                    </div>
                    
                    <!-- Card Nombre Comercial -->
                    <div style="background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #667eea; padding: 15px 18px; border-radius: 8px;">
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #6c757d; font-weight: 600; margin-bottom: 6px;">NOMBRE COMERCIAL</div>
                        <div style="font-size: 15px; color: #212529; font-weight: 500;">{emisor.get("nombreComercial", "No especificado")}</div>
                    </div>
                    
                    <!-- Card Teléfono -->
                    <div style="background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #667eea; padding: 15px 18px; border-radius: 8px;">
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #6c757d; font-weight: 600; margin-bottom: 6px;">TELÉFONO</div>
                        <div style="font-size: 15px; color: #212529; font-weight: 500;">{emisor.get("telefono", "No especificado")}</div>
                    </div>
                    
                    <!-- Card Email -->
                    <div style="background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #667eea; padding: 15px 18px; border-radius: 8px;">
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #6c757d; font-weight: 600; margin-bottom: 6px;">CORREO ELECTRÓNICO</div>
                        <div style="font-size: 15px; color: #212529; font-weight: 500;">{emisor.get("correo", "No especificado")}</div>
                    </div>
                    
                    <!-- Card Actividad -->
                    <div style="background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #667eea; padding: 15px 18px; border-radius: 8px;">
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #6c757d; font-weight: 600; margin-bottom: 6px;">ACTIVIDAD ECONÓMICA</div>
                        <div style="font-size: 15px; color: #212529; font-weight: 500;">{emisor.get("descActividad", "No especificado")}</div>
                    </div>
                </div>
                
                <!-- Dirección -->
                <div style="background: linear-gradient(to right, #f8f9fa, #ffffff); border: 2px solid #dee2e6; border-radius: 10px; padding: 20px 25px; margin-top: 20px;">
                    <h3 style="margin: 0 0 15px 0; font-size: 18px; color: #495057; display: flex; align-items: center; gap: 10px;">
                        <i class="fa fa-map-marker" style="color: #667eea; font-size: 20px;"></i>
                        Dirección Fiscal
                    </h3>
                    <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 15px;">
                        <div style="padding: 10px 0;">
                            <div style="font-size: 12px; text-transform: uppercase; color: #6c757d; font-weight: 600; margin-bottom: 4px;">DEPARTAMENTO</div>
                            <div style="font-size: 14px; color: #212529;">{emisor.get("direccion", {}).get("departamento", "No especificado")}</div>
                        </div>
                        <div style="padding: 10px 0;">
                            <div style="font-size: 12px; text-transform: uppercase; color: #6c757d; font-weight: 600; margin-bottom: 4px;">MUNICIPIO</div>
                            <div style="font-size: 14px; color: #212529;">{emisor.get("direccion", {}).get("municipio", "No especificado")}</div>
                        </div>
                        <div style="padding: 10px 0;">
                            <div style="font-size: 12px; text-transform: uppercase; color: #6c757d; font-weight: 600; margin-bottom: 4px;">DIRECCIÓN COMPLETA</div>
                            <div style="font-size: 14px; color: #212529;">{emisor.get("direccion", {}).get("complemento", "No especificado")}</div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
        """
        return html

    def _procesar_lineas_factura(self, json_data, resumen):
        """
        Procesa cuerpoDocumento y crea líneas de factura.
        Detecta IVA de dos formas:
        1. tributos: ["20"] - código 20 = IVA
        2. ivaItem: 10.25 - valor directo del IVA

        También detecta si hay retención/percepción de IVA:
        - ivaRete1 > 0: Aplica percepción
        - ivaPerci1 > 0: Aplica percepción

        Los impuestos salen de la configuración de la compañía.
        """
        cuerpo_documento = json_data.get("cuerpoDocumento", [])
        if not cuerpo_documento or not isinstance(cuerpo_documento, list):
            return []

        # "or 0.0": el JSON puede traer la clave con null (p. ej. "ivaRete1": null).
        iva_rete1 = (resumen.get("ivaRete1") or 0.0) if resumen else 0.0
        iva_perci1 = (resumen.get("ivaPerci1") or 0.0) if resumen else 0.0
        tiene_percepcion = (iva_rete1 > 0) or (iva_perci1 > 0)

        company = self.env.company
        tax_iva = company._dte_compra_tax_iva()
        tax_percepcion = company._dte_compra_tax_percepcion()

        lineas = []
        for item in cuerpo_documento:
            if not isinstance(item, dict):
                continue

            descripcion = item.get("descripcion") or ""
            cantidad = item.get("cantidad") or 1.0
            precio_unitario = item.get("precioUni") or 0.0

            tiene_iva = False

            tributos = item.get("tributos")
            if tributos:
                if isinstance(tributos, list):
                    if "20" in tributos or 20 in tributos:
                        tiene_iva = True

            iva_item = item.get("ivaItem")
            if iva_item and iva_item > 0:
                tiene_iva = True

            linea_vals = {
                "name": descripcion,
                "quantity": cantidad,
                "price_unit": precio_unitario,
                "is_compra": True,
            }

            tax_ids = []

            if tiene_iva:
                if tax_iva:
                    tax_ids.append(tax_iva.id)
                else:
                    logging.getLogger(__name__).warning(
                        "[DTE] La línea '%s' lleva IVA pero la compañía %s no tiene "
                        "configurado el IVA de compras DTE",
                        descripcion,
                        company.name,
                    )

            if tiene_percepcion:
                if tax_percepcion:
                    tax_ids.append(tax_percepcion.id)
                else:
                    logging.getLogger(__name__).warning(
                        "[DTE] El DTE lleva percepción/retención pero la compañía %s no "
                        "tiene configurado el impuesto de percepción de compras DTE",
                        company.name,
                    )

            if tax_ids:
                linea_vals["tax_ids"] = [(6, 0, tax_ids)]

            if descripcion:
                lineas.append((0, 0, linea_vals))

        return lineas

    @api.model
    def crear_factura_dte(self, json_data, forzar_duplicado=False):
        if not json_data:
            raise UserError("No se proporcionó ningún dato JSON para procesar.")

        identificacion = json_data.get("identificacion", {})
        emisor = json_data.get("emisor", {})
        receptor = json_data.get("receptor", {})
        resumen = json_data.get("resumen", {})

        sello_recep = self._buscar_sello_raiz(json_data)

        if sello_recep and not forzar_duplicado:
            factura_existente = self.env["account.move"].search(
                [("is_proveedor_dte", "=", True), ("selloRecep", "=", sello_recep)],
                limit=1,
            )

            if factura_existente:
                raise UserError(
                    f"DUPLICADO:{factura_existente.id}:"
                    f"⚠️ FACTURA DUPLICADA DETECTADA\n\n"
                    f"Ya existe una factura con el mismo Sello de Recepción:\n\n"
                    f"🔹 Sello: {sello_recep}\n"
                    f"🔹 Factura: {factura_existente.name or 'Borrador'}\n"
                    f"🔹 Proveedor: {factura_existente.proveedorname or 'N/A'}\n"
                    f"🔹 Fecha: {factura_existente.fechaEmision or 'N/A'}\n"
                )

        total_iva = self._extract_tributos_iva(resumen)
        if not total_iva:
            total_iva = resumen.get("totalIva", 0.0)

        lineas_factura = self._procesar_lineas_factura(json_data, resumen)

        partner_id, nombre_emisor = self._buscar_proveedor_por_nit(emisor)

        tipo_documento_id = self._obtener_tipo_documento_id(identificacion)

        emisor_html = self._generar_html_emisor(emisor)

        vals = {
            "move_type": "in_invoice",
            "partner_id": partner_id,
            "tipo_documento_id": tipo_documento_id,
            # === EMISOR JSON y HTML ===
            "emisor_json_data": json.dumps(emisor, indent=2, ensure_ascii=False),
            "emisor_html_display": emisor_html,
            # === IDENTIFICACIÓN ===
            "doc_numero": identificacion.get("numeroControl", ""),
            "codigoGen": identificacion.get("codigoGeneracion", ""),
            "numControl": identificacion.get("numeroControl", ""),
            "selloRecep": sello_recep,
            "fechaEmision": identificacion.get("fecEmi", ""),
            "tipoDeDocumento": identificacion.get("tipoDte", ""),
            "tipoDeOperacion": str(identificacion.get("tipoOperacion", "")),
            # === EMISOR (PROVEEDOR) ===
            "proveedorname": nombre_emisor,
            "nrc": emisor.get("nrc", ""),
            # === RECEPTOR ===
            "duiDelProveedor": receptor.get("nit", ""),
            # === RESUMEN FINANCIERO ===
            "totalNoSuj": resumen.get("totalNoSuj", 0.0),
            "totalExenta": resumen.get("totalExenta", 0.0),
            "totalGravada": resumen.get("totalGravada", 0.0),
            "subTotalVentas": resumen.get("subTotalVentas", 0.0),
            "descuNoSuj": resumen.get("descuNoSuj", 0.0),
            "descuExenta": resumen.get("descuExenta", 0.0),
            "descuGravada": resumen.get("descuGravada", 0.0),
            "totalDescu": resumen.get("totalDescu", 0.0),
            "porcentajeDescuento": resumen.get("porcentajeDescuento", 0.0),
            "tributos": str(resumen.get("tributos", "")),
            "subTotal": resumen.get("subTotal", 0.0),
            "ivaRete1": resumen.get("ivaRete1", 0.0),
            "reteRenta": resumen.get("reteRenta", 0.0),
            "montoTotalOperacion": resumen.get("montoTotalOperacion", 0.0),
            "totalNoGravado": resumen.get("totalNoGravado", 0.0),
            "totalPagar": resumen.get("totalPagar", 0.0),
            "totalIva": total_iva,
            "saldoFavor": resumen.get("saldoFavor", 0.0),
            "condicionOperacion": str(resumen.get("condicionOperacion", "")),
            "pagos": str(resumen.get("pagos", "")),
            "numPagoElectronico": resumen.get("numPagoElectronico", ""),
            # === COMPRAS ===
            "comprasInternas": resumen.get("totalExenta", 0.0),
            "comprasInternasGravadas": resumen.get("totalGravada", 0.0),
            "totalCompras": resumen.get("totalPagar", 0.0),
            # === VALORES POR DEFECTO ===
            "clasificacion22": "2",
            "sector22": "2",
            "tipoCostoGasto": "1",
            "numeroDeAnexo": "3",
            # === LÍNEAS DE FACTURA ===
            "invoice_line_ids": lineas_factura,
            # === MARCADOR DTE ===
            "is_proveedor_dte": True,
        }

        vals = {
            k: v
            for k, v in vals.items()
            if v not in [None, "", False, 0.0] or k in ["partner_id", "move_type"]
        }

        move = self.create(vals)

        return move

    @api.model
    def action_fetch_dte_mails(self):
        """
        Adelanta la acción planificada de obtención de correos
        (Mail: Fetchmail Service), para no tener que esperar al intervalo del cron.

        No se llama a fetchmail.server._fetch_mails() dentro de la petición web:
        procesa todos los correos no leídos de una sola vez, hace commit por
        correo y choca con el cron si ya está corriendo, lo que deja colgado
        al worker. El cron se ejecuta en su propio hilo/worker.
        """
        _logger = logging.getLogger(__name__)

        servers = self.env["fetchmail.server"].sudo().search(
            [("state", "=", "done"), ("server_type", "!=", "local")]
        )
        if not servers:
            raise UserError(
                "No hay servidores de correo entrante confirmados para descargar correos."
            )

        cron = self.env.ref(
            "mail.ir_cron_mail_gateway_action", raise_if_not_found=False
        )
        if not cron or not cron.sudo().active:
            raise UserError(
                "La acción planificada 'Mail: Fetchmail Service' no existe o está archivada."
            )

        _logger.info(
            "📬 [DTE] Descarga de correos solicitada por %s (%s servidor/es)",
            self.env.user.display_name,
            len(servers),
        )

        cron.sudo()._trigger()

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Descarga de correos en curso",
                "message": "La descarga de correos de %s servidor(es) se ejecutará en "
                "segundo plano en unos segundos. Actualice la lista para ver las "
                "facturas nuevas." % len(servers),
                "type": "success",
                "sticky": False,
            },
        }

    def action_create_purchase_order(self):
        """
        Crea una orden de compra desde la factura.
        Incluye el porcentaje de descuento (discount) de cada línea.
        """
        for move in self:
            if not move.partner_id:
                raise UserError("Debe seleccionar un proveedor antes de crear el pedido de compra.")
            if not move.invoice_line_ids or not any(move.invoice_line_ids.mapped('product_id')):
                raise UserError("Debe haber al menos una línea con producto para crear el pedido de compra.")

            # Buscar tipo de operación de recepción PARA LA MISMA COMPAÑÍA
            picking_type = self.env['stock.picking.type'].search([
                ('code', '=', 'incoming'),
                ('company_id', '=', move.company_id.id),
            ], limit=1)

            # Fallback: buscar cualquier tipo incoming si no hay para la compañía
            if not picking_type:
                picking_type = self.env['stock.picking.type'].search([
                    ('code', '=', 'incoming'),
                ], limit=1)

            if not picking_type:
                raise UserError(
                    f"No se encontró un tipo de operación de recepción para la compañía {move.company_id.name}. "
                    "Revise la configuración de sus almacenes."
                )

            # Crear orden de compra con todos los campos requeridos
            purchase_vals = {
                'partner_id': move.partner_id.id,
                'picking_type_id': picking_type.id,
                'company_id': move.company_id.id,
                'currency_id': move.currency_id.id,
                'order_line': [],
            }

            for line in move.invoice_line_ids:
                if not line.product_id:
                    continue
                
                # Obtener el descuento de la línea de factura
                discount_percentage = line.discount or 0.0

                purchase_vals['order_line'].append((0, 0, {
                    'product_id': line.product_id.id,
                    'product_qty': line.quantity,
                    'product_uom': line.product_uom_id.id,
                    'price_unit': line.price_unit or 0.0,
                    'name': line.name or line.product_id.display_name,
                    'discount': discount_percentage,  # Porcentaje de descuento
                }))

            # Crear con contexto limpio
            purchase = self.env['purchase.order'].with_context({}).create(purchase_vals)

            # Confirmar pedido
            purchase.with_context({}).button_confirm()

            # El vínculo factura-pedido es purchase_line_id en cada línea
            # (purchase_id en account.move no se almacena). Las líneas del
            # pedido se crearon en el mismo orden que las de la factura.
            invoice_lines = move.invoice_line_ids.filtered('product_id')
            move.write({
                'invoice_origin': purchase.name,
                'invoice_line_ids': [
                    (1, inv_line.id, {'purchase_line_id': po_line.id})
                    for inv_line, po_line in zip(invoice_lines, purchase.order_line)
                ],
            })

            return {
                'name': 'Pedido de compra',
                'type': 'ir.actions.act_window',
                'res_model': 'purchase.order',
                'view_mode': 'form',
                'res_id': purchase.id,
                'target': 'current',
            }

    def action_open_link_purchase_wizard(self):
        """
        Abre el wizard para vincular la factura con una orden de compra existente.
        """
        self.ensure_one()
        
        if not self.partner_id:
            raise UserError("Debe seleccionar un proveedor antes de vincular con una orden de compra.")
        
        if self.purchase_order_count:
            ordenes = ", ".join(self.line_ids.purchase_line_id.order_id.mapped('name'))
            raise UserError(f"Esta factura ya está vinculada a la orden de compra: {ordenes}")
        
        return {
            'name': 'Vincular con Orden de Compra',
            'type': 'ir.actions.act_window',
            'res_model': 'link.purchase.order.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_invoice_id': self.id,
                'default_partner_id': self.partner_id.id,
            },
        }


class LinkPurchaseOrderWizard(models.TransientModel):
    """
    Wizard para vincular una factura con una orden de compra existente.
    Sincroniza los descuentos entre ambos documentos.
    """
    _name = 'link.purchase.order.wizard'
    _description = 'Vincular Factura con Orden de Compra'

    invoice_id = fields.Many2one(
        'account.move',
        string='Factura',
        required=True,
        readonly=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Proveedor',
        required=True,
        readonly=True,
    )
    purchase_id = fields.Many2one(
        'purchase.order',
        string='Orden de Compra',
        required=True,
        domain="[('partner_id', '=', partner_id), ('state', 'in', ['purchase', 'done'])]",
        help="Seleccione una orden de compra confirmada del mismo proveedor.",
    )
    sync_discount_option = fields.Selection([
        ('po_to_invoice', 'Aplicar descuentos de la Orden de Compra a la Factura'),
        ('invoice_to_po', 'Aplicar descuentos de la Factura a la Orden de Compra'),
        ('no_sync', 'No sincronizar descuentos'),
    ], string='Sincronización de Descuentos', default='po_to_invoice', required=True,
       help="Seleccione cómo desea sincronizar los descuentos entre los documentos.")
    
    match_by = fields.Selection([
        ('product', 'Por Producto'),
        ('sequence', 'Por Orden de Línea'),
    ], string='Método de Coincidencia', default='product', required=True,
       help="Método para emparejar las líneas entre la factura y la orden de compra.")
    
    # Campos informativos
    invoice_line_count = fields.Integer(
        string='Líneas en Factura',
        compute='_compute_line_counts',
    )
    po_line_count = fields.Integer(
        string='Líneas en OC',
        compute='_compute_line_counts',
    )
    matching_status = fields.Html(
        string='Estado de Coincidencia',
        compute='_compute_matching_status',
    )

    def _get_invoice_lines(self):
        """
        Líneas de la factura que se pueden vincular. Por producto solo sirven
        las que tienen producto; por orden de línea también las que aún no lo
        tienen (al vincular se les asigna el producto de la OC).
        """
        self.ensure_one()
        lines = self.invoice_id.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        if self.match_by == 'product':
            lines = lines.filtered('product_id')
        return lines

    def _get_po_lines(self):
        """Líneas de la OC sin secciones ni notas."""
        self.ensure_one()
        return self.purchase_id.order_line.filtered(lambda l: not l.display_type)

    @api.depends('invoice_id', 'purchase_id', 'match_by')
    def _compute_line_counts(self):
        for wizard in self:
            wizard.invoice_line_count = len(wizard._get_invoice_lines()) if wizard.invoice_id else 0
            wizard.po_line_count = len(wizard._get_po_lines()) if wizard.purchase_id else 0

    @api.depends('invoice_id', 'purchase_id', 'match_by')
    def _compute_matching_status(self):
        for wizard in self:
            if not wizard.purchase_id or not wizard.invoice_id:
                wizard.matching_status = "<p style='color: gray;'>Seleccione una orden de compra para ver el estado de coincidencia.</p>"
                continue
            
            invoice_lines = wizard._get_invoice_lines()
            po_lines = wizard._get_po_lines()

            matched = 0
            unmatched_invoice = []
            unmatched_po = []
            discount_differences = []
            
            if wizard.match_by == 'product':
                # Emparejar por producto
                invoice_products = {line.product_id.id: line for line in invoice_lines}
                po_products = {line.product_id.id: line for line in po_lines}
                
                all_products = set(invoice_products.keys()) | set(po_products.keys())
                
                for product_id in all_products:
                    inv_line = invoice_products.get(product_id)
                    po_line = po_products.get(product_id)
                    
                    if inv_line and po_line:
                        matched += 1
                        # Verificar diferencias de descuento
                        inv_discount = inv_line.discount or 0.0
                        po_discount = po_line.discount or 0.0
                        if abs(inv_discount - po_discount) > 0.01:
                            product_name = inv_line.product_id.display_name
                            discount_differences.append(
                                f"<li>{product_name}: Factura {inv_discount:.2f}% vs OC {po_discount:.2f}%</li>"
                            )
                    elif inv_line:
                        unmatched_invoice.append(inv_line.product_id.display_name)
                    elif po_line:
                        unmatched_po.append(po_line.product_id.display_name)
            else:
                # Emparejar por secuencia
                for idx, (inv_line, po_line) in enumerate(zip(invoice_lines, po_lines)):
                    matched += 1
                    inv_discount = inv_line.discount or 0.0
                    po_discount = po_line.discount or 0.0
                    if abs(inv_discount - po_discount) > 0.01:
                        discount_differences.append(
                            f"<li>Línea {idx + 1}: Factura {inv_discount:.2f}% vs OC {po_discount:.2f}%</li>"
                        )
                
                # Líneas extras no emparejadas
                if len(invoice_lines) > len(po_lines):
                    for line in invoice_lines[len(po_lines):]:
                        unmatched_invoice.append(line.product_id.display_name or line.name)
                elif len(po_lines) > len(invoice_lines):
                    for line in po_lines[len(invoice_lines):]:
                        unmatched_po.append(line.product_id.display_name)
            
            # Construir HTML del estado
            html_parts = []
            
            # Resumen
            html_parts.append(f"<p><strong>Líneas coincidentes:</strong> {matched}</p>")
            
            if unmatched_invoice:
                html_parts.append(
                    f"<p style='color: orange;'><strong>⚠️ En Factura pero no en OC ({len(unmatched_invoice)}):</strong></p>"
                    f"<ul>{''.join(f'<li>{p}</li>' for p in unmatched_invoice[:5])}"
                    f"{'<li>...</li>' if len(unmatched_invoice) > 5 else ''}</ul>"
                )
            
            if unmatched_po:
                html_parts.append(
                    f"<p style='color: orange;'><strong>⚠️ En OC pero no en Factura ({len(unmatched_po)}):</strong></p>"
                    f"<ul>{''.join(f'<li>{p}</li>' for p in unmatched_po[:5])}"
                    f"{'<li>...</li>' if len(unmatched_po) > 5 else ''}</ul>"
                )
            
            if discount_differences:
                html_parts.append(
                    f"<p style='color: blue;'><strong>📊 Diferencias de descuento ({len(discount_differences)}):</strong></p>"
                    f"<ul>{''.join(discount_differences[:5])}"
                    f"{'<li>...</li>' if len(discount_differences) > 5 else ''}</ul>"
                )
            
            if not unmatched_invoice and not unmatched_po and not discount_differences:
                html_parts.append("<p style='color: green;'><strong>✅ Todas las líneas coinciden y los descuentos son iguales.</strong></p>")
            
            wizard.matching_status = ''.join(html_parts)

    def action_link_purchase_order(self):
        """
        Vincula la factura con la orden de compra seleccionada.
        Sincroniza los descuentos según la opción seleccionada.
        """
        self.ensure_one()
        
        invoice = self.invoice_id
        purchase = self.purchase_id
        
        if not invoice or not purchase:
            raise UserError("Debe seleccionar tanto la factura como la orden de compra.")
        
        # Verificar que el proveedor coincida
        if invoice.partner_id != purchase.partner_id:
            raise UserError(
                f"El proveedor de la factura ({invoice.partner_id.name}) no coincide "
                f"con el de la orden de compra ({purchase.partner_id.name})."
            )
        
        # Obtener las líneas
        invoice_lines = self._get_invoice_lines()
        po_lines = self._get_po_lines()

        if not invoice_lines:
            if self.match_by == 'product':
                raise UserError(
                    "La factura no tiene líneas con productos. Asigne los productos "
                    "o use el método 'Por Orden de Línea'."
                )
            raise UserError("La factura no tiene líneas.")

        if not po_lines:
            raise UserError("La orden de compra no tiene líneas.")
        
        # Crear el mapeo de líneas
        line_mapping = []
        
        if self.match_by == 'product':
            # Emparejar por producto
            invoice_by_product = {}
            for line in invoice_lines:
                if line.product_id.id not in invoice_by_product:
                    invoice_by_product[line.product_id.id] = []
                invoice_by_product[line.product_id.id].append(line)
            
            po_by_product = {}
            for line in po_lines:
                if line.product_id.id not in po_by_product:
                    po_by_product[line.product_id.id] = []
                po_by_product[line.product_id.id].append(line)
            
            for product_id, inv_lines in invoice_by_product.items():
                po_line_list = po_by_product.get(product_id, [])
                for i, inv_line in enumerate(inv_lines):
                    if i < len(po_line_list):
                        line_mapping.append((inv_line, po_line_list[i]))
        else:
            # Emparejar por secuencia
            for inv_line, po_line in zip(invoice_lines, po_lines):
                line_mapping.append((inv_line, po_line))

        if not line_mapping:
            raise UserError(
                "Ninguna línea de la factura coincide con la orden de compra "
                f"{purchase.name}. Revise los productos o use el método 'Por Orden de Línea'."
            )

        # Sincronizar descuentos según la opción seleccionada
        sync_messages = []
        invoice_line_commands = []

        for inv_line, po_line in line_mapping:
            inv_discount = inv_line.discount or 0.0
            po_discount = po_line.discount or 0.0

            # El vínculo real factura-OC es purchase_line_id en la línea
            line_vals = {'purchase_line_id': po_line.id}
            if not inv_line.product_id:
                line_vals['product_id'] = po_line.product_id.id

            if self.sync_discount_option == 'po_to_invoice':
                # Aplicar descuentos de OC a Factura
                if abs(inv_discount - po_discount) > 0.01:
                    line_vals['discount'] = po_discount
                    sync_messages.append(
                        f"Línea '{inv_line.product_id.display_name or inv_line.name}': Descuento actualizado de {inv_discount:.2f}% a {po_discount:.2f}%"
                    )
            
            elif self.sync_discount_option == 'invoice_to_po':
                # Aplicar descuentos de Factura a OC
                if abs(inv_discount - po_discount) > 0.01:
                    po_line.write({
                        'discount': inv_discount,
                    })
                    sync_messages.append(
                        f"Línea OC '{po_line.product_id.display_name}': Descuento actualizado de {po_discount:.2f}% a {inv_discount:.2f}%"
                    )
            
            invoice_line_commands.append((1, inv_line.id, line_vals))

        # Escribir a través de la factura para que recalcule totales e impuestos
        invoice.write({
            'invoice_origin': purchase.name,
            'invoice_line_ids': invoice_line_commands,
        })

        # Preparar mensaje de resultado
        result_message = f"✅ Factura vinculada exitosamente con la orden de compra {purchase.name}.\n\n"
        result_message += f"📊 Líneas vinculadas: {len(line_mapping)} de {len(invoice_lines)}\n"

        if sync_messages:
            result_message += f"\n📝 Cambios de descuento realizados:\n"
            result_message += "\n".join(f"  • {msg}" for msg in sync_messages[:10])
            if len(sync_messages) > 10:
                result_message += f"\n  ... y {len(sync_messages) - 10} más."
        
        # Mostrar mensaje de éxito
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Vinculación Exitosa',
                'message': result_message,
                'type': 'success',
                'sticky': True,
                # Cerrar el wizard recarga la factura y muestra el vínculo
                'next': {'type': 'ir.actions.act_window_close'},
            }
        }

    def action_preview_changes(self):
        """
        Muestra una vista previa de los cambios que se realizarán.
        """
        self.ensure_one()
        
        if not self.purchase_id:
            raise UserError("Debe seleccionar una orden de compra primero.")
        
        # La vista previa ya se muestra en el campo matching_status
        # Este botón puede usarse para refrescar o mostrar más detalles
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Vista Previa',
                'message': 'La información de coincidencia se muestra arriba. Revise el estado antes de confirmar.',
                'type': 'info',
                'sticky': False,
            }
        }