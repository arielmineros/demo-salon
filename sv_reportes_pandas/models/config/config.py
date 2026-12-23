# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import UserError

class ResCompany(models.Model):
    _inherit = 'res.company'
    
    nivel_uno_digitos = fields.Integer(
        string="Dígitos Nivel 1", 
        default=1,
        help="Cantidad de dígitos para cuentas de nivel 1 (ej: 1, 2, 3)"
    )
    nivel_dos_digitos = fields.Integer(
        string="Dígitos Nivel 2", 
        default=2,
        help="Cantidad de dígitos para cuentas de nivel 2 (ej: 11, 12, 21)"
    )
    nivel_tres_digitos = fields.Integer(
        string="Dígitos Nivel 3", 
        default=4,
        help="Cantidad de dígitos para cuentas de nivel 3 (ej: 1101, 1102)"
    )
    nivel_cuatro_digitos = fields.Integer(
        string="Dígitos Nivel 4", 
        default=6,
        help="Cantidad de dígitos para cuentas de nivel 4 (ej: 110101, 110102)"
    )
    nivel_cinco_digitos = fields.Integer(
        string="Dígitos Nivel 5", 
        default=8,
        help="Cantidad de dígitos para cuentas de nivel 5"
    )
    nivel_seis_digitos = fields.Integer(
        string="Dígitos Nivel 6", 
        default=10,
        help="Cantidad de dígitos para cuentas de nivel 6"
    )
    nivel_siete_digitos = fields.Integer(
        string="Dígitos Nivel 7", 
        default=12,
        help="Cantidad de dígitos para cuentas de nivel 7"
    )
    
    def action_configurar_niveles_cuentas(self):
        """Configura automáticamente los niveles de las cuentas"""
        
        # Mapeo de dígitos a niveles
        digitos_a_nivel = {
            self.nivel_uno_digitos: 1,
            self.nivel_dos_digitos: 2,
            self.nivel_tres_digitos: 3,
            self.nivel_cuatro_digitos: 4,
            self.nivel_cinco_digitos: 5,
            self.nivel_seis_digitos: 6,
            self.nivel_siete_digitos: 7,
        }
        
        # Buscar todos los grupos de cuentas de esta compañía
        grupos = self.env['account.group'].search([
            ('company_id', '=', self.id),
            ('code_prefix_start', '!=', False)
        ])
        
        if not grupos:
            raise UserError("No se encontraron grupos de cuentas para procesar.")
        
        procesados = 0
        sin_nivel = 0
        
        for grupo in grupos:
            # Limpiar el código y contar dígitos
            codigo_limpio = ''.join(filter(str.isdigit, str(grupo.code_prefix_start)))
            
            if codigo_limpio:
                cantidad_digitos = len(codigo_limpio)
                nivel = digitos_a_nivel.get(cantidad_digitos)
                
                if nivel:
                    grupo.nivel = nivel
                    procesados += 1
                else:
                    sin_nivel += 1
            else:
                sin_nivel += 1
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Configuración Completada',
                'message': f'Grupos procesados: {procesados}\nGrupos sin nivel: {sin_nivel}',
                'type': 'success',
                'sticky': False,
            }
        }

class AccountGroup(models.Model):
    _inherit = 'account.group'
    
    nivel = fields.Integer(
        string="Nivel",
        help="Nivel jerárquico de la cuenta basado en la cantidad de dígitos del código"
    )