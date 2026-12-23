from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from io import TextIOWrapper
from pathlib import Path

from renewal_radar.config import load_config
from renewal_radar.fetch import DEFAULT_API_URL, Network, fetch
from renewal_radar.store import RadarError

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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='renewal-radar', description='Find public contracts that are close to their estimated end.'
    )
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')
    common = _common_options()
    _add_fetch(commands, common)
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
    except Exception as error:
        return _fail(f'unexpected {type(error).__name__}: {error}')
    return 0
