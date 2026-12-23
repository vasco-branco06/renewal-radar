from __future__ import annotations

import codecs
import json
import math
import os
import pickle
import re
import sqlite3
import tempfile
import zipfile
import zlib
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from typing import Any, BinaryIO

Record = dict[str, Any]
Row = tuple[Any, ...]
Batch = tuple[str, list[Row]]

CHUNK_SIZE = 1 << 20
MAX_RECORD_LENGTH = 16 << 20
BATCH_SIZE = 2000
MAX_WORKERS = 5
INTEGER_LIMIT = 2**63

_ENCODER = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'))

PARTY_FIELDS = ('nifEntContrato', 'descEntContrato', 'codPaisEntContrato', 'NUTsCod', 'NUTsDesc')
CPV_FIELDS = ('cpvID', 'CPVObjeto')
MODIFICATION_FIELDS = ('idcontrato', 'modifContratoData', 'modifPrazoExecucao', 'modifContratoPrecoAlterado')

TABLES = {
    'contracts': (
        ('id', 'TEXT PRIMARY KEY'),
        ('year', 'INTEGER NOT NULL'),
        ('types', 'TEXT'),
        ('procedure', 'TEXT'),
        ('object', 'TEXT'),
        ('description', 'TEXT'),
        ('price', 'REAL'),
        ('signed', 'TEXT'),
        ('published', 'TEXT'),
        ('deadline_days', 'INTEGER'),
        ('closed_on', 'TEXT'),
        ('end_type', 'TEXT'),
        ('status', 'TEXT'),
        ('framework_no', 'TEXT'),
        ('buyers', 'TEXT'),
        ('suppliers', 'TEXT'),
        ('cpvs', 'TEXT'),
    ),
    'modifications': (
        ('contract_id', 'TEXT NOT NULL'),
        ('year', 'INTEGER NOT NULL'),
        ('changed_on', 'TEXT'),
        ('published_on', 'TEXT'),
        ('deadline_days', 'INTEGER'),
        ('price', 'REAL'),
        ('source', 'TEXT'),
    ),
}

INDEXES = (
    'CREATE INDEX IF NOT EXISTS contracts_year ON contracts (year)',
    'CREATE INDEX IF NOT EXISTS modifications_year ON modifications (year)',
    'CREATE INDEX IF NOT EXISTS modifications_contract ON modifications (contract_id)',
)


class RadarError(Exception):
    pass


@dataclass(frozen=True)
class YearFiles:
    year: int
    contracts: Path
    modifications: Path


@dataclass(frozen=True)
class YearCount:
    year: int
    contracts: int
    modifications: int


@dataclass(frozen=True)
class Modification:
    changed_on: str | None
    published_on: str | None
    deadline_days: int | None
    price: float | None
    source: Record


@dataclass(frozen=True)
class Contract:
    id: str
    year: int
    types: list[str] | None
    procedure: str | None
    object: str | None
    description: str | None
    price: float | None
    signed: str | None
    published: str | None
    deadline_days: int | None
    closed_on: str | None
    end_type: str | None
    status: str | None
    framework_no: str | None
    buyers: list[Record] | None
    suppliers: list[Record] | None
    cpvs: list[Record] | None
    modifications: tuple[Modification, ...] = ()


def iter_json_array(stream: BinaryIO, chunk_size: int = CHUNK_SIZE) -> Iterator[Any]:
    reader = _ArrayReader(stream, chunk_size)
    reader.expect('[')
    if reader.peek() != ']':
        while True:
            yield reader.value()
            if reader.peek() != ',':
                break
            reader.position += 1
    reader.expect(']')
    if reader.peek():
        raise RadarError('unexpected data after the end of the JSON array')


