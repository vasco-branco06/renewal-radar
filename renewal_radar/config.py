from __future__ import annotations

import math
import re
import tomllib
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from renewal_radar.store import RadarError

DEFAULT_TYPES = ('Aquisição de bens móveis', 'Aquisição de serviços', 'Locação de bens móveis')
_WORKS = 'obras publicas'
_NIF = re.compile(r'[0-9]{9}')

Table = Mapping[str, Any]


@dataclass(frozen=True)
class Filters:
    types: tuple[str, ...] = DEFAULT_TYPES
    min_deadline_days: int = 180
    min_price: float = 10000.0
    excluded_statuses: tuple[str, ...] = ('Em Anulação',)
    include_closed: bool = False
    cpv_prefixes: tuple[str, ...] = ()
    nuts_prefixes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Window:
    opens: int
    closes: int
    below: float | None = None


DEFAULT_WINDOWS = (Window(120, 60, 75000.0), Window(180, 120, 130000.0), Window(365, 180))


@dataclass(frozen=True)
class Privacy:
    hide_natural_persons: bool = True


@dataclass(frozen=True)
class Sender:
    name: str = ''
    company: str = ''
    email: str = ''
    phone: str = ''


@dataclass(frozen=True)
class DraftSettings:
    do_not_contact: Path | None = None


@dataclass(frozen=True)
class Config:
    filters: Filters = field(default_factory=Filters)
    windows: tuple[Window, ...] = DEFAULT_WINDOWS
    privacy: Privacy = field(default_factory=Privacy)
    sender: Sender = field(default_factory=Sender)
    draft: DraftSettings = field(default_factory=DraftSettings)


def _read_text(path: Path, what: str) -> str:
    try:
        return path.read_bytes().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise RadarError(f'{what} {path} is not valid UTF-8') from None
    except OSError as error:
        raise RadarError(f'cannot read {what} {path}: {error.strerror or error}') from None


def _table(value: Any, name: str, keys: tuple[str, ...]) -> Table:
    if not isinstance(value, dict):
        raise RadarError(f'{name} must be a table')
    unknown = sorted(set(value) - set(keys))
    if unknown:
        raise RadarError(f'unknown key in {name}: {", ".join(unknown)}')
    return value


def _flag(table: Table, key: str, default: bool, name: str) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise RadarError(f'{name}.{key} must be true or false')
    return value


def _whole(value: Any, name: str) -> int:
    if type(value) is not int or value < 0:
        raise RadarError(f'{name} must be a whole number, zero or more')
    return value


def _amount(value: Any, name: str) -> float:
    if type(value) not in (int, float) or not 0 <= value < math.inf:
        raise RadarError(f'{name} must be a number, zero or more')
    return float(value)


def _string(table: Table, key: str, name: str) -> str:
    value = table.get(key, '')
    if not isinstance(value, str):
        raise RadarError(f'{name}.{key} must be a string')
    return value


def _strings(table: Table, key: str, default: tuple[str, ...], name: str) -> tuple[str, ...]:
    if key not in table:
        return default
    value = table[key]
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise RadarError(f'{name}.{key} must be a list of non-empty strings')
    return tuple(item.strip() for item in value)


def _is_works(kind: str) -> bool:
    decomposed = unicodedata.normalize('NFKD', kind)
    plain = ''.join(letter for letter in decomposed if not unicodedata.combining(letter))
    return _WORKS in ' '.join(plain.casefold().split())


def _filters(value: Any) -> Filters:
    default = Filters()
    keys = tuple(Filters.__dataclass_fields__)
    table = _table(value, 'filters', keys)
    types = _strings(table, 'types', default.types, 'filters')
    if any(map(_is_works, types)):
        raise RadarError('filters.types must not include public works contracts')
    return Filters(
        types,
        _whole(table.get('min_deadline_days', default.min_deadline_days), 'filters.min_deadline_days'),
        _amount(table.get('min_price', default.min_price), 'filters.min_price'),
        _strings(table, 'excluded_statuses', default.excluded_statuses, 'filters'),
        _flag(table, 'include_closed', default.include_closed, 'filters'),
        _strings(table, 'cpv_prefixes', default.cpv_prefixes, 'filters'),
        _strings(table, 'nuts_prefixes', default.nuts_prefixes, 'filters'),
    )


