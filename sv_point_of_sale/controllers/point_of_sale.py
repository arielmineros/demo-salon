import json
import psycopg2
from odoo import http
from odoo.http import request
import base64

class PosCustomController(http.Controller):
    @http.route('/pos/custom/invoice_info', type='http', auth='public', methods=['POST'], csrf=False)
    def pos_custom_invoice_info(self, **kw):
        print("-------------------------------------------------------------------")
        try:
            data = json.loads(request.httprequest.data.decode('utf-8'))
            print("✅ Datos recibidos:", data)
            print("😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥")
            
            order_id = data.get('order_id')
            
            if not order_id:
                print("⛔ No se recibió order_id")
                return json.dumps({'error': 'No se recibió order_id'})            
            order = request.env['pos.order'].sudo().browse(int(order_id))
            
            if not order or not order.exists():
                print("⛔ Orden no encontrada")
                return json.dumps({'error': 'Orden no encontrada'})
        
            
        
            if order.account_move:
                print("✅ Factura encontrada:", order.account_move.name)
                
                try:
                    if not order.account_move.uuid and order.account_move.state == 'posted':
                        print("🔄 Generando DTE...")
                        order.account_move.generar_solo_fe()
                    if not order.account_move.base64_qr_invoice:
                        order.account_move.compute_qr_factura()
                    if not order.account_move.qr:
                        order.account_move.compute_qr()
                        
                       
                        
                    

                except Exception as e:
                    print(f"❌ Error al generar QR: {str(e)}")
                
                result = {
                    'name': order.account_move.name or '',
                    'invoice_id': order.account_move.id or 0,
                    'tipo_documento': order.account_move.tipo_documento_id.fe_tipo_doc_id.codigo or '',
                }
                if order.account_move.qr:
                    result['qr'] = order.account_move.base64_qr
                if order.account_move.base64_qr_invoice:
                    result['qr_invoice'] = order.account_move.base64_qr_invoice
                try:
                    if order.account_move.invoice_date:
                        result['date_invoice'] = order.account_move.invoice_date.strftime('%Y-%m-%d')
                except (AttributeError, ValueError) as e:
                    print(f"Error al acceder a invoice_date: {str(e)}")
                    result['date_invoice'] = ''
                
                try:
                    if 'uuid' in order.account_move._fields:
                        result['uuid'] = order.account_move.uuid or ''
                    else:
                        result['uuid'] = ''
                    if 'control' in order.account_move._fields:
                        result['control'] = order.account_move.control or ''
                   
                except Exception as e:
                    print(f"Error al acceder a uuid: {str(e)}")
                    result['uuid'] = ''
                print("😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥")
                print("Resultado a enviar:", result)
                # if not order.account_move.sello:
                #     move_id = order.account_move.id
                #     request.env.cr.after('commit', lambda: request.env['account.move'].sudo().browse(move_id).generar_fe())
                return json.dumps(result)
            else:
                print("⛔ La orden no tiene factura aún")
                return json.dumps({'error': 'No tiene factura'})
        except Exception as e:
            print(f"❌ valio la que chupa rene : {str(e)}")
            return json.dumps({'error': f'Error en el servidor: {str(e)}'})
        
    # @http.route('/factura/generar_dte', type='http', auth='public', methods=['POST'], csrf=False)
    # def generar_dte_manual(self, **kw):
    #     print("-------------------------------------------------------------------")
    #     try:
    #         data = json.loads(request.httprequest.data.decode('utf-8'))
    #         print("Datos recibidos para generar DTE:", data)

    #         factura_id = data.get('factura_id')
    #         if not factura_id:
    #             return request.make_response(json.dumps({'error': 'ID de factura no proporcionado'}), headers=[('Content-Type', 'application/json')])

    #         factura = request.env['account.move'].sudo().browse(int(factura_id))
    #         if factura.exists():
    #             if not factura.sello:
    #                 factura.generar_fe()
    #                 return request.make_response(json.dumps({'success': True, 'message': f'DTE generado para {factura.name}'}), headers=[('Content-Type', 'application/json')])
    #             else:
    #                 return request.make_response(json.dumps({'success': False, 'message': 'La factura ya tiene sello'}), headers=[('Content-Type', 'application/json')])
    #         else:
    #             return request.make_response(json.dumps({'error': 'Factura no encontrada'}), headers=[('Content-Type', 'application/json')])
    #     except Exception as e:
    #         return request.make_response(json.dumps({'error': str(e)}), headers=[('Content-Type', 'application/json')])

    @http.route('/factura/generar_dte', type='http', auth='user', methods=['POST'], csrf=False)
    def generar_dte_manual(self, **kw):
        print("-------------------------------------------------------------------")
        try:
            data = json.loads(request.httprequest.data.decode('utf-8'))
            print("Datos recibidos para generar DTE:", data)

            factura_id = data.get('factura_id')
            if not factura_id:
                return request.make_response(
                    json.dumps({'error': 'ID de factura no proporcionado'}),
                    headers=[('Content-Type', 'application/json')]
                )

            factura = request.env['account.move'].sudo().browse(int(factura_id))
            if not factura.exists():
                return request.make_response(
                    json.dumps({'error': 'Factura no encontrada'}),
                    headers=[('Content-Type', 'application/json')]
                )

            if not factura.sello:
                factura.generar_fe()
                if factura.sello:
                    return request.make_response(
                        json.dumps({
                            'success': True,
                            'message': f'DTE generado para {factura.name}',
                            'dte_estado': factura.dte_estado,
                        }),
                        headers=[('Content-Type', 'application/json')]
                )
                else:
                    return request.make_response(
                        json.dumps({
                            'success': False,
                            'message': 'No se pudo generar el DTE',
                            'dte_estado': factura.dte_estado,
                        }),
                        headers=[('Content-Type', 'application/json')]
                    )



        except psycopg2.Error:
            # los errores de concurrencia los reintenta Odoo; atraparlos deja la transacción abortada
            raise
        except Exception as e:
            return request.make_response(
                json.dumps({'error': str(e)}),
                headers=[('Content-Type', 'application/json')]
            )


    @http.route('/pos/custom/company_info', type='http', auth='public', csrf=False, methods=['POST'])
    def get_company_info(self, **kwargs):
        try:
            body = request.httprequest.data
            data = json.loads(body.decode('utf-8'))  
            company_id = data.get('company_id')

            if not company_id:
                return request.make_response(
                    json.dumps({'error': 'ID de compañía no proporcionado'}),
                    headers=[('Content-Type', 'application/json')]
                )

            company = request.env['res.company'].sudo().browse(int(company_id))
            if not company.exists():
                return request.make_response(
                    json.dumps({'error': 'Compañía no encontrada'}),
                    headers=[('Content-Type', 'application/json')]
                )

            result = {
                'id': company.id,
                'nit': company.partner_id.nit,
                'nrc': company.partner_id.nrc,
                'actividad': company.partner_id.fe_actividad_id.name,
                'municipio': company.partner_id.fe_municipio_id.name,
            }

            return request.make_response(
                json.dumps({'result': result}),
                headers=[('Content-Type', 'application/json')]
            )

        except Exception as e:
            return request.make_response(
                json.dumps({'error': str(e)}),
                headers=[('Content-Type', 'application/json')]
            )

    @http.route('/account/descargar_factura/<int:invoice_id>/<string:tipo>', type='http', auth='user', website=True)
    def descargar_factura_pdf(self, invoice_id, tipo):
        invoice = request.env['account.move'].browse(invoice_id).sudo()
        if not invoice.exists():
            return request.not_found()

        if tipo == 'factura':
            report_name = 'sv_point_of_sale.dte_ticket_custom'
        elif tipo == 'ccf':
            report_name = 'sv_point_of_sale.dte_ticket_custom_ccf'
        else:
            return request.not_found(description="Tipo de documento no válido.")

        pdf_content, _ = request.env['ir.actions.report']._render_qweb_pdf(
            report_name,
            res_ids=invoice.ids
        )

        filename = f"{tipo.upper()}{invoice.control or invoice.name}.pdf"

        headers = [
        ('Content-Type', 'application/pdf'),
        ('Content-Disposition', f'attachment; filename="{filename}"'),
    ]

        return request.make_response(pdf_content, headers)


    @http.route('/pos/invoice/public/<int:invoice_id>', type='http', auth='public', website=True)
    def consultaInvoicePublic(self, invoice_id, token=None):
        try:
            invoice = request.env['account.move'].browse(invoice_id).sudo()
            if not invoice.exists() or not token or token != invoice.access_token:
                print("-------------------------------------------------------------")
                print(token)
                print("⛔ Factura no encontrada o token inválido")
                
                return request.not_found()
            if not invoice.sello:
                return request.render('sv_point_of_sale.template_nocontrol', {
        'invoice': invoice,
    })

            report_name = 'sv_fe.dte_report_dte_general'
            pdf_content, _ = request.env['ir.actions.report']._render_qweb_pdf(
                report_name,
                res_ids=invoice.ids
            )

            filename = f"{invoice.control or invoice.name}.pdf"
            headers = [
            ('Content-Type', 'application/pdf'),
            ('Content-Disposition', f'inline; filename="{filename}"'),
            ('X-Robots-Tag', 'noindex, nofollow, noarchive'),  
        ]


            return request.make_response(pdf_content, headers)
        
        except Exception as e:
            print(f"❌ Error en la consulta pública de la factura: {str(e)}")
            return request.not_found()
