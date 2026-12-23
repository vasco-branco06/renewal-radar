from __future__ import annotations

from html import unescape

from tests.support import FRAMEWORK_NOTE, HIDDEN, RadarCase, Record, contract, entity, fold, squeeze

PROCEDURES = {
    '900001201': ('Ao abrigo do art.º 259.º', 'yes'),
    '900001202': ('Ao abrigo do artigo 258.º', 'yes'),
    '900001203': ('Ao abrigo da Lei n.º 258/2021', 'no'),
}
PERSON = 'Beatriz Imaginária Lopes'
COMPANY = 'Exemplo, Lda'
OBJECTS = {
    '900001221': ('\ufeff=1+1', "'\ufeff=1+1"),
    '900001222': ('\u200b=1+1', "'\u200b=1+1"),
    '900001223': ('\uff1d1+1', "'\uff1d1+1"),
    '900001224': ('Limpeza de edifícios', 'Limpeza de edifícios'),
}
ORGANISATIONS = {
    '900001301': 'Aurora Inventada Partners L.P.',
    '900001302': 'Bufete Imaginario SLP',
    '900001303': 'Rede Fictícia A.I.S.B.L.',
    '900001304': 'Officine Esempio Spa',
    '900001305': 'Servicios Imaginarios SL Zona Norte',
    '900001306': 'Musterwerk GbR',
    '900001307': 'Eksempel Data A/S',
    '900001308': 'Stichting Voorbeeld',
    '900001309': 'Fundación Ejemplo Inventado',
    '900001310': 'Associação Exemplo Fictício',
    '900001311': 'Cooperativa Exemplo do Vale',
    '900001312': 'Verein Beispiel Muster',
    '900001331': 'SA Zorba',
    '900001332': 'Zorba bv',
    '900001333': 'Zorba,sa',
    '900001334': 'Zorba S/A',
    '900001335': 'Zorba P.L.C.',
    '900001336': 'Zorba G.m.b.H.',
    '900001337': 'Zorba gGmbH',
    '900001338': 'Zorba, s. r. o.',
    '900001339': 'Zorba S.A. de C.V.',
    '900001340': 'Zorba NV Generaal Straat',
    '900001341': 'Agencia Zorba SAU SME',
    '900001342': 'Joaquim Exemplo, S.A.',
}
PEOPLE = {
    '900001321': 'Maria de Sá',
    '900001322': 'JOSÉ DE SA',
    '900001323': 'Pedro de Sa Pinto',
    '900001324': 'ANA LP',
    '900001325': 'Rui L. P. Costa',
    '900001326': 'Eva Maria Spa Lopes',
    '900001327': 'Helena Inventada Moura',
    '900001328': 'ZULMIRA INVENTADA A. B, PRATES',
    '900001329': 'Ana S. L. Prates',
    '900001330': 'Rui A. S., Prates',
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
SHOWN_BY_NIF = {
    '900001411': ('509990452', 'Atelier Imaginário Norte'),
    '900001412': ('545990017', 'Oficina Fictícia Poente'),
    '900001413': ('409990019', 'Estúdio Inventado Sul, Lda'),
    '900001414': ('449990010', 'Armazém Simulado Nascente, S.A.'),
    '900001415': ('469990015', 'Viveiro Suposto Central, Lda'),
}


class RegressionTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        records = [contract(number, tipoprocedimento=text) for number, (text, _) in PROCEDURES.items()]
        records += [
            contract('900001211', adjudicatarios=[entity('000000000', PERSON)]),
            contract('900001212', adjudicatarios=[entity('000000000', COMPANY)]),
        ]
        records += [contract(number, objectoContrato=source) for number, (source, _) in OBJECTS.items()]
        records += [
            contract(number, adjudicatarios=[entity('-', name)]) for number, name in (ORGANISATIONS | PEOPLE).items()
        ]
        records += [
            contract(number, adjudicatarios=[entity(nif, name)], objectoContrato=f'Serviços prestados por {name}')
            for number, (nif, name) in (HIDDEN_BY_NIF_45 | SHOWN_BY_NIF).items()
        ]
        return {2026: (records, [])}

    def test_framework_article_counts_without_the_words_acordo_quadro(self) -> None:
        report = self.report()
        for number, (procedure, expected) in PROCEDURES.items():
            with self.subTest(procedure=procedure):
                self.assertEqual(expected, report.row(number)['framework_agreement'])
                self.assertEqual(expected == 'yes', FRAMEWORK_NOTE in report.html_row(number))

    def test_placeholder_nif_hides_a_person_but_not_a_company(self) -> None:
        report = self.report()
        for number, expected in (('900001211', HIDDEN), ('900001212', COMPANY)):
            with self.subTest(expected=expected):
                self.assertEqual(expected, report.row(number)['supplier'])
                self.assertIn(expected, report.html_row(number))
        self.assertNotIn(fold(PERSON), fold(report.visible))

    def test_organisation_without_nif_is_shown_by_its_legal_form(self) -> None:
        report = self.report()
        for number, name in ORGANISATIONS.items():
            with self.subTest(name=name):
                self.assertEqual(name, report.row(number)['supplier'])
                self.assertIn(name, report.html_row(number))
                self.assertNotIn(HIDDEN, report.html_row(number))

    def test_person_without_nif_is_hidden_when_the_name_resembles_a_legal_form(self) -> None:
        report = self.report()
        for number, name in PEOPLE.items():
            with self.subTest(name=name):
                self.assertEqual(HIDDEN, report.row(number)['supplier'])
                self.assertIn(HIDDEN, report.html_row(number))
                self.assertNotIn(fold(name), fold(report.visible))

    def test_nif_starting_with_45_is_hidden_in_the_csv(self) -> None:
        report = self.report()
        for number, (nif, name) in HIDDEN_BY_NIF_45.items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(HIDDEN, report.row(number)['supplier'])
                self.assertNotIn(fold(name), fold(report.csv_text))
                self.assertNotIn(''.join(nif.split()), ''.join(report.csv_text.split()))

    def test_nif_starting_with_45_is_hidden_in_the_html(self) -> None:
        report = self.report()
        page = unescape(report.html_text)
        for number, (nif, name) in HIDDEN_BY_NIF_45.items():
            with self.subTest(nif=nif, name=name):
                self.assertIn(HIDDEN, report.html_row(number))
                self.assertNotIn(fold(name), fold(page))
                self.assertNotIn(''.join(nif.split()), ''.join(page.split()))

    def test_nif_starting_with_45_is_hidden_in_the_draft(self) -> None:
        for number, (nif, name) in HIDDEN_BY_NIF_45.items():
            with self.subTest(nif=nif, name=name):
                completed, path = self.draft(number, f'draft-{number}.txt')
                self.assert_ok(completed)
                text = path.read_text(encoding='utf-8')
                self.assertNotIn(fold(name), fold(squeeze(text)))
                self.assertNotIn(''.join(nif.split()), ''.join(text.split()))

    def test_valid_nif_starting_with_5_or_another_4_is_shown_by_name(self) -> None:
        report = self.report()
        for number, (nif, name) in SHOWN_BY_NIF.items():
            with self.subTest(nif=nif, name=name):
                self.assertEqual(name, report.row(number)['supplier'])
                self.assertIn(name, report.html_row(number))
                self.assertNotIn(HIDDEN, report.html_row(number))

    def test_disguised_formulas_get_an_apostrophe_in_the_csv(self) -> None:
        report = self.report()
        for number, (source, expected) in OBJECTS.items():
            with self.subTest(source=ascii(source)):
                self.assertEqual(expected, report.row(number)['object'])
