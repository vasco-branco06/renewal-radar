from __future__ import annotations

from tests.support import FRAMEWORK_NOTE, HIDDEN, RadarCase, Record, contract, entity, fold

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


class RegressionTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        records = [contract(number, tipoprocedimento=text) for number, (text, _) in PROCEDURES.items()]
        records += [
            contract('900001211', adjudicatarios=[entity('000000000', PERSON)]),
            contract('900001212', adjudicatarios=[entity('000000000', COMPANY)]),
        ]
        records += [contract(number, objectoContrato=source) for number, (source, _) in OBJECTS.items()]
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

    def test_disguised_formulas_get_an_apostrophe_in_the_csv(self) -> None:
        report = self.report()
        for number, (source, expected) in OBJECTS.items():
            with self.subTest(source=ascii(source)):
                self.assertEqual(expected, report.row(number)['object'])