class _ArrayReader:
    def __init__(self, stream: BinaryIO, chunk_size: int) -> None:
        self.stream = stream
        self.chunk_size = chunk_size
        self.decoder = codecs.getincrementaldecoder('utf-8-sig')()
        self.parser = json.JSONDecoder()
        self.buffer = ''
        self.position = 0
        self.ended = False

    def fill(self) -> None:
        chunk = self.stream.read(self.chunk_size)
        self.ended = not chunk
        try:
            text = self.decoder.decode(chunk, final=self.ended)
        except UnicodeDecodeError as error:
            raise RadarError('the JSON is not valid UTF-8') from error
        self.buffer = self.buffer[self.position:] + text
        self.position = 0

    def peek(self) -> str:
        while True:
            while self.position < len(self.buffer):
                if self.buffer[self.position] not in ' \t\r\n':
                    return self.buffer[self.position]
                self.position += 1
            if self.ended:
                return ''
            self.fill()

    def expect(self, mark: str) -> None:
        found = self.peek()
        if found != mark:
            seen = repr(found) if found else 'the end of the file'
            raise RadarError(f'truncated or malformed JSON: expected {mark!r}, found {seen}')
        self.position += 1

    def value(self) -> Any:
        self.peek()
        while True:
            try:
                value, end = self.parser.raw_decode(self.buffer, self.position)
            except json.JSONDecodeError as error:
                if self.ended or len(self.buffer) - self.position > MAX_RECORD_LENGTH:
                    raise RadarError(f'truncated or malformed JSON: {error.msg}') from error
            except (ValueError, RecursionError) as error:
                raise RadarError(f'malformed JSON: {error}') from error
            else:
                if self.ended or len(self.buffer) - end >= 3:
                    self.position = end
                    return value
            self.fill()


def _clean(value: str) -> str:
    if value.isascii():
        return value
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        return value.encode('utf-8', 'replace').decode('utf-8')
    return value


def _encoded(value: Any) -> str:
    return _clean(_ENCODER.encode(value))


def _text(value: Any) -> str | None:
    if type(value) is str:
        return value if value.isascii() else _clean(value)
    return None if value is None else _encoded(value)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _integer(value: Any) -> int | None:
    if type(value) is not int:
        number = _number(value)
        if number is None or not number.is_integer():
            return None
        value = int(number)
    return value if -INTEGER_LIMIT <= value < INTEGER_LIMIT else None


def _moment(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    for pattern in ('%d/%m/%Y %H:%M:%S', '%d/%m/%Y'):
        try:
            return datetime.strptime(value.strip(), pattern).isoformat(sep=' ')
        except ValueError:
            continue
    return None


def _objects(value: Any, fields: tuple[str, ...]) -> str:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return 'null'
    return _encoded([{key: item[key] for key in fields if key in item} for item in value if isinstance(item, dict)])


def _strings(value: Any) -> str:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return 'null'
    return _encoded([item for item in value if isinstance(item, str)])


def _identifier(record: Any) -> str | None:
    if not isinstance(record, dict):
        return None
    return _text(record.get('idcontrato')) or None


def _contract_row(record: Any, year: int) -> Row | None:
    identifier = _identifier(record)
    if identifier is None:
        return None
    get = record.get
    return (
        identifier,
        year,
        _strings(get('tipoContrato')),
        _text(get('tipoprocedimento')),
        _text(get('objectoContrato')),
        _text(get('descContrato')),
        _number(get('precoContratual')),
        _text(get('dataCelebracaoContrato')),
        _text(get('dataPublicacao')),
        _integer(get('prazoExecucao')),
        _text(get('dataFechoContrato')),
        _text(get('tipoFimContrato')),
        _text(get('estadoContrato')),
        _text(get('numAcordoQuadro')),
        _objects(get('adjudicante'), PARTY_FIELDS),
        _objects(get('adjudicatarios'), PARTY_FIELDS),
        _objects(get('CPV'), CPV_FIELDS),
    )


def _modification_row(record: Any, year: int) -> Row | None:
    identifier = _identifier(record)
    if identifier is None:
        return None
    return (
        identifier,
        year,
        _moment(record.get('modifContratoData')),
        _moment(record.get('modifDataPublicacao')),
        _integer(record.get('modifPrazoExecucao')),
        _number(record.get('modifContratoPrecoAlterado')),
        _encoded({key: record[key] for key in MODIFICATION_FIELDS if key in record}),
    )


def _contract_records(path: Path, year: int) -> Iterator[Any]:
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith('.json')]
        named = [name for name in members if Path(name).name.lower() == f'contratos{year}.json']
        chosen = named or members
        if len(chosen) != 1:
            raise RadarError(f'expected one JSON file inside the zip, found {len(chosen)}')
        with archive.open(chosen[0]) as stream:
            yield from iter_json_array(stream)


