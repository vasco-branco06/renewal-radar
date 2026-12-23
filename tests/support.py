from __future__ import annotations

import csv
import html
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import zipfile
from contextlib import closing
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
AS_OF = '2026-12-23'
GOODS = 'Aquisição de bens móveis'
SERVICES = 'Aquisição de serviços'
LEASING = 'Locação de bens móveis'
WORKS = 'Empreitadas de obras públicas'
HIDDEN = 'supplier hidden (no organisation NIF)'
FRAMEWORK_NOTE = 'Framework agreement: only framework suppliers can compete'
SENDER_EMAIL = 'ana.remetente@fornecedor.example'
SENDER = f'''
[sender]
name = "Ana Remetente"
company = "Fornecedor Fictício, Lda"
email = "{SENDER_EMAIL}"
phone = "210000000"
'''

Record = dict[str, Any]
Completed = subprocess.CompletedProcess[str]


def entity(nif: str | None, name: str, nuts: str = 'PT11A', region: str = 'Área Metropolitana do Porto') -> Record:
    return {
        'nifEntContrato': nif,
        'descEntContrato': name,
        'codPaisEntContrato': 'PT',
        'NUTsCod': nuts,
        'NUTsDesc': region,
    }


def cpv(code: str, kind: str = 'Principal') -> Record:
    return {'cpvID': code, 'CPVObjeto': kind}


def contract(number: str, **changes: Any) -> Record:
    record: Record = {
        'idcontrato': number,
        'tipoContrato': [SERVICES],
        'tipoprocedimento': 'Consulta Prévia',
        'objectoContrato': f'Serviço de manutenção {number}',
        'descContrato': 'Manutenção anual de equipamentos',
        'adjudicante': [entity('509990010', 'Câmara Municipal de Vila Exemplo')],
        'adjudicatarios': [entity('509990070', 'Oficina Modelo, Lda')],
        'CPV': [cpv('50000000-5')],
        'precoContratual': 50000.0,
        'dataCelebracaoContrato': '2026-04-22',
        'dataPublicacao': '2026-04-24',
        'prazoExecucao': 365,
        'dataFechoContrato': '',
        'tipoFimContrato': '',
        'estadoContrato': 'Celebrado',
        'numAcordoQuadro': '',
    }
    unknown = set(changes) - set(record)
    if unknown:
        raise ValueError(f'unknown contract fields {unknown}')
    return record | changes


def change(number: str, day: str, deadline: str) -> Record:
    return {
        'idcontrato': number,
        'modifContratoData': f'{day} 00:00:00',
        'modifPrazoExecucao': deadline,
        'modifContratoPrecoAlterado': 50000.0,
    }


def json_bytes(records: list[Record], bom: bool) -> bytes:
    text = json.dumps(records, ensure_ascii=False, separators=(',', ':'))
    return text.encode('utf-8-sig' if bom else 'utf-8')


def contracts_zip(year: int, contracts: list[Record], bom: bool = True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f'Contratos{year}.json', json_bytes(contracts, bom))
    return buffer.getvalue()


def write_year(folder: Path, year: int, contracts: list[Record], changes: list[Record], bom: bool = True) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'contratos{year}.zip').write_bytes(contracts_zip(year, contracts, bom))
    (folder / f'modcontrats{year}.json').write_bytes(json_bytes(changes, bom))


