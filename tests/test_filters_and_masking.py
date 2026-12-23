from __future__ import annotations

from itertools import product

from tests.support import (
    FRAMEWORK_NOTE, GOODS, HIDDEN, LEASING, SERVICES, WORKS, RadarCase, Record, contract, cpv, entity, fold, squeeze,
)


class EligibilityTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        records = [
            contract('900000801', tipoContrato=[GOODS]),
            contract('900000802', tipoContrato=[SERVICES]),
            contract('900000803', tipoContrato=[LEASING]),
            contract('900000804', dataCelebracaoContrato='2026-10-24', prazoExecucao=180),
            contract('900000805', precoContratual=10000.0),
            contract('900000811', tipoContrato=[WORKS]),
            contract('900000812', tipoContrato=[SERVICES, WORKS]),
            contract('900000813', dataFechoContrato='2026-12-01', tipoFimContrato='Cumprimento integral do contrato'),
            contract('900000814', dataFechoContrato='2026-12-01'),
            contract('900000815', tipoFimContrato='Cumprimento integral do contrato'),
            contract('900000816', estadoContrato='Em Anulação'),
            contract('900000817', dataCelebracaoContrato='2026-10-25', prazoExecucao=179),
            contract('900000818', precoContratual=9999.99),
            contract('900000819', dataCelebracaoContrato=''),
        ]
        return {2026: (records, [])}

    def test_t07_defaults_keep_only_eligible_contracts(self) -> None:
        expected = {'900000801', '900000802', '900000803', '900000804', '900000805'}
        for all_open in (False, True):
            with self.subTest(all_open=all_open):
                self.assert_listed(expected, self.report(all_open=all_open))

    def test_t07_each_exclusion_alone(self) -> None:
        excluded = {
            'works': '900000811',
            'services mixed with works': '900000812',
            'closed': '900000813',
            'close date only': '900000814',
            'end reason only': '900000815',
            'being annulled': '900000816',
            '179 days': '900000817',
            '9 999.99 EUR': '900000818',
            'no signing date': '900000819',
        }
        listed = self.report().ids
        for reason, number in excluded.items():
            with self.subTest(reason=reason):
                self.assertNotIn(number, listed)

    def test_t07_exact_limits_are_included(self) -> None:
        report = self.report()
        self.assertEqual('180', report.row('900000804')['deadline_days'])
        self.assertEqual('2027-04-22', report.row('900000804')['estimated_end'])
        self.assertEqual('10000.00', report.row('900000805')['price_eur'])

    def test_t07_limits_can_be_changed_in_the_settings(self) -> None:
        settings = '''
[filters]
min_deadline_days = 179
min_price = 9999
excluded_statuses = []
include_closed = true
'''
        expected = {
            '900000801', '900000802', '900000803', '900000804', '900000805',
            '900000813', '900000814', '900000815', '900000816', '900000817', '900000818',
        }
        self.assert_listed(expected, self.report(settings=settings))


class PrefixTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        north = [entity('509990010', 'Câmara Municipal de Vila Exemplo', 'PT11A')]
        south = [entity('509990029', 'Município da Ficção', 'PT170', 'Grande Lisboa')]
        records = [
            contract('900000821', CPV=[cpv('79341000-6')], adjudicante=north),
            contract('900000822', CPV=[cpv('79800000-2')], adjudicante=south),
            contract('900000823', CPV=[cpv('15793410-0')], adjudicante=north),
            contract('900000824', CPV=[cpv('72000000-5')], adjudicante=south + north),
            contract('900000825', CPV=[cpv('72000000-5'), cpv('79341000-6', 'Secundário')], adjudicante=south),
            contract('900000826', CPV=None, adjudicante=None),
        ]
        return {2026: (records, [])}

    def test_t08_no_filter_keeps_every_contract(self) -> None:
        everything = {f'90000082{digit}' for digit in range(1, 7)}
        self.assert_listed(everything, self.report())

    def test_t08_cpv_prefix(self) -> None:
        self.assert_listed({'900000821', '900000822'}, self.report(settings='[filters]\ncpv_prefixes = ["79"]\n'))

    def test_t08_nuts_prefix(self) -> None:
        self.assert_listed(
            {'900000821', '900000823', '900000824'}, self.report(settings='[filters]\nnuts_prefixes = ["PT11"]\n')
        )

    def test_t08_both_prefixes(self) -> None:
        settings = '[filters]\ncpv_prefixes = ["79"]\nnuts_prefixes = ["PT11"]\n'
        self.assert_listed({'900000821'}, self.report(settings=settings))

    def test_t08_several_prefixes_match_any(self) -> None:
        settings = '[filters]\ncpv_prefixes = ["793", "72"]\n'
        self.assert_listed({'900000821', '900000824', '900000825'}, self.report(settings=settings))


class FrameworkTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        records = [
            contract('900000901', numAcordoQuadro='AQ-EXEMPLO-01'),
            contract('900000902', tipoprocedimento='Ao abrigo de acordo-quadro (art.º 258.º)'),
            contract('900000903', tipoprocedimento='Ao abrigo de acordo-quadro (art.º 259.º)'),
            contract('900000904'),
            contract('900000905', numAcordoQuadro=None),
        ]
        return {2026: (records, [])}

    def test_t09_framework_contracts_are_marked_in_csv_and_html(self) -> None:
        report = self.report()
        for number in ('900000901', '900000902', '900000903'):
            with self.subTest(number=number):
                self.assertEqual('yes', report.row(number)['framework_agreement'])
                self.assertIn(FRAMEWORK_NOTE, report.html_row(number))

    def test_t09_other_contracts_are_not_marked(self) -> None:
        report = self.report()
        for number in ('900000904', '900000905'):
            with self.subTest(number=number):
                self.assertEqual('no', report.row(number)['framework_agreement'])
                self.assertNotIn(FRAMEWORK_NOTE, report.html_row(number))