def _modification_records(path: Path) -> Iterator[Any]:
    with path.open('rb') as stream:
        yield from iter_json_array(stream)


def _grouped(table: str, rows: Iterable[Row | None]) -> Iterator[Batch]:
    present = (row for row in rows if row is not None)
    while batch := list(islice(present, BATCH_SIZE)):
        yield table, batch


def _batches(files: YearFiles) -> Iterator[Batch]:
    current = files.contracts
    try:
        contracts = _contract_records(files.contracts, files.year)
        yield from _grouped('contracts', (_contract_row(record, files.year) for record in contracts))
        current = files.modifications
        changes = _modification_records(files.modifications)
        yield from _grouped('modifications', (_modification_row(record, files.year) for record in changes))
    except (RadarError, OSError, EOFError, zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError) as error:
        raise RadarError(f'cannot load {current.name}: {error}') from None


def _spool(files: YearFiles, target: Path) -> Path:
    with target.open('wb') as handle:
        for batch in _batches(files):
            pickle.dump(batch, handle, pickle.HIGHEST_PROTOCOL)
    return target


def _unspool(path: Path) -> Iterator[Batch]:
    with path.open('rb') as handle:
        while handle.peek(1):
            yield pickle.load(handle)
    path.unlink()


def _process_pool(jobs: int) -> ProcessPoolExecutor | None:
    workers = min(jobs, os.cpu_count() or 1, MAX_WORKERS)
    if workers < 2:
        return None
    try:
        return ProcessPoolExecutor(workers)
    except (OSError, ImportError, NotImplementedError):
        return None


def _prepared(sources: Sequence[YearFiles], folder: Path) -> Iterator[tuple[int, Iterable[Batch]]]:
    pool = _process_pool(len(sources))
    if pool is None:
        for files in sources:
            yield files.year, _batches(files)
        return
    with tempfile.TemporaryDirectory(prefix='.renewal-radar-', dir=folder) as temporary:
        with pool:
            targets = [Path(temporary) / f'{index}.rows' for index in range(len(sources))]
            for files, spooled in zip(sources, pool.map(_spool, sources, targets)):
                yield files.year, _unspool(spooled)


def _columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in connection.execute(f'PRAGMA table_info({table})')]


def _matches_schema(connection: sqlite3.Connection) -> bool:
    return all(_columns(connection, table) == [name for name, _ in columns] for table, columns in TABLES.items())


def _create_schema(connection: sqlite3.Connection, database: Path) -> None:
    if connection.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0]:
        if not _matches_schema(connection):
            raise RadarError(f'{database} is not a renewal-radar database; choose another --db for fetch')
        return
    connection.execute('BEGIN IMMEDIATE')
    for table, columns in TABLES.items():
        definition = ', '.join(f'{name} {kind}' for name, kind in columns)
        connection.execute(f'CREATE TABLE {table} ({definition})')
    for statement in INDEXES:
        connection.execute(statement)
    connection.execute('COMMIT')


def _replace_year(connection: sqlite3.Connection, year: int, batches: Iterable[Batch]) -> YearCount:
    statements = {
        table: f'INSERT OR REPLACE INTO {table} VALUES ({", ".join("?" * len(columns))})'
        for table, columns in TABLES.items()
    }
    connection.execute('BEGIN IMMEDIATE')
    try:
        for table in TABLES:
            connection.execute(f'DELETE FROM {table} WHERE year = ?', (year,))
        for table, rows in batches:
            connection.executemany(statements[table], rows)
        counts = [
            connection.execute(f'SELECT COUNT(*) FROM {table} WHERE year = ?', (year,)).fetchone()[0]
            for table in TABLES
        ]
        connection.execute('COMMIT')
    except BaseException:
        if connection.in_transaction:
            connection.execute('ROLLBACK')
        raise
    return YearCount(year, *counts)


