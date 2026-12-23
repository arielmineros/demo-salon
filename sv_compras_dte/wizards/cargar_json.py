# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import UserError
import json
import base64

import re


class CargarJsonWizard(models.TransientModel):
    _name = "sv.cargar.json.wizard"
    _description = "Wizard para Cargar JSON de DTE"

    json_file = fields.Binary(
        "Archivo JSON", required=True, help="Seleccione el archivo JSON a procesar"
    )
    filename = fields.Char("Nombre del archivo")
    forzar_duplicado = fields.Boolean("Forzar creación de duplicado", default=False)
    datos_factura_existente = fields.Text("Datos de factura existente", readonly=True)
    factura_duplicada_id = fields.Many2one(
        "account.move", string="Factura Duplicada", readonly=True
    )

    def action_procesar_json(self):
        self.ensure_one()

        if not self.filename or not self.filename.lower().endswith(".json"):
            raise UserError("Por favor, seleccione un archivo con extensión .json")
        try:
            content = base64.b64decode(self.json_file)
            file_content = None

            encodings = ["utf-8-sig", "utf-8", "latin-1", "cp1252", "iso-8859-1"]

            for encoding in encodings:
                try:
                    file_content = content.decode(encoding).lstrip()
                    print(f"✅ [Wizard] JSON decodificado con {encoding}")
                    break
                except (UnicodeDecodeError, AttributeError):
                    continue

            if not file_content:
                print("⚠️ [Wizard] Usando decodificación con errores='ignore'")
                file_content = content.decode("utf-8", errors="ignore").lstrip()

            file_content = re.sub(
                r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]", "", file_content
            )

            json_data = json.loads(file_content)
            print(f"✅ [Wizard] JSON parseado correctamente: {self.filename}")

        except json.JSONDecodeError as e:
            raise UserError(
                f"El archivo JSON no tiene un formato válido: {str(e)[:100]}"
            )
        except Exception as e:
            raise UserError(f"Error al leer el archivo: {str(e)}")

        # Crear factura
        try:
            move = self.env["account.move"].crear_factura_dte(
                json_data, forzar_duplicado=self.forzar_duplicado
            )
        except UserError as e:
            error_msg = str(e)

            if "DUPLICADO:" in error_msg and not self.forzar_duplicado:
                try:
                    duplicado_id = int(error_msg.split("DUPLICADO:")[1].split(":")[0])
                    mensaje_limpio = ":".join(error_msg.split(":")[2:])
                except:
                    duplicado_id = False
                    mensaje_limpio = error_msg

                self.write(
                    {
                        "forzar_duplicado": True,
                        "datos_factura_existente": mensaje_limpio,
                        "factura_duplicada_id": duplicado_id if duplicado_id else False,
                    }
                )

                return {
                    "name": "⚠️ Confirmación de Duplicado",
                    "type": "ir.actions.act_window",
                    "res_model": "sv.cargar.json.wizard",
                    "view_mode": "form",
                    "res_id": self.id,
                    "target": "new",
                    "context": {"mostrar_advertencia": True},
                }
            else:
                raise

        try:
            move.write(
                {
                    "proveedor_json": self.json_file,
                    "proveedor_json_filename": self.filename,
                }
            )
            print(f"json almacenado en factura: {self.filename}")
        except Exception as e:
            print(f"⚠️ Error almacenando JSON: {e}")

        return {
            "name": "Factura de Proveedor DTE",
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "view_mode": "form",
            "res_id": move.id,
            "target": "current",
        }

    def action_abrir_factura_duplicada(self):
        """Abre la factura duplicada existente"""
        self.ensure_one()
        if not self.factura_duplicada_id:
            raise UserError("No hay factura duplicada para abrir")

        return {
            "name": "Factura Existente",
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "view_mode": "form",
            "res_id": self.factura_duplicada_id.id,
            "target": "current",
        }
