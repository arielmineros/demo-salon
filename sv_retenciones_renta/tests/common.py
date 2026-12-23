# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import TransactionCase


class SvRetentionCommon(TransactionCase):
    """Datos base: compañía salvadoreña, tipo de retención con porcentaje y beneficiarios."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('sv_retenciones_renta.group_sv_retention_manager')
        cls.company = cls.env['res.company'].create({
            'name': 'Retenciones SV',
            'country_id': cls.env.ref('base.sv').id,
            'currency_id': cls.env.ref('base.USD').id,
        })
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.company._sv_ret_apply_defaults()
        cls.code_11 = cls.env.ref('sv_retenciones_renta.income_code_11')
        cls.code_01 = cls.env.ref('sv_retenciones_renta.income_code_01')
        cls.code_60 = cls.env.ref('sv_retenciones_renta.income_code_60')
        cls.rtype = cls.env['sv.retention.type'].create({
            'name': 'Servicios profesionales (prueba)',
            'code': 'TEST_SERV',
            'company_id': cls.company.id,
            'origin': 'any',
            'classification': 'acreditable',
            'income_code_id': cls.code_11.id,
            'operation_type': '1',
            'f14_classification': '2',
            'sector': '4',
            'cost_type': '2',
            'rate_ids': [(0, 0, {'rate': 10.0, 'date_from': date(2000, 1, 1), 'legal_basis': 'Prueba'})],
        })
        cls.partner = cls.env['res.partner'].create({
            'name': 'Pérez López, Juan',
            'nombres': 'Juan',
            'apellidos': 'Pérez López',
            'dui': '01234567-8',
            'country_id': cls.env.ref('base.sv').id,
        })
        cls.partner_company = cls.env['res.partner'].create({
            'name': 'Servicios Técnicos, S.A. de C.V.',
            'is_company': True,
            'nit': '0614-010101-101-1',
            'country_id': cls.env.ref('base.sv').id,
        })
        cls.foreign = cls.env['res.partner'].create({
            'name': 'Foreign Supplier LLC',
            'is_company': True,
            'country_id': cls.env.ref('base.us').id,
        })

    @classmethod
    def _record(cls, **values):
        """Retención manual ya contabilizada (sin asiento), lista para incluir en un período."""
        defaults = {
            'company_id': cls.company.id,
            'origin': 'manual',
            'partner_id': cls.partner.id,
            'retention_type_id': cls.rtype.id,
            'income_code_id': cls.code_11.id,
            'date': date(2026, 3, 15),
            'base_amount': 1000.0,
            'rate': 10.0,
            'amount': 100.0,
            'operation_type': '1',
            'f14_classification': '2',
            'sector': '4',
            'cost_type': '2',
            'state': 'posted',
        }
        defaults.update(values)
        return cls.env['sv.retention.record'].create(defaults)
