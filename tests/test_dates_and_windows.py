from __future__ import annotations

import re
import sqlite3
from contextlib import closing

from tests.support import AS_OF, RadarCase, Record, change, contract, entity, row_counts


class LoadingTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        accented = contract(
            '900000101',
            objectoContrato='Aquisição de pão, maçãs e açúcar à Região Autónoma',
            adjudicante=[entity('509990029', 'Município de São João da Ficção')],
            adjudicatarios=[entity('509990037', 'Padaria Avó Conceição, Lda')],
        )
        empty_lists = contract('900000102', adjudicante=None, adjudicatarios=None, CPV=None)
        older = contract('900000103', dataCelebracaoContrato='2025-04-22', prazoExecucao=730)
        changes = [change('900000101', '01/06/2026', '365'), change('900000102', '01/07/2026', '365')]
        return {
            2025: ([older], [change('900000103', '01/08/2025', '730')]),
            2026: ([accented, empty_lists], changes),
        }

    def test_t01_loading_twice_keeps_the_same_row_counts(self) -> None:
        self.assertEqual((3, 3), row_counts(self.database))
        again = self.fetch()
        self.assert_ok(again)
        self.assertEqual((3, 3), row_counts(self.database))
        for completed in (self.loaded, again):
            self.assertIn('Total: 3 contracts, 3 modifications', completed.stdout)

    def test_t01_accents_are_intact_in_the_database(self) -> None:
        with closing(sqlite3.connect(self.database)) as connection:
            stored = connection.execute("SELECT object FROM contracts WHERE id = '900000101'").fetchone()
        self.assertEqual(('Aquisição de pão, maçãs e açúcar à Região Autónoma',), stored)

    def test_t01_accents_are_intact_in_the_reports(self) -> None:
        report = self.report()
        row = report.row('900000101')
        self.assertEqual('Aquisição de pão, maçãs e açúcar à Região Autónoma', row['object'])
        self.assertEqual('Município de São João da Ficção', row['contracting_entity'])
        self.assertEqual('Padaria Avó Conceição, Lda', row['supplier'])
        shown = report.html_row('900000101')
        for text in (row['object'], row['contracting_entity'], row['supplier']):
            self.assertIn(text, shown)

    def test_t01_null_lists_do_not_break_the_report(self) -> None:
        self.assertEqual('not stated', self.report().row('900000102')['supplier'])


class EstimateTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        numbers = [f'90000020{digit}' for digit in range(1, 7)]
        contracts = [
            contract(number, dataCelebracaoContrato='2026-01-10', precoContratual=200000.0) for number in numbers
        ]
        contracts += [
            contract('900000211', prazoExecucao=730),
            contract('900000212', prazoExecucao=200),
            contract('900000213'),
        ]
        changes = [
            change('900000202', '01/03/2026', '455'),
            change('900000202', '01/06/2026', '545'),
            change('900000203', '01/06/2026', '545'),
            change('900000203', '01/03/2026', '455'),
            change('900000204', '01/03/2026', '455'),
            change('900000204', '01/09/2026', '0'),
            change('900000204', '01/06/2026', '545'),
            change('900000205', '02/10/2026', '545'),
            change('900000205', '10/02/2026', '455'),
            change('900000206', '01/06/2026', '0'),
            change('900000211', '01/06/2026', '365'),
            change('900000212', '01/06/2026', '365'),
        ]
        return {2026: (contracts, changes)}

    def test_t02_estimated_end_is_signing_date_plus_deadline(self) -> None:
        row = self.report('2026-03-02', all_open=True).row('900000201')
        self.assertEqual('2026-01-10', row['signing_date'])
        self.assertEqual('365', row['deadline_days'])
        self.assertEqual('2027-01-10', row['estimated_end'])
        self.assertEqual('normal', row['date_confidence'])

    def test_t03_latest_modification_wins_in_any_file_order(self) -> None:
        report = self.report(all_open=True)
        for number in ('900000202', '900000203', '900000205'):
            with self.subTest(number=number):
                row = report.row(number)
                self.assertEqual('2027-07-09', row['estimated_end'])
                self.assertEqual('545', row['deadline_days'])
                self.assertEqual('normal', row['date_confidence'])

    def test_t03_modification_of_zero_changes_nothing(self) -> None:
        self.assertEqual('2027-07-09', self.report(all_open=True).row('900000204')['estimated_end'])
        row = self.report('2026-03-02', all_open=True).row('900000206')
        self.assertEqual('2027-01-10', row['estimated_end'])
        self.assertEqual('365', row['deadline_days'])
        self.assertEqual('normal', row['date_confidence'])

    def test_t04_smaller_deadline_is_used_with_low_confidence(self) -> None:
        report = self.report()
        row = report.row('900000211')
        self.assertEqual('365', row['deadline_days'])
        self.assertEqual('2027-04-22', row['estimated_end'])
        self.assertEqual('low', row['date_confidence'])
        self.assertRegex(report.html_row('900000211'), re.compile(r'\blow\b', re.IGNORECASE))

    def test_t04_larger_or_unchanged_deadline_keeps_normal_confidence(self) -> None:
        report = self.report()
        for number in ('900000212', '900000213'):
            with self.subTest(number=number):
                self.assertEqual('2027-04-22', report.row(number)['estimated_end'])
                self.assertEqual('normal', report.row(number)['date_confidence'])


class ThisWeekTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        signed = {
            '900000501': '2026-04-19',
            '900000502': '2026-04-20',
            '900000503': '2026-04-26',
            '900000504': '2026-04-27',
        }
        return {2026: ([contract(number, dataCelebracaoContrato=day) for number, day in signed.items()], [])}

    def test_t05_week_boundaries(self) -> None:
        report = self.report()
        self.assert_listed({'900000502', '900000503'}, report)
        first, last = report.row('900000502'), report.row('900000503')
        self.assertEqual(('2027-04-20', '2026-12-21'), (first['estimated_end'], first['window_opens']))
        self.assertEqual(('2027-04-26', '2026-12-27'), (last['estimated_end'], last['window_opens']))

    def test_t05_monday_and_sunday_belong_to_the_same_week(self) -> None:
        for day in ('2026-12-21', '2026-12-27'):
            with self.subTest(day=day):
                self.assert_listed({'900000502', '900000503'}, self.report(day))

    def test_t05_neighbour_weeks_hold_the_other_contracts(self) -> None:
        self.assert_listed({'900000501'}, self.report('2026-12-20'))
        self.assert_listed({'900000504'}, self.report('2026-12-28'))

    def test_t05_report_prints_the_written_files(self) -> None:
        report = self.report()
        self.assertIn('report-2026-12-23.csv', report.stdout)
        self.assertIn('report-2026-12-23.html', report.stdout)


class WindowTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        cases = [
            ('900000601', 74999.99, '2026-04-22', 365),
            ('900000602', 75000.0, '2026-06-21', 365),
            ('900000603', 129999.99, '2026-06-21', 365),
            ('900000604', 130000.0, '2025-12-23', 730),
            ('900000611', 74999.99, '2026-06-21', 365),
            ('900000612', 75000.0, '2026-04-22', 365),
            ('900000613', 129999.99, '2025-12-23', 730),
            ('900000614', 130000.0, '2026-06-21', 365),
            ('900000621', 75000.0, '2026-06-18', 365),
            ('900000622', 75000.0, '2026-06-19', 365),
            ('900000623', 75000.0, '2026-06-25', 365),
            ('900000624', 75000.0, '2026-06-26', 365),
            ('900000631', 130000.0, '2025-12-20', 730),
            ('900000632', 130000.0, '2025-12-21', 730),
            ('900000633', 130000.0, '2025-12-27', 730),
            ('900000634', 130000.0, '2025-12-28', 730),
        ]
        records = [
            contract(number, precoContratual=price, dataCelebracaoContrato=day, prazoExecucao=days)
            for number, price, day, days in cases
        ]
        return {
            2025: ([record for record in records if record['dataCelebracaoContrato'] < '2026'], []),
            2026: ([record for record in records if record['dataCelebracaoContrato'] >= '2026'], []),
        }

    def test_t06_price_decides_which_contracts_open_this_week(self) -> None:
        expected = {
            '900000601', '900000602', '900000603', '900000604',
            '900000622', '900000623', '900000632', '900000633',
        }
        self.assert_listed(expected, self.report())

    def test_t06_window_columns_at_the_price_limits(self) -> None:
        expected = {
            '900000601': ('74999.99', '2027-04-22', '2026-12-23', '2027-02-21'),
            '900000602': ('75000.00', '2027-06-21', '2026-12-23', '2027-02-21'),
            '900000603': ('129999.99', '2027-06-21', '2026-12-23', '2027-02-21'),
            '900000604': ('130000.00', '2027-12-23', '2026-12-23', '2027-06-26'),
        }
        for number, values in expected.items():
            with self.subTest(number=number):
                row = self.report().row(number)
                columns = ('price_eur', 'estimated_end', 'window_opens', 'window_closes')
                self.assertEqual(values, tuple(row[column] for column in columns))


class AllOpenTests(RadarCase):
    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        signed = {
            '900000701': '2026-02-20',
            '900000702': '2026-02-21',
            '900000703': '2026-04-22',
            '900000704': '2026-04-23',
        }
        records = [contract(number, dataCelebracaoContrato=day) for number, day in signed.items()]
        records.append(contract('900000705', dataCelebracaoContrato='2026-02-21', precoContratual=9999.99))
        return {2026: (records, [])}

    def test_all_open_lists_windows_open_on_the_date_with_both_ends_included(self) -> None:
        report = self.report(all_open=True)
        self.assert_listed({'900000702', '900000703'}, report)
        self.assertEqual('2026-12-23', report.row('900000702')['window_closes'])
        self.assertEqual('2026-12-23', report.row('900000703')['window_opens'])

    def test_all_open_differs_from_the_weekly_report(self) -> None:
        self.assert_listed({'900000703', '900000704'}, self.report(AS_OF))