def load_years(database: Path, sources: Sequence[YearFiles]) -> Iterator[YearCount]:
    database.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(database, isolation_level=None)) as connection:
            connection.execute('PRAGMA cache_size = -100000')
            _create_schema(connection, database)
            with closing(_prepared(sources, database.parent)) as prepared:
                for year, batches in prepared:
                    yield _replace_year(connection, year, batches)
    except sqlite3.Error as error:
        raise RadarError(f'cannot write the database {database}: {error}') from error


def open_readonly(database: Path) -> sqlite3.Connection:
    if not database.is_file():
        raise RadarError(f'database {database} not found; run the fetch command first')
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(f'{database.resolve().as_uri()}?mode=ro', uri=True)
        if _matches_schema(connection):
            return connection
    except sqlite3.Error as error:
        if connection is not None:
            connection.close()
        raise RadarError(f'{database} is not a readable renewal-radar database ({error}); run the fetch command first') from error
    connection.close()
    raise RadarError(f'{database} is not a renewal-radar database; run the fetch command first')


def _modification(row: Row) -> Modification:
    changed_on, published_on, deadline_days, price, source = row
    return Modification(changed_on, published_on, deadline_days, price, json.loads(source))


def _contract(row: Row, modifications: Iterable[Modification]) -> Contract:
    identifier, year, types, *middle, buyers, suppliers, cpvs = row
    return Contract(
        identifier,
        year,
        json.loads(types),
        *middle,
        json.loads(buyers),
        json.loads(suppliers),
        json.loads(cpvs),
        tuple(modifications),
    )


_CONTRACT_QUERY = f'SELECT {", ".join(name for name, _ in TABLES["contracts"])} FROM contracts'
_MODIFICATION_QUERY = 'SELECT contract_id, changed_on, published_on, deadline_days, price, source FROM modifications'


def contract_by_id(connection: sqlite3.Connection, identifier: str) -> Contract | None:
    row = connection.execute(f'{_CONTRACT_QUERY} WHERE id = ?', (identifier,)).fetchone()
    if row is None:
        return None
    return _contract(row, _modifications_of(connection, identifier))


def _modifications_of(connection: sqlite3.Connection, identifier: str) -> list[Modification]:
    changes = connection.execute(f'{_MODIFICATION_QUERY} WHERE contract_id = ?', (identifier,))
    return [_modification(change[1:]) for change in changes]


def _all_modifications(connection: sqlite3.Connection) -> dict[str, list[Modification]]:
    changes: dict[str, list[Modification]] = {}
    for change in connection.execute(_MODIFICATION_QUERY):
        changes.setdefault(change[0], []).append(_modification(change[1:]))
    return changes


_CHANGED_DEADLINES = (
    'WITH changed AS (SELECT contract_id, MIN(deadline_days) AS low, MAX(deadline_days) AS high '
    'FROM modifications WHERE deadline_days > 0 GROUP BY contract_id) '
)
_ORIGINAL = '(CASE WHEN deadline_days > 0 THEN deadline_days END)'
_LONGEST = f'MAX(COALESCE({_ORIGINAL}, high), COALESCE(high, {_ORIGINAL}))'
_SHORTEST = f'MIN(COALESCE({_ORIGINAL}, low), COALESCE(low, {_ORIGINAL}))'


def iter_candidates(
    connection: sqlite3.Connection,
    min_price: float,
    include_closed: bool = False,
    end_between: tuple[date, date] | None = None,
) -> Iterator[Contract]:
    query = f'{_CONTRACT_QUERY} WHERE price >= ?'
    values: list[Any] = [min_price]
    if not include_closed:
        query += " AND COALESCE(closed_on, '') = '' AND COALESCE(end_type, '') = ''"
    if end_between is not None:
        query = query.replace(' WHERE ', ' LEFT JOIN changed ON changed.contract_id = contracts.id WHERE ')
        query = _CHANGED_DEADLINES + query
        query += f' AND julianday(signed) + {_LONGEST} >= julianday(?)'
        query += f' AND julianday(signed) + {_SHORTEST} <= julianday(?)'
        values += [day.isoformat() for day in end_between]
    changes = None if end_between is not None else _all_modifications(connection)
    for row in connection.execute(query, values):
        found = _modifications_of(connection, row[0]) if changes is None else changes.get(row[0], ())
        yield _contract(row, found)