HIDDEN_NIFS = (
    '199990018', '299990010', ' 299 990 028\t', '399990011', '409990019', '459990012', '709990014', '809990016',
    '909990018', '919990010', '999999990', '509990089', '51234567', '5123456789', '-', '',
)
HIDDEN_NAMES = ('Helena Fictícia Marques', 'Exemplo, Lda')
HIDDEN_SUPPLIERS = {
    str(900001001 + position): who for position, who in enumerate(product(HIDDEN_NIFS, HIDDEN_NAMES))
}
SHOWN_SUPPLIERS = {
    '900001041': ('509990088', 'Associação Modelo'),
    '900001042': ('509990460', 'Rui Inventado Teixeira'),
    '900001043': ('609990012', 'Amostra Ibérica, S.A.'),
    '900001044': (' 609 990 012\t', 'Carlota Imaginada Nunes'),
    '900001045': ('989990010', 'Ficção Digital Unipessoal'),
    '900001046': ('989990010', 'Duarte Suposto Faria'),
}
UNMASKED = '[privacy]\nhide_natural_persons = false\n'


class MaskingTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        suppliers = HIDDEN_SUPPLIERS | SHOWN_SUPPLIERS
        records = [contract(number, adjudicatarios=[entity(*who)]) for number, who in suppliers.items()]
        records[0]['objectoContrato'] = 'Prestação de serviços por HELENA FICTICIA MARQUES em regime de avença'
        together = [
            entity('299990036', 'Vera Irreal Campos'),
            entity('509990088', 'Tomás Simulado Prates'),
            entity('-', 'Amostra Oculta, Lda'),
        ]
        records.append(contract('900001051', adjudicatarios=together))
        return {2026: (records, [])}

    def test_t10_suppliers_without_an_organisation_nif_are_hidden_in_csv_and_html(self) -> None:
        report = self.report()
        visible = fold(report.visible)
        for number, (nif, name) in HIDDEN_SUPPLIERS.items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(HIDDEN, report.row(number)['supplier'])
                self.assertIn(HIDDEN, report.html_row(number))
                self.assertNotIn(fold(name), visible)
                if nif not in ('-', ''):
                    self.assertNotIn(nif.strip(), visible)
                    self.assertNotIn(''.join(nif.split()), visible)

    def test_t10_suppliers_with_an_organisation_nif_are_shown_in_csv_and_html(self) -> None:
        report = self.report()
        for number, (nif, name) in SHOWN_SUPPLIERS.items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(name, report.row(number)['supplier'])
                self.assertIn(name, report.html_row(number))
                self.assertNotIn(HIDDEN, report.html_row(number))

    def test_t10_only_suppliers_without_an_organisation_nif_are_hidden_among_several(self) -> None:
        report = self.report()
        expected = f'{HIDDEN} | Tomás Simulado Prates | {HIDDEN}'
        self.assertEqual(expected, report.row('900001051')['supplier'])
        self.assertIn(expected, report.html_row('900001051'))
        for name in ('Vera Irreal Campos', 'Amostra Oculta, Lda'):
            with self.subTest(name=name):
                self.assertNotIn(fold(name), fold(report.visible))

    def test_t10_hidden_name_is_removed_from_the_object(self) -> None:
        report = self.report()
        expected = 'Prestação de serviços por [hidden] em regime de avença'
        self.assertEqual(expected, report.row('900001001')['object'])
        self.assertIn(expected, report.html_row('900001001'))

    def test_t10_suppliers_without_an_organisation_nif_are_hidden_in_the_draft(self) -> None:
        for number, (nif, name) in HIDDEN_SUPPLIERS.items():
            with self.subTest(nif=nif, name=name):
                completed, path = self.draft(number, f'draft-{number}.txt')
                self.assert_ok(completed)
                text = fold(path.read_text(encoding='utf-8'))
                self.assertNotIn(fold(name), squeeze(text))
                if nif not in ('-', ''):
                    self.assertNotIn(''.join(nif.split()), ''.join(text.split()))

    def test_t10_suppliers_with_an_organisation_nif_are_shown_in_the_draft(self) -> None:
        for number, (nif, name) in SHOWN_SUPPLIERS.items():
            with self.subTest(nif=nif, name=name):
                completed, path = self.draft(number, f'draft-{number}.txt')
                self.assert_ok(completed)
                self.assertIn(name, squeeze(path.read_text(encoding='utf-8')))

    def test_t10_a_setting_turns_masking_off(self) -> None:
        report = self.report(settings=UNMASKED)
        for number, (nif, name) in (HIDDEN_SUPPLIERS | SHOWN_SUPPLIERS).items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(name, report.row(number)['supplier'])
                self.assertIn(name, report.html_row(number))
        self.assertIn('HELENA FICTICIA MARQUES', report.row('900001001')['object'])
        self.assertEqual(
            'Vera Irreal Campos | Tomás Simulado Prates | Amostra Oculta, Lda', report.row('900001051')['supplier']
        )
