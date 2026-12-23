from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from datetime import date
from io import TextIOWrapper
from pathlib import Path

from renewal_radar.config import load_config
from renewal_radar.draft import DraftRequest, write_draft
from renewal_radar.fetch import DEFAULT_API_URL, Network, fetch
from renewal_radar.report import write_report
from renewal_radar.rules import open_listings, week_listings
from renewal_radar.sample import SampleRequest, write_sample
from renewal_radar.store import RadarError, open_readonly

DEFAULT_DATABASE = Path('renewal-radar.db')
DEFAULT_CONFIG = Path('renewal-radar.toml')


def _not_negative(text: str) -> float:
    value = float(text)
    if not 0 <= value < float('inf'):
        raise argparse.ArgumentTypeError(f'{text} must be zero or more')
    return value


def _positive(text: str) -> float:
    value = _not_negative(text)
    if not value:
        raise argparse.ArgumentTypeError(f'{text} must be above zero')
    return value


def _count(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f'{text} must be zero or more')
    return value


def _size(text: str) -> int:
    value = _count(text)
    if not value:
        raise argparse.ArgumentTypeError(f'{text} must be above zero')
    return value


def _day(text: str) -> date:
    try:
        if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', text):
            return date.fromisoformat(text)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f'{text!r} is not a date in the form YYYY-MM-DD')


def _common_options() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--db', type=Path, default=DEFAULT_DATABASE, metavar='PATH', help='SQLite database file')
    common.add_argument('--config', type=Path, metavar='PATH', help='TOML settings file')
    return common


def _config_path(given: Path | None) -> Path | None:
    if given is None:
        return DEFAULT_CONFIG if DEFAULT_CONFIG.is_file() else None
    if not given.is_file():
        raise RadarError(f'config file {given} not found')
    return given


def _run_fetch(options: argparse.Namespace) -> None:
    network = Network(options.timeout, options.retries, options.retry_wait)
    contracts = modifications = 0
    for count in fetch(options.db, options.from_dir, options.years, options.api_url, network):
        print(f'{count.year}: {count.contracts} contracts, {count.modifications} modifications', flush=True)
        contracts += count.contracts
        modifications += count.modifications
    print(f'Total: {contracts} contracts, {modifications} modifications')


def _add_fetch(commands: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    defaults = Network()
    parser = commands.add_parser('fetch', parents=[common], help='load Portal BASE data into the database')
    parser.add_argument('--from-dir', type=Path, metavar='DIR', help='load files already on disk')
    parser.add_argument('--years', type=int, nargs='+', metavar='YEAR', help='years to load')
    parser.add_argument('--api-url', default=DEFAULT_API_URL, metavar='URL', help='dataset API address')
    parser.add_argument('--timeout', type=_positive, default=defaults.timeout, metavar='SECONDS')
    parser.add_argument('--retries', type=_count, default=defaults.retries, metavar='N')
    parser.add_argument('--retry-wait', type=_not_negative, default=defaults.retry_wait, metavar='SECONDS')
    parser.set_defaults(handler=_run_fetch)


def _run_report(options: argparse.Namespace) -> None:
    select = open_listings if options.all_open else week_listings
    with closing(open_readonly(options.db)) as connection:
        listings = select(connection, options.settings, options.as_of)
    paths = write_report(listings, options.as_of, options.all_open, options.out)
    print(f'{len(listings)} contracts')
    for path in paths:
        print(path)


def _run_draft(options: argparse.Namespace) -> None:
    request = DraftRequest(options.id, options.as_of, options.to, options.out, options.force)
    with closing(open_readonly(options.db)) as connection:
        draft = write_draft(connection, options.settings, request)
    for warning in draft.warnings:
        print(f'warning: {warning}', file=sys.stderr)
    print(draft.path)


def _run_sample(options: argparse.Namespace) -> None:
    out = options.out or Path('output') / f'sample-{options.as_of.isoformat()}.md'
    request = SampleRequest(options.size, options.as_of, options.seed, out)
    with closing(open_readonly(options.db)) as connection:
        sample = write_sample(connection, options.settings, request)
    if sample.count < options.size:
        print(f'only {sample.count} of the {options.size} requested contracts are available')
    print(f'{sample.count} of {sample.population} contracts')
    print(sample.path)


def _dated_options() -> argparse.ArgumentParser:
    dated = argparse.ArgumentParser(add_help=False)
    dated.add_argument('--as-of', type=_day, default=date.today(), metavar='YYYY-MM-DD', help='reference date')
    return dated


def _add_outputs(commands: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    parents = [common, _dated_options()]
    report = commands.add_parser('report', parents=parents, help='write the contracts to act on, as HTML and CSV')
    report.add_argument('--all-open', action='store_true', help='every contract inside its window')
    report.add_argument('--out', type=Path, default=Path('output'), metavar='DIR', help='output folder')
    report.set_defaults(handler=_run_report)
    draft = commands.add_parser('draft', parents=parents, help='write an outreach draft to a file')
    draft.add_argument('id', metavar='ID', help='contract id')
    draft.add_argument('--to', metavar='ADDRESS', help='recipient address, never guessed')
    draft.add_argument('--out', type=Path, metavar='FILE', help='draft file')
    draft.add_argument('--force', action='store_true', help='replace an existing draft file')
    draft.set_defaults(handler=_run_draft)
    sample = commands.add_parser('sample', parents=parents, help='write a checklist to compare with Portal BASE')
    sample.add_argument('--size', type=_size, default=20, metavar='N', help='number of contracts')
    sample.add_argument('--seed', type=int, default=1, metavar='INT', help='random seed')
    sample.add_argument('--out', type=Path, metavar='FILE', help='checklist file')
    sample.set_defaults(handler=_run_sample)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='renewal-radar', description='Find public contracts that are close to their estimated end.'
    )
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')
    common = _common_options()
    _add_fetch(commands, common)
    _add_outputs(commands, common)
    return parser


def _tolerant_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(errors='backslashreplace')


def _fail(message: str) -> int:
    print(f'error: {" ".join(message.split())}', file=sys.stderr)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    _tolerant_console()
    options = build_parser().parse_args(argv)
    try:
        options.config = _config_path(options.config)
        options.settings = load_config(options.config)
        options.handler(options)
    except KeyboardInterrupt:
        return _fail('interrupted')
    except (RadarError, OSError) as error:
        return _fail(str(error))
    except sqlite3.Error as error:
        return _fail(f'cannot read the database {options.db}: {error}')
    except Exception as error:
        return _fail(f'unexpected {type(error).__name__}: {error}')
    return 0
