from __future__ import annotations

import ast
import json
import sys
import tempfile
import threading
import unittest
from collections import Counter
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.support import (
    ROOT, Completed, change, contract, contract_ids, contracts_zip, json_bytes, row_counts, run_tool, write_year,
)

PACKAGE = ROOT / 'renewal_radar'
MAIL_MODULES = {'smtplib', 'imaplib', 'poplib', 'telnetlib'}
NETWORK_MODULES = MAIL_MODULES | {
    'urllib.request', 'http.client', 'http.server', 'socket', '_socket', 'socketserver', 'ssl', '_ssl', 'ftplib',
    'nntplib', 'asyncio', 'webbrowser', 'xmlrpc',
}
DYNAMIC_NAMES = {'__import__', 'importlib', 'runpy', 'pkgutil', 'exec', 'eval', '__builtins__', 'builtins'}


def imported_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
            names.update(f'{node.module}.{alias.name}' for alias in node.names)
    return names


def reachable_names(tree: ast.AST) -> set[str]:
    names = imported_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(ast.unparse(node))
    return names


def matching(names: set[str], modules: set[str]) -> set[str]:
    return {name for name in names if any(name == module or name.startswith(module + '.') for module in modules)}


def dynamic_imports(tree: ast.AST) -> set[str]:
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    return (used & DYNAMIC_NAMES) | matching(imported_names(tree), DYNAMIC_NAMES)


class ImportTests(unittest.TestCase):
    def modules(self) -> dict[str, ast.AST]:
        paths = sorted(PACKAGE.rglob('*.py'))
        self.assertTrue(paths, 'the package renewal_radar has no modules')
        return {
            path.relative_to(PACKAGE).as_posix(): ast.parse(path.read_text(encoding='utf-8'), str(path))
            for path in paths
        }

    def test_t13_no_module_imports_a_mail_or_telnet_client(self) -> None:
        for name, tree in self.modules().items():
            with self.subTest(module=name):
                self.assertEqual(set(), matching(reachable_names(tree), MAIL_MODULES))

    def test_t13_only_fetch_imports_network_modules(self) -> None:
        modules = self.modules()
        self.assertIn('fetch.py', modules)
        for name, tree in modules.items():
            if name != 'fetch.py':
                with self.subTest(module=name):
                    self.assertEqual(set(), matching(reachable_names(tree), NETWORK_MODULES))

    def test_t13_no_module_hides_an_import(self) -> None:
        for name, tree in self.modules().items():
            with self.subTest(module=name):
                self.assertEqual(set(), dynamic_imports(tree))

    def test_t13_only_the_standard_library_is_imported(self) -> None:
        allowed = set(sys.stdlib_module_names) | {'renewal_radar'}
        for name, tree in self.modules().items():
            with self.subTest(module=name):
                self.assertEqual(set(), {item.split('.')[0] for item in imported_names(tree)} - allowed)


API = '/api/1/datasets'
CONTRACTS_SLUG = 'contratos-publicos-portal-base-impic-contratos-de-2012-a-2026'
CHANGES_SLUG = 'contratos-publicos-portal-base-impic-modificacoes-contratuais-de-2012-a-2026'


class Portal(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(('127.0.0.1', 0), PortalHandler)
        self.lock = threading.Lock()
        self.requests: Counter[str] = Counter()
        self.pages: dict[str, bytes] = {}
        self.addresses: dict[str, str] = {}
        self.resources: dict[str, list[dict[str, str]]] = {CONTRACTS_SLUG: [], CHANGES_SLUG: []}

    @property
    def address(self) -> str:
        return f'http://127.0.0.1:{self.server_address[1]}'

    def publish(self, slug: str, title: str, kind: str, body: bytes) -> None:
        path = f'/r/{len(self.pages) + 1:04d}'
        self.pages[path] = body
        self.addresses[title] = path
        self.resources[slug].append({'title': title, 'format': kind, 'latest': self.address + path})

    def publish_year(self, year: int) -> None:
        number = f'90000{year}'
        contracts = [contract(number + '1'), contract(number + '2')]
        self.publish(CONTRACTS_SLUG, f'contratos{year}.zip', 'zip', contracts_zip(year, contracts))
        self.publish_changes(year)

    def publish_changes(self, year: int) -> None:
        changes = [change(f'90000{year}1', '01/06/2026', '400')]
        self.publish(CHANGES_SLUG, f'modcontrats{year}.json', 'json', json_bytes(changes, bom=False))

    def body_for(self, path: str) -> bytes | None:
        for slug, resources in self.resources.items():
            if path == f'{API}/{slug}/':
                return json.dumps({'slug': slug, 'resources': resources}).encode('utf-8')
        return self.pages.get(path)


class PortalHandler(BaseHTTPRequestHandler):
    server: Portal

    def do_GET(self) -> None:
        path = self.path.split('?')[0]
        with self.server.lock:
            self.server.requests[path] += 1
            first = self.server.requests[path] == 1
        body = self.server.body_for(path)
        status = 503 if first else 200 if body is not None else 404
        content = body if status == 200 and body is not None else b''
        self.send_response(status)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args: object) -> None:
        return


class DownloadTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix='renewal-radar-')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.database = self.folder / 'radar.db'
        self.settings = self.folder / 'settings.toml'
        self.settings.write_text('', encoding='utf-8')
        self.portal = Portal()
        self.addCleanup(self.portal.server_close)
        thread = threading.Thread(target=self.portal.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.portal.shutdown)

    def fetch(self, *options: str) -> Completed:
        return run_tool(
            'fetch', '--api-url', self.portal.address + API, '--timeout', '10', '--retries', '3', '--retry-wait', '0',
            '--db', self.database, '--config', self.settings, *options,
        )

    def requests_for(self, title: str) -> int:
        return self.portal.requests[self.portal.addresses[title]]

    def assert_missing(self, completed: Completed, name: str) -> None:
        self.assertNotIn('No module named', completed.stderr)
        self.assertNotIn('Traceback', completed.stderr)
        self.assertNotEqual(0, completed.returncode)
        self.assertIn(name, completed.stderr)
        self.assertEqual((0, 0), row_counts(self.database))

    def test_t14_retries_then_loads_the_right_files(self) -> None:
        self.portal.publish(CONTRACTS_SLUG, 'leia-me.pdf', 'pdf', b'unrelated')
        self.portal.publish(CONTRACTS_SLUG, 'contratos2025.xlsx', 'xlsx', b'unrelated')
        for year in (2023, 2025, 2024, 2026):
            self.portal.publish_year(year)
        self.portal.publish(CHANGES_SLUG, 'dicionario.json', 'json', b'unrelated')
        completed = self.fetch('--years', '2025', '2026')
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertEqual({'9000020251', '9000020252', '9000020261', '9000020262'}, contract_ids(self.database))
        self.assertEqual((4, 2), row_counts(self.database))
        self.assertIn('Total: 4 contracts, 2 modifications', completed.stdout)
        for slug in (CONTRACTS_SLUG, CHANGES_SLUG):
            self.assertGreaterEqual(self.portal.requests[f'{API}/{slug}/'], 2)
        for title in ('contratos2025.zip', 'contratos2026.zip', 'modcontrats2025.json', 'modcontrats2026.json'):
            with self.subTest(title=title):
                self.assertGreaterEqual(self.requests_for(title), 2)
        unwanted = (
            'leia-me.pdf', 'contratos2025.xlsx', 'dicionario.json', 'contratos2023.zip', 'modcontrats2023.json',
            'contratos2024.zip', 'modcontrats2024.json',
        )
        for title in unwanted:
            with self.subTest(title=title):
                self.assertEqual(0, self.requests_for(title))

    def test_t14_missing_year_names_the_contracts_file(self) -> None:
        self.portal.publish_year(2026)
        self.assert_missing(self.fetch('--years', '2021', '2026'), 'contratos2021.zip')

    def test_t14_missing_modifications_file_is_named(self) -> None:
        self.portal.publish_year(2026)
        contracts = contracts_zip(2025, [contract('9000020251')])
        self.portal.publish(CONTRACTS_SLUG, 'contratos2025.zip', 'zip', contracts)
        self.assert_missing(self.fetch('--years', '2025', '2026'), 'modcontrats2025.json')

    def test_t14_missing_year_in_a_folder_names_the_contracts_file(self) -> None:
        source = self.folder / 'source'
        write_year(source, 2026, [contract('9000020261')], [])
        completed = run_tool(
            'fetch', '--from-dir', source, '--years', '2021', '2026', '--db', self.database, '--config', self.settings
        )
        self.assert_missing(completed, 'contratos2021.zip')

    def test_t14_default_years_go_on_without_the_unpublished_current_year(self) -> None:
        current = date.today().year
        for year in range(current - 5, current):
            self.portal.publish_year(year)
        completed = self.fetch()
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertEqual((8, 4), row_counts(self.database))
        self.assertEqual(0, self.requests_for(f'contratos{current - 5}.zip'))