def _window(value: Any, name: str) -> Window:
    table = _table(value, name, ('below', 'opens', 'closes'))
    missing = [key for key in ('opens', 'closes') if key not in table]
    if missing:
        raise RadarError(f'{name} is missing {" and ".join(missing)}')
    opens = _whole(table['opens'], f'{name}.opens')
    closes = _whole(table['closes'], f'{name}.closes')
    if opens <= closes:
        raise RadarError(f'{name}.opens must be larger than {name}.closes (days before the estimated end)')
    below = _amount(table['below'], f'{name}.below') if 'below' in table else None
    return Window(opens, closes, below)


def _windows(value: Any) -> tuple[Window, ...]:
    if not isinstance(value, list) or not value:
        raise RadarError('windows must be a non-empty list of [[windows]] tables')
    windows = tuple(_window(item, f'windows[{number}]') for number, item in enumerate(value, 1))
    limits = [window.below for window in windows[:-1]]
    if windows[-1].below is not None:
        raise RadarError('the last window must not have below, so that every price has a window')
    if any(limit is None for limit in limits) or any(low >= high for low, high in zip(limits, limits[1:])):
        raise RadarError('every window but the last needs below, in increasing order')
    return windows


def _privacy(value: Any) -> Privacy:
    table = _table(value, 'privacy', ('hide_natural_persons',))
    return Privacy(_flag(table, 'hide_natural_persons', True, 'privacy'))


def _sender(value: Any) -> Sender:
    keys = tuple(Sender.__dataclass_fields__)
    table = _table(value, 'sender', keys)
    return Sender(*(_string(table, key, 'sender').strip() for key in keys))


def _draft(value: Any, folder: Path) -> DraftSettings:
    table = _table(value, 'draft', ('do_not_contact',))
    if 'do_not_contact' not in table:
        return DraftSettings()
    name = _string(table, 'do_not_contact', 'draft')
    if not name.strip():
        raise RadarError('draft.do_not_contact must name a file')
    return DraftSettings(folder / name)


def _parse(data: Table, folder: Path) -> Config:
    _table(data, 'the settings file', ('filters', 'windows', 'privacy', 'sender', 'draft'))
    return Config(
        _filters(data.get('filters', {})),
        _windows(data['windows']) if 'windows' in data else DEFAULT_WINDOWS,
        _privacy(data.get('privacy', {})),
        _sender(data.get('sender', {})),
        _draft(data.get('draft', {}), folder),
    )


def load_config(path: Path | None) -> Config:
    if path is None:
        return Config()
    text = _read_text(path, 'config file')
    try:
        data = tomllib.loads(text.replace('\r\n', '\n'))
        return _parse(data, path.parent)
    except (tomllib.TOMLDecodeError, RecursionError) as error:
        raise RadarError(f'config file {path} is not valid TOML: {error}') from None
    except RadarError as error:
        raise RadarError(f'config file {path}: {error}') from None


def normalise_nif(text: str) -> str:
    compact = ''.join(text.split()).upper()
    return compact.removeprefix('PT')


def load_do_not_contact(config: Config) -> frozenset[str]:
    path = config.draft.do_not_contact
    if path is None:
        return frozenset()
    blocked: set[str] = set()
    for number, line in enumerate(_read_text(path, 'do-not-contact file').splitlines(), 1):
        entry = line.partition('#')[0]
        if not entry.strip():
            continue
        nif = normalise_nif(entry)
        if not _NIF.fullmatch(nif):
            raise RadarError(f'do-not-contact file {path}: line {number} is not a NIF')
        blocked.add(nif)
    return frozenset(blocked)