def child_environment() -> dict[str, str]:
    proxies = {'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}
    environment = {key: value for key, value in os.environ.items() if key.lower() not in proxies}
    environment['NO_PROXY'] = '127.0.0.1,localhost'
    environment['no_proxy'] = '127.0.0.1,localhost'
    return environment


def run_tool(*arguments: str | Path) -> Completed:
    return subprocess.run(
        [sys.executable, '-m', 'renewal_radar', *map(str, arguments)],
        cwd=ROOT,
        env=child_environment(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding='utf-8',
        errors='replace',
        timeout=60,
    )


def row_counts(database: Path) -> tuple[int, int]:
    if not database.exists():
        return 0, 0
    with closing(sqlite3.connect(database)) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        counts = [
            connection.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0] if name in tables else 0
            for name in ('contracts', 'modifications')
        ]
    return counts[0], counts[1]


def contract_ids(database: Path) -> set[str]:
    with closing(sqlite3.connect(database)) as connection:
        return {row[0] for row in connection.execute('SELECT id FROM contracts')}


def fold(text: str) -> str:
    decomposed = unicodedata.normalize('NFKD', text)
    return ''.join(letter for letter in decomposed if not unicodedata.combining(letter)).casefold()


def squeeze(text: str) -> str:
    return ' '.join(text.split())


def base_link(number: str) -> str:
    return f'https://www.base.gov.pt/Base4/pt/detalhe/?type=contratos&id={number}'


@dataclass
class HtmlRow:
    text: str = ''
    links: list[str] = field(default_factory=list)


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[HtmlRow] = []
        self.tags: set[str] = set()
        self.attributes: set[str] = set()
        self.inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        self.attributes.update(name for name, _ in attrs)
        if tag == 'tr':
            self.rows.append(HtmlRow())
            self.inside = True
        if tag == 'a' and self.inside:
            self.rows[-1].links.extend(value for name, value in attrs if name == 'href' and value)

    def handle_endtag(self, tag: str) -> None:
        if tag == 'tr':
            self.inside = False
        if tag in ('td', 'th') and self.inside:
            self.rows[-1].text += ' '

    def handle_data(self, data: str) -> None:
        if self.inside:
            self.rows[-1].text += data


@dataclass
class Report:
    stdout: str
    csv_path: Path
    html_path: Path

    def __post_init__(self) -> None:
        self.csv_bytes = self.csv_path.read_bytes()
        self.csv_text = self.csv_bytes.decode('utf-8-sig')
        self.html_text = self.html_path.read_text(encoding='utf-8')
        reader = csv.DictReader(io.StringIO(self.csv_text, newline=''), delimiter=';')
        self.rows = list(reader)
        self.header = list(reader.fieldnames or [])
        self.page = PageParser()
        self.page.feed(self.html_text)
        self.page.close()

    @property
    def ids(self) -> list[str]:
        return [row['contract_id'] for row in self.rows]

    def row(self, number: str) -> dict[str, str]:
        found = [row for row in self.rows if row['contract_id'] == number]
        if len(found) != 1:
            raise AssertionError(f'{number} appears {len(found)} times in the CSV, which lists {self.ids}')
        return found[0]

    def html_row(self, number: str) -> str:
        found = [row for row in self.page.rows if base_link(number) in row.links]
        if len(found) != 1:
            raise AssertionError(f'{number} is linked from {len(found)} table rows in the HTML')
        return squeeze(found[0].text)

    def html_ids(self) -> set[str]:
        prefix = base_link('')
        return {link.removeprefix(prefix) for row in self.page.rows for link in row.links if link.startswith(prefix)}

    @property
    def visible(self) -> str:
        return self.csv_text + '\n' + html.unescape(self.html_text)


class RadarCase(unittest.TestCase):
    folder: Path
    database: Path
    loaded: Completed
    reports: dict[tuple[str, bool, str], Report]

    @classmethod
    def years(cls) -> dict[int, tuple[list[Record], list[Record]]]:
        raise NotImplementedError

    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory(prefix='renewal-radar-')
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name)
        cls.database = cls.folder / 'radar.db'
        cls.reports = {}
        for year, (contracts, changes) in cls.years().items():
            write_year(cls.folder / 'source', year, contracts, changes, bom=year % 2 == 0)
        cls.loaded = cls.fetch()

    @classmethod
    def fetch(cls) -> Completed:
        return run_tool(
            'fetch', '--from-dir', cls.folder / 'source', '--db', cls.database, '--config', cls.settings('')
        )

    @classmethod
    def settings(cls, text: str) -> Path:
        path = cls.folder / f'settings-{abs(hash(text))}.toml'
        path.write_text(text, encoding='utf-8')
        return path

    def setUp(self) -> None:
        self.assert_ok(self.loaded)

    def assert_ok(self, completed: Completed) -> None:
        self.assertEqual(0, completed.returncode, completed.stderr)

    def assert_clean_error(self, completed: Completed) -> None:
        self.assertNotIn('No module named', completed.stderr)
        self.assertNotIn('Traceback', completed.stderr)
        self.assertEqual(1, completed.returncode, completed.stderr)
        self.assertTrue(completed.stderr.strip())

    def report(self, as_of: str = AS_OF, all_open: bool = False, settings: str = '') -> Report:
        key = (as_of, all_open, settings)
        if key not in self.reports:
            out = self.folder / f'reports-{len(self.reports)}'
            options = ['--all-open'] if all_open else []
            completed = run_tool(
                'report', '--as-of', as_of, '--out', out, '--db', self.database,
                '--config', self.settings(settings), *options,
            )
            self.assert_ok(completed)
            name = f'report-{as_of}-all-open' if all_open else f'report-{as_of}'
            self.reports[key] = Report(completed.stdout, out / f'{name}.csv', out / f'{name}.html')
        return self.reports[key]

    def assert_listed(self, expected: set[str], report: Report) -> None:
        self.assertEqual(sorted(expected), sorted(report.ids))
        self.assertEqual(expected, report.html_ids())

    def draft(self, number: str, name: str, *options: str, settings: str = SENDER) -> tuple[Completed, Path]:
        out = self.folder / name
        completed = run_tool(
            'draft', number, '--as-of', AS_OF, '--out', out, '--db', self.database,
            '--config', self.settings(settings), *options,
        )
        return completed, out
