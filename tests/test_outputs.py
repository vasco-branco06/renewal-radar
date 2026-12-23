from __future__ import annotations

import re

from tests.support import (
    AS_OF, SENDER, SENDER_EMAIL, RadarCase, Record, base_link, change, contract, entity, run_tool, squeeze,
)

HEADER = [
    'contract_id', 'contracting_entity', 'entity_nif', 'object', 'supplier', 'price_eur', 'signing_date',
    'deadline_days', 'estimated_end', 'window_opens', 'window_closes', 'reasons', 'date_confidence',
    'framework_agreement', 'link',
]
SCRIPT = '<script>alert("x")</script> & <img src=x onerror=alert(1)>'
FORMULAS = {
    '900001121': '=HYPERLINK("http://exemplo.invalid","abrir")',
    '900001122': '+351 linha de apoio',
    '900001123': '-1+2 serviço',
    '900001124': '@SUM(A1:A9)',
}


class ReportValueTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        buyers = [
            entity('509990010', 'Câmara Municipal de Vila Exemplo'),
            entity('509990029', 'Município da Ficção'),
        ]
        suppliers = [entity('509990037', 'Oficina Alfa, Lda'), entity('509990045', 'Oficina Beta, S.A.')]
        records = [
            contract(
                '900001101',
                objectoContrato='Limpeza de edifícios; lote "A"',
                adjudicante=buyers[:1],
                adjudicatarios=suppliers[:1],
                precoContratual=50000.5,
                prazoExecucao=300,
            ),
            contract('900001102', adjudicante=buyers, adjudicatarios=suppliers),
            contract(
                '900001111',
                objectoContrato=SCRIPT,
                adjudicante=[entity('509990053', '<b>Entidade</b> & Filhos')],
                adjudicatarios=[entity('509990061', '"><i>Fornecedor</i>, Lda')],
            ),
            contract('900001125', objectoContrato='  =1+1'),
            contract(
                '900001126',
                adjudicante=[entity('509990053', '=Entidade')],
                adjudicatarios=[entity('509990061', '@Fornecedor, Lda')],
            ),
        ]
        records += [contract(number, objectoContrato=text) for number, text in FORMULAS.items()]
        return {2026: (records, [change('900001101', '01/06/2026', '365')])}

    def test_t11_csv_columns_and_values(self) -> None:
        report = self.report()
        self.assertEqual(HEADER, report.header)
        row = dict(report.row('900001101'))
        reasons = row.pop('reasons')
        self.assertEqual(
            {
                'contract_id': '900001101',
                'contracting_entity': 'Câmara Municipal de Vila Exemplo',
                'entity_nif': '509990010',
                'object': 'Limpeza de edifícios; lote "A"',
                'supplier': 'Oficina Alfa, Lda',
                'price_eur': '50000.50',
                'signing_date': '2026-04-22',
                'deadline_days': '365',
                'estimated_end': '2027-04-22',
                'window_opens': '2026-12-23',
                'window_closes': '2027-02-21',
                'date_confidence': 'normal',
                'framework_agreement': 'no',
                'link': 'https://www.base.gov.pt/Base4/pt/detalhe/?type=contratos&id=900001101',
            },
            row,
        )
        for text in ('2026-12-23', '120', '75'):
            self.assertIn(text, reasons)

    def test_t11_csv_format(self) -> None:
        report = self.report()
        self.assertTrue(report.csv_bytes.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(';'.join(f'"{name}"' for name in HEADER), report.csv_text.splitlines()[0])

    def test_t11_several_entities_and_suppliers_are_joined(self) -> None:
        row = self.report().row('900001102')
        self.assertEqual('Câmara Municipal de Vila Exemplo | Município da Ficção', row['contracting_entity'])
        self.assertEqual('509990010 | 509990029', row['entity_nif'])
        self.assertEqual('Oficina Alfa, Lda | Oficina Beta, S.A.', row['supplier'])

    def test_t11_html_row_has_the_same_information(self) -> None:
        shown = self.report().html_row('900001101')
        for text in ('Câmara Municipal de Vila Exemplo', 'Limpeza de edifícios; lote "A"', 'Oficina Alfa, Lda', '365'):
            self.assertIn(text, shown)
        self.assertIn('50000', re.sub(r'[\s.,]', '', self.report().html_row('900001102')))
        self.assertIn('2027', shown)
        self.assertRegex(self.report().html_text, re.compile('estimate', re.IGNORECASE))

    def test_t11_html_escapes_text_from_the_data(self) -> None:
        report = self.report()
        shown = report.html_row('900001111')
        for text in (SCRIPT, '<b>Entidade</b> & Filhos', '"><i>Fornecedor</i>, Lda'):
            self.assertIn(text, shown)
        self.assertNotIn('<script', report.html_text.lower())
        self.assertNotIn('script', report.page.tags)
        self.assertEqual(set(), {name for name in report.page.attributes if name.startswith('on')})

    def test_t11_csv_formula_cells_are_defused(self) -> None:
        report = self.report()
        for number, text in FORMULAS.items():
            with self.subTest(text=text):
                self.assertEqual("'" + text, report.row(number)['object'])
        self.assertTrue(report.row('900001125')['object'].startswith("'"))
        self.assertEqual("'=Entidade", report.row('900001126')['contracting_entity'])
        self.assertEqual("'@Fornecedor, Lda", report.row('900001126')['supplier'])

    def test_t11_no_csv_cell_can_run_as_a_formula(self) -> None:
        for row in self.report().rows:
            for column, value in row.items():
                with self.subTest(number=row['contract_id'], column=column):
                    self.assertNotRegex(value, r'^\s*[=+\-@]')


class DraftTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        first = entity('509990010', 'Câmara Municipal de Vila Exemplo')
        second = entity('509990029', 'Município da Ficção')
        records = [
            contract('900001201', objectoContrato='Manutenção de elevadores municipais', adjudicante=[first]),
            contract('900001202', adjudicante=[second]),
            contract('900001203', adjudicante=[second, first]),
        ]
        return {2026: (records, [])}

    def blocked_settings(self, content: str) -> str:
        (self.folder / 'blocked.txt').write_text(content, encoding='utf-8')
        return SENDER + '\n[draft]\ndo_not_contact = "blocked.txt"\n'

    def test_t12_draft_content(self) -> None:
        completed, path = self.draft('900001201', 'content.txt')
        self.assert_ok(completed)
        text = squeeze(path.read_text(encoding='utf-8'))
        expected = (
            'Assunto:', 'Câmara Municipal de Vila Exemplo', 'Manutenção de elevadores municipais',
            'Ana Remetente', 'Fornecedor Fictício, Lda', SENDER_EMAIL, '210000000',
            'não voltar a ser contactad', base_link('900001201'),
        )
        for wanted in expected:
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, text)
        self.assertRegex(text, re.compile('estimad|estimativa', re.IGNORECASE))
        self.assertRegex(text, re.compile(r'\bcontrato\b', re.IGNORECASE))
        self.assertNotRegex(text, re.compile(r'\b(dear|você|contato)\b', re.IGNORECASE))

    def test_t12_no_recipient_unless_supplied(self) -> None:
        completed, path = self.draft('900001201', 'no-recipient.txt')
        self.assert_ok(completed)
        text = path.read_text(encoding='utf-8')
        self.assertIn('Para: [por preencher]', text)
        addresses = re.findall(r'''[^\s<>()\[\],;:"'|]*@[^\s<>()\[\],;:"'|]*''', text)
        self.assertEqual({SENDER_EMAIL}, {address.rstrip('.') for address in addresses})

    def test_t12_supplied_recipient_is_used(self) -> None:
        completed, path = self.draft('900001201', 'recipient.txt', '--to', 'compras@entidade.example')
        self.assert_ok(completed)
        text = path.read_text(encoding='utf-8')
        self.assertIn('Para: compras@entidade.example', text)
        self.assertNotIn('Para: [por preencher]', text)

    def test_t12_missing_sender_is_an_error_without_a_file(self) -> None:
        completed, path = self.draft('900001201', 'no-sender.txt', settings='')
        self.assert_clean_error(completed)
        self.assertFalse(path.exists())

    def test_t12_do_not_contact_entity_is_an_error_without_a_file(self) -> None:
        for content in ('509990010\n', '# pedido por carta\n\nPT 509 990 010\n'):
            settings = self.blocked_settings(content)
            for number in ('900001201', '900001203'):
                for options in ((), ('--force', '--to', 'compras@entidade.example')):
                    with self.subTest(content=content, number=number, options=options):
                        completed, path = self.draft(number, 'blocked-draft.txt', *options, settings=settings)
                        self.assert_clean_error(completed)
                        self.assertFalse(path.exists())

    def test_t12_other_entities_can_still_be_drafted(self) -> None:
        completed, path = self.draft('900001202', 'allowed.txt', settings=self.blocked_settings('509990010\n'))
        self.assert_ok(completed)
        self.assertTrue(path.exists())

    def test_t12_missing_do_not_contact_file_never_fails_open(self) -> None:
        settings = SENDER + '\n[draft]\ndo_not_contact = "absent.txt"\n'
        completed, path = self.draft('900001201', 'fail-open.txt', settings=settings)
        self.assert_clean_error(completed)
        self.assertFalse(path.exists())


