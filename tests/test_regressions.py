from __future__ import annotations

from html import unescape

from tests.support import FRAMEWORK_NOTE, HIDDEN, SENDER, RadarCase, Record, contract, entity, fold, squeeze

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
        text = self.draft_of('900001451', 'unmasked', SENDER + '[privacy]\nhide_natural_persons = false\n')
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
