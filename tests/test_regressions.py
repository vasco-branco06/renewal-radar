from __future__ import annotations

from html import unescape

from tests.support import (
    FRAMEWORK_NOTE,
    GOODS,
    HIDDEN,
    SENDER,
    WORKS,
    RadarCase,
    Record,
    base_link,
    contract,
    entity,
    fold,
    squeeze,
)

PROCEDURES = {
    '900001201': ('Ao abrigo do art.º 259.º', 'yes'),
    '900001202': ('Ao abrigo do artigo 258.º', 'yes'),
    '900001203': ('Ao abrigo da Lei n.º 258/2021', 'no'),
}
OBJECTS = {
    '900001221': ('\ufeff=1+1', "'\ufeff=1+1"),
    '900001222': ('\u200b=1+1', "'\u200b=1+1"),
    '900001223': ('\uff1d1+1', "'\uff1d1+1"),
    '900001224': ('Limpeza de edifícios', 'Limpeza de edifícios'),
}
HIDDEN_BY_NIF_45 = {
    '900001401': ('459990012', 'Olívia Inventada Serrano'),
    '900001402': ('459990020', 'Xavier Fictício Moreira'),
    '900001403': (' 459990039 ', 'Noémia Imaginária Falcão'),
    '900001404': ('459 990 047', 'Baltasar Suposto Leiria'),
    '900001405': ('\t459990055\t', 'Quitéria Simulada Ramos'),
    '900001406': ('459\t990\t063', 'Valdemar Hipotético Brito'),
    '900001407': ('459990071', 'Zorba Inventado, Lda'),
}
HIDDEN_BY_OTHER_NIF_4 = {
    '900001413': ('409990019', 'Estúdio Inventado Sul, Lda'),
    '900001414': ('449990010', 'Armazém Simulado Nascente, S.A.'),
    '900001415': ('469990015', 'Viveiro Suposto Central, Lda'),
}
HIDDEN_BY_NIF_SERIES = {
    '900001421': ('709990014', 'Leopoldina Inventada Tavares'),
    '900001422': ('719990017', 'Hermínio Fictício Barroso'),
    '900001423': ('749990015', 'Celestina Imaginária Pacheco'),
    '900001424': ('809990016', 'Anselmo Suposto Vilar'),
    '900001425': ('819990019', 'Domitília Simulada Queirós'),
    '900001426': ('909990018', 'Eleutério Hipotético Neves'),
    '900001427': ('919990010', 'Gertrudes Inventada Salgado'),
    '900001428': ('999999990', 'Firmino Imaginário Castanho'),
}
HIDDEN_BY_PLACEHOLDER_NIF = {
    '900001211': ('000000000', 'Beatriz Imaginária Lopes'),
    '900001212': ('000000000', 'Exemplo, Lda'),
}
SHOWN_BY_ORGANISATION_NIF = {
    '900001411': ('509990452', 'Atelier Imaginário Norte'),
    '900001412': ('545990017', 'Oficina Fictícia Poente'),
    '900001441': ('509990460', 'Rui A. S., Prates'),
    '900001442': ('609990012', 'Miradouro Inventado das Marés'),
    '900001443': ('989990010', 'Farol Imaginário Boreal'),
}
SEVERAL_SUPPLIERS = {
    '900001451': (
        ('-', 'Orlando Inventado Peixoto'),
        ('509990452', 'Tipografia Fictícia Nascente'),
        ('259990018', 'Madalena Suposta Arruda'),
        ('609990012', 'Serralharia Imaginária Poente'),
    ),
    '900001452': (
        ('259990018', 'Madalena Suposta Arruda'),
        ('509990452', 'Tipografia Fictícia Nascente'),
    ),
}
UNMASKED = SENDER + '[privacy]\nhide_natural_persons = false\n'
PERSON = 'Ilda Inventada Moura'
MASKED_OBJECTS = {
    '900001501': ('299990010', PERSON, 'Aulas, NIF 299990010, em 2026', 'Aulas, NIF {}, em 2026'),
    '900001502': ('299990010', PERSON, 'Aulas (299 990 010)', 'Aulas ({})'),
    '900001503': ('299990010', PERSON, 'Aulas por 299.990.010.', 'Aulas por {}.'),
    '900001504': ('PT299990010', PERSON, 'Aulas, NIF PT299990010', 'Aulas, NIF {}'),
    '900001505': ('299990010', PERSON, 'Aulas, NIF pt 299\u00a0990\u00a0010', 'Aulas, NIF {}'),
    '900001506': ('299990010', PERSON, f'Aulas por {PERSON}, NIF:299990010', 'Aulas por {}, NIF:{}'),
    '900001507': ('299.990.010', PERSON, 'Aulas, NIF 299990010', 'Aulas, NIF {}'),
    '900001508': ('299990010', PERSON, 'Lote 3 299990010 2026', 'Lote 3 {} 2026'),
    '900001509': ('299990010', PERSON, 'Em 2026 299 990 010 12 meses', 'Em 2026 {} 12 meses'),
    '900001510': ('299990010', PERSON, 'Lote 3 299.990.010 100 horas', 'Lote 3 {} 100 horas'),
    '900001511': ('299990010', PERSON, 'NIF 299 990 010 180 dias', 'NIF {} 180 dias'),
    '900001512': ('299990010', PERSON, 'Lote 3 299 990 010', 'Lote 3 {}'),
    '900001513': ('299990010', PERSON, 'NIF 299990010.2 turmas', 'NIF {}.2 turmas'),
    '900001514': ('299990010', PERSON, '1.299990010', '1.{}'),
    '900001515': ('299990010', PERSON, 'Aulas, NIF299-990-010', 'Aulas, NIF{}'),
    '900001516': ('12345678Z', PERSON, 'Aulas, ref. 12345678z', 'Aulas, ref. {}'),
    '900001517': ('ESB12345674', PERSON, 'Aulas (es b-12.345.674)', 'Aulas ({})'),
    '900001518': ('B-1234 5674', PERSON, 'Aulas, n.\u00baB12345674', 'Aulas, n.\u00ba{}'),
    '900001519': ('29999001', PERSON, 'Aulas, ref. 29999001', 'Aulas, ref. {}'),
    '900001520': ('PT12345678Z', PERSON, 'Aulas, ref. PT 12345678Z', 'Aulas, ref. {}'),
    '900001523': ('A1234', PERSON, 'Aulas, ref. a1234', 'Aulas, ref. {}'),
    '900001524': ('-', 'Ana Sá', 'Mariana Sabugal, Ana Sabugal e Ana S\u00c1', 'Mariana Sabugal, Ana Sabugal e {}'),
    '900001525': ('-', 'Ana Sá', '2Ana Sá3, (Ana Sá) e Dr.\u00aaAna Sá', '2{}3, ({}) e Dr.\u00aa{}'),
    '900001526': ('-', 'Mª Sá', 'Aulas de M\u00aa Sá e Ma Sá', 'Aulas de {} e {}'),
    '900001527': ('-', PERSON, f'Aulas por {PERSON}s, sala 2', 'Aulas por {}s, sala 2'),
    '900001528': ('-', 'Ilda Inventada de Moura', 'Aulas porIlda Inventada de Moura', 'Aulas por{}'),
    '900001529': ('-', 'Ana - Sá', 'Mariana - Sabugal e Ana - Sá', 'Mariana - Sabugal e {}'),
    '900001521': ('299990010', 'Sá', 'Aulas de SÁ e Sá, no Sabugal, com Rosa', 'Aulas de {} e {}, no Sabugal, com Rosa'),
    '900001522': ('299990010', 'A. B', 'Aulas de A. B, sala A. Branca', 'Aulas de {}, sala A. Branca'),
}
KEPT_OBJECTS = {
    '900001531': ('299990010', PERSON, 'Refs 3299990010, 2999900101 e 3299 990 010'),
    '900001532': ('12345678Z', PERSON, 'Refs 12345678ZA, A12345678Z e 012345678Z'),
    '900001533': ('A123', PERSON, 'Aulas, ref. A123'),
    '900001534': ('-', PERSON, 'Aulas - NIF 299990010 - sala 0'),
    '900001535': ('', PERSON, 'Aulas, NIF 299990010, sala 0'),
    '900001536': ('n/a', PERSON, 'Aulas n/a, sala 0'),
    '900001537': ('999999999', PERSON, 'Aulas, ref. 999999999'),
    '900001542': ('00000', PERSON, 'Aulas, ref. 00000'),
    '900001543': ('ABCDEF', PERSON, 'Aulas, ref. ABCDEF'),
    '900001544': ('-', '1', 'Aulas em 2100, sala B1'),
    '900001538': ('509990452', 'Atelier Imaginário Norte', 'Obra, NIF 509990452'),
    '900001539': ('-', '-', 'Aulas - sala 0. Fim'),
    '900001540': ('-', '.', 'Aulas - sala 0. Fim'),
    '900001541': ('-', '', 'Aulas - sala 0. Fim'),
}
WARNED_CONTRACTS = {
    '900001601': ({'tipoContrato': [WORKS]}, ['public works']),
    '900001602': ({'tipoContrato': [GOODS, ' EMPREITADAS  de obras publicas ']}, ['public works']),
    '900001603': ({'estadoContrato': 'Em Anulação'}, ['has the status Em Anula']),
    '900001604': ({'estadoContrato': ' em anulação '}, ['has the status em anula']),
    '900001605': ({'tipoContrato': [WORKS], 'estadoContrato': 'Em Anulação'}, ['public works', 'has the status Em Anula']),
    '900001606': ({}, []),
}


class RegressionTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        records = [contract(number, tipoprocedimento=text) for number, (text, _) in PROCEDURES.items()]
        records += [contract(number, objectoContrato=source) for number, (source, _) in OBJECTS.items()]
        suppliers = (
            HIDDEN_BY_NIF_45
            | HIDDEN_BY_OTHER_NIF_4
            | HIDDEN_BY_NIF_SERIES
            | HIDDEN_BY_PLACEHOLDER_NIF
            | SHOWN_BY_ORGANISATION_NIF
        )
        records += [
            contract(number, adjudicatarios=[entity(nif, name)], objectoContrato=f'Serviços prestados por {name}')
            for number, (nif, name) in suppliers.items()
        ]
        records += [
            contract(number, adjudicatarios=[entity(nif, name) for nif, name in several])
            for number, several in SEVERAL_SUPPLIERS.items()
        ]
        texts = {number: (nif, name, text) for number, (nif, name, text, _) in MASKED_OBJECTS.items()} | KEPT_OBJECTS
        records += [
            contract(number, adjudicatarios=[entity(nif, name)], objectoContrato=text)
            for number, (nif, name, text) in texts.items()
        ]
        records += [
            contract(number, objectoContrato='Pintura', **changes) for number, (changes, _) in WARNED_CONTRACTS.items()
        ]
        return {2026: (records, [])}

    def draft_of(self, number: str, label: str, settings: str = SENDER) -> str:
        completed, path = self.draft(number, f'{label}-{number}.txt', settings=settings)
        self.assert_ok(completed)
        return path.read_text(encoding='utf-8')

    def supplier_lines(self, text: str) -> list[str]:
        return [line for line in text.splitlines() if line.startswith('Adjudicatári')]

    def assert_hidden(self, suppliers: dict[str, tuple[str, str]]) -> None:
        report = self.report()
        page = unescape(report.html_text)
        for number, (nif, name) in suppliers.items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(HIDDEN, report.row(number)['supplier'])
                self.assertIn(HIDDEN, report.html_row(number))
                completed, path = self.draft(number, f'draft-{number}.txt')
                self.assert_ok(completed)
                text = path.read_text(encoding='utf-8')
                for output in (report.csv_text, page, text):
                    self.assertNotIn(fold(name), fold(squeeze(output)))
                    self.assertNotIn(''.join(nif.split()), ''.join(output.split()))

    def test_framework_article_counts_without_the_words_acordo_quadro(self) -> None:
        report = self.report()
        for number, (procedure, expected) in PROCEDURES.items():
            with self.subTest(procedure=procedure):
                self.assertEqual(expected, report.row(number)['framework_agreement'])
                self.assertEqual(expected == 'yes', FRAMEWORK_NOTE in report.html_row(number))

    def test_supplier_with_a_nif_starting_with_45_is_hidden(self) -> None:
        self.assert_hidden(HIDDEN_BY_NIF_45)

    def test_supplier_with_another_nif_starting_with_4_is_hidden(self) -> None:
        self.assert_hidden(HIDDEN_BY_OTHER_NIF_4)

    def test_supplier_with_a_nif_series_7_8_or_9x_is_hidden(self) -> None:
        self.assert_hidden(HIDDEN_BY_NIF_SERIES)

    def test_supplier_with_the_placeholder_nif_is_hidden_person_or_company(self) -> None:
        self.assert_hidden(HIDDEN_BY_PLACEHOLDER_NIF)

    def test_valid_nif_starting_with_5_6_or_98_shows_the_supplier_whatever_the_name(self) -> None:
        report = self.report()
        for number, (nif, name) in SHOWN_BY_ORGANISATION_NIF.items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(name, report.row(number)['supplier'])
                self.assertIn(name, report.html_row(number))
                self.assertNotIn(HIDDEN, report.html_row(number))

    def test_draft_with_several_suppliers_leaves_out_only_the_hidden_ones(self) -> None:
        expected = {
            '900001451': 'Adjudicatários: Tipografia Fictícia Nascente e Serralharia Imaginária Poente',
            '900001452': 'Adjudicatário: Tipografia Fictícia Nascente',
        }
        for number, line in expected.items():
            with self.subTest(number=number):
                text = self.draft_of(number, 'masked')
                self.assertEqual([line], self.supplier_lines(text))
                self.assertNotIn(HIDDEN, text)
                for nif, name in SEVERAL_SUPPLIERS[number]:
                    if nif in ('-', '259990018'):
                        self.assertNotIn(fold(name), fold(squeeze(text)))

    def test_draft_with_masking_off_names_every_supplier(self) -> None:
        text = self.draft_of('900001451', 'unmasked', UNMASKED)
        self.assertEqual(
            [
                'Adjudicatários: Orlando Inventado Peixoto, Tipografia Fictícia Nascente, '
                'Madalena Suposta Arruda e Serralharia Imaginária Poente'
            ],
            self.supplier_lines(text),
        )

    def test_disguised_formulas_get_an_apostrophe_in_the_csv(self) -> None:
        report = self.report()
        for number, (source, expected) in OBJECTS.items():
            with self.subTest(source=ascii(source)):
                self.assertEqual(expected, report.row(number)['object'])

    def assert_object(self, number: str, report: str, draft: str, settings: str = SENDER) -> None:
        listed = self.report(settings=settings)
        self.assertEqual(report, listed.row(number)['object'])
        self.assertIn(squeeze(report), listed.html_row(number))
        text = self.draft_of(number, f'object-{abs(hash(settings))}', settings)
        self.assertIn(f'Objeto: {squeeze(draft)}', text.splitlines())

    def test_hidden_identifier_and_name_are_removed_from_the_object(self) -> None:
        for number, (_, _, source, expected) in MASKED_OBJECTS.items():
            with self.subTest(source=source):
                self.assert_object(
                    number, expected.replace('{}', '[hidden]'), expected.replace('{}', '[nome ocultado]')
                )

    def test_longer_words_placeholders_and_shown_nifs_stay_in_the_object(self) -> None:
        for number, (nif, name, source) in KEPT_OBJECTS.items():
            with self.subTest(nif=nif, name=name, source=source):
                self.assert_object(number, source, source)

    def test_nothing_is_removed_from_the_object_with_masking_off(self) -> None:
        for number, (_, _, source, _) in MASKED_OBJECTS.items():
            with self.subTest(source=source):
                self.assert_object(number, source, source, UNMASKED)

    def test_report_page_says_to_confirm_the_contracting_entity(self) -> None:
        page = unescape(self.report().html_text)
        notes = page[page.index('<body>') : page.index('<table>')]
        self.assertIn('confirm the contracting entity', notes)
        self.assertNotIn('confirm the contracting entity', self.report().csv_text)

    def test_draft_reminds_about_the_entity_and_warns_about_works_and_contracts_being_cancelled(self) -> None:
        plain = self.draft_of('900001606', 'plain')
        for number, (_, expected) in WARNED_CONTRACTS.items():
            with self.subTest(number=number):
                completed, path = self.draft(number, f'warned-{number}.txt')
                self.assert_ok(completed)
                *warnings, reminder = completed.stderr.splitlines() or ['']
                self.assertIn('confirm the contracting entity', reminder)
                self.assertTrue(reminder.endswith(base_link(number)), reminder)
                self.assertEqual(len(expected), len(warnings), warnings)
                for part, warning in zip(expected, warnings):
                    self.assertTrue(warning.startswith(f'warning: contract {number} '), warning)
                    self.assertIn(part, warning)
                self.assertEqual(plain.replace('900001606', number), path.read_text(encoding='utf-8'))