SOURCE_FIELDS = (
    'idcontrato', 'tipoContrato', 'tipoprocedimento', 'objectoContrato', 'descContrato', 'adjudicante',
    'adjudicatarios', 'CPV', 'precoContratual', 'dataCelebracaoContrato', 'dataPublicacao', 'prazoExecucao',
    'dataFechoContrato', 'tipoFimContrato', 'estadoContrato', 'numAcordoQuadro',
)


class SampleTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        records = [
            contract(f'90000130{digit}', objectoContrato='Serviço de café', precoContratual=50000.5)
            for digit in range(1, 6)
        ]
        person = entity('299990010', 'Helena Fictícia Marques')
        records += [
            contract('900001311', adjudicatarios=[person]),
            contract('900001312', adjudicatarios=[entity('509990037', 'Oficina Alfa, Lda'), person]),
        ]
        return {2026: (records, [])}

    def sample(self, size: int, settings: str = '') -> str:
        out = self.folder / 'sample.md'
        completed = run_tool(
            'sample', '--size', str(size), '--as-of', AS_OF, '--out', out, '--db', self.database,
            '--config', self.settings(settings),
        )
        self.assert_ok(completed)
        return out.read_text(encoding='utf-8')

    def headings(self, text: str) -> list[str]:
        return re.findall(r'^## Contract (\S+)', text, re.MULTILINE)

    def test_sample_respects_the_size(self) -> None:
        numbers = self.headings(self.sample(3))
        self.assertEqual(3, len(numbers))
        self.assertEqual(3, len(set(numbers)))

    def test_sample_skips_masked_suppliers_even_with_masking_off(self) -> None:
        for settings in ('', '[privacy]\nhide_natural_persons = false\n'):
            with self.subTest(settings=settings):
                text = self.sample(20, settings)
                self.assertEqual([f'90000130{digit}' for digit in range(1, 6)], sorted(self.headings(text)))
                self.assertNotIn('Helena Fictícia Marques', text)

    def test_sample_lists_every_source_field(self) -> None:
        text = self.sample(1)
        number = self.headings(text)[0]
        for name in SOURCE_FIELDS:
            with self.subTest(name=name):
                self.assertRegex(text, rf'(?m)^\s*- \[ \] .*{name}')
        expected = (
            f'- [ ] idcontrato: "{number}"',
            '- [ ] objectoContrato: "Serviço de café"',
            '- [ ] precoContratual: 50000.5',
            '- [ ] prazoExecucao: 365',
            '- [ ] dataCelebracaoContrato: "2026-04-22"',
            base_link(number),
        )
        for line in expected:
            with self.subTest(line=line):
                self.assertIn(line, text)
