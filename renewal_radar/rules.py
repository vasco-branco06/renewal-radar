from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

from renewal_radar.config import Config, Window, normalise_nif
from renewal_radar.store import Contract, Record, iter_candidates

HIDDEN_SUPPLIER = 'supplier hidden (no organisation NIF)'
HIDDEN_NAME = '[hidden]'
ORGANISATION_NIF_PREFIXES = ('5', '6', '98')
NOT_STATED = 'not stated'
SEPARATOR = ' | '
FRAMEWORK_NOTE = 'Framework agreement: only framework suppliers can compete'
LINK = 'https://www.base.gov.pt/Base4/pt/detalhe/?type=contratos&id='
CSV_COLUMNS = (
    'contract_id',
    'contracting_entity',
    'entity_nif',
    'object',
    'supplier',
    'price_eur',
    'signing_date',
    'deadline_days',
    'estimated_end',
    'window_opens',
    'window_closes',
    'reasons',
    'date_confidence',
    'framework_agreement',
    'link',
)

_ISO_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_FRAMEWORK_ARTICLE = re.compile(
    r'\bart(?:igos?|s?(?:\s*\.)?(?:\s*os?\b)?(?:\s*\.)?)'
    r'\s*(?:n\s*\.\s*os?\s*)?'
    r'(?:[0-9]+(?:\s*\.\s*o\b)?(?:\s*-\s*[a-z]\b)?\s*(?:,|e\b|a\b|ou\b)\s*)*'
    r'25[89](?![0-9]|\s*/\s*[0-9])'
)

_LETTER = r'[^\W\d_AO]'
_LETTER_OR_DIGIT = r'[^\W_AO]'
_GAP = r'[ .\-\u2010-\u2015]*'
_NINE_DIGITS = re.compile(r'[0-9]{9}')


@dataclass(frozen=True)
class Estimate:
    deadline_days: int
    original_days: int | None
    end: date

    @property
    def changed(self) -> bool:
        return self.original_days != self.deadline_days

    @property
    def low_confidence(self) -> bool:
        return self.original_days is not None and self.deadline_days < self.original_days


@dataclass(frozen=True)
class ActionWindow:
    opens: date
    closes: date
    days_before: int
    price_band: str


@dataclass(frozen=True)
class Supplier:
    shown: str
    hidden: bool
    maskable: bool


@dataclass(frozen=True)
class Listing:
    contract_id: str
    entities: tuple[str, ...]
    entity_nifs: tuple[str, ...]
    object: str
    suppliers: tuple[str, ...]
    price: float | None
    signing_date: date
    deadline_days: int
    estimated_end: date
    window_opens: date | None
    window_closes: date | None
    reasons: str
    low_confidence: bool
    framework: bool
    has_maskable_supplier: bool

    @property
    def contracting_entity(self) -> str:
        return SEPARATOR.join(self.entities)

    @property
    def entity_nif(self) -> str:
        return SEPARATOR.join(self.entity_nifs)

    @property
    def supplier(self) -> str:
        return SEPARATOR.join(self.suppliers) or NOT_STATED

    @property
    def price_eur(self) -> str:
        return '' if self.price is None else f'{self.price:.2f}'

    @property
    def date_confidence(self) -> str:
        return 'low' if self.low_confidence else 'normal'

    @property
    def framework_agreement(self) -> str:
        return 'yes' if self.framework else 'no'

    @property
    def link(self) -> str:
        return LINK + self.contract_id

    def columns(self) -> dict[str, str]:
        values = (getattr(self, name) for name in CSV_COLUMNS)
        return {name: '' if value is None else str(value) for name, value in zip(CSV_COLUMNS, values)}


def _shift(day: date, days: int) -> date:
    try:
        return day + timedelta(days=days)
    except OverflowError:
        return date.max if days > 0 else date.min


def signing_date(contract: Contract) -> date | None:
    text = contract.signed
    if not text or not _ISO_DATE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def estimate(contract: Contract) -> Estimate | None:
    signed = signing_date(contract)
    original = contract.deadline_days
    if original is not None and original <= 0:
        original = None
    changes = [
        (change.changed_on or '', change.published_on or '', change.deadline_days)
        for change in contract.modifications
        if change.deadline_days is not None and change.deadline_days > 0
    ]
    days = max(changes)[2] if changes else original
    if signed is None or days is None:
        return None
    try:
        end = signed + timedelta(days=days)
    except OverflowError:
        return None
    return Estimate(days, original, end)


def _euros(amount: float) -> str:
    text = f'{amount:,.2f}'.removesuffix('.00')
    return f'{text.replace(",", " ")} EUR'


def _price_band(windows: Sequence[Window], position: int) -> str:
    low = windows[position - 1].below if position else None
    high = windows[position].below
    if low is None:
        return 'any price' if high is None else f'price below {_euros(high)}'
    if high is None:
        return f'price of {_euros(low)} or more'
    return f'price from {_euros(low)} to below {_euros(high)}'


def action_window(price: float | None, end: date, windows: Sequence[Window]) -> ActionWindow | None:
    if price is None:
        return None
    for position, window in enumerate(windows):
        if window.below is None or price < window.below:
            opens = _shift(end, -window.opens)
            closes = _shift(end, -window.closes)
            return ActionWindow(opens, closes, window.opens, _price_band(windows, position))
    return None


def is_closed(contract: Contract) -> bool:
    return bool(contract.closed_on) or bool(contract.end_type)


def matches_cpv(contract: Contract, prefixes: Sequence[str]) -> bool:
    if not prefixes:
        return True
    entries = contract.cpvs or []
    main = [entry for entry in entries if _value(entry, 'CPVObjeto').casefold() == 'principal']
    return any(_value(entry, 'cpvID').startswith(tuple(prefixes)) for entry in main or entries)


def matches_nuts(contract: Contract, prefixes: Sequence[str]) -> bool:
    if not prefixes:
        return True
    wanted = tuple(prefix.upper() for prefix in prefixes)
    return any(_value(buyer, 'NUTsCod').upper().startswith(wanted) for buyer in contract.buyers or [])


def has_status(contract: Contract, statuses: Sequence[str]) -> bool:
    return (contract.status or '').strip().casefold() in {status.casefold() for status in statuses}


def is_eligible(contract: Contract, config: Config) -> bool:
    filters = config.filters
    estimated = estimate(contract)
    types = [kind.strip() for kind in contract.types or []]
    return (
        estimated is not None
        and estimated.deadline_days >= filters.min_deadline_days
        and contract.price is not None
        and contract.price >= filters.min_price
        and bool(types)
        and all(kind in filters.types for kind in types)
        and (filters.include_closed or not is_closed(contract))
        and not has_status(contract, filters.excluded_statuses)
        and matches_cpv(contract, filters.cpv_prefixes)
        and matches_nuts(contract, filters.nuts_prefixes)
    )


def is_framework(contract: Contract) -> bool:
    if (contract.framework_no or '').strip():
        return True
    return _FRAMEWORK_ARTICLE.search(_fold(contract.procedure or '')) is not None


def _value(record: Record, key: str) -> str:
    value = record.get(key)
    return '' if value is None else str(value).strip()


@lru_cache(maxsize=4096)
def _fold_character(character: str) -> str:
    decomposed = unicodedata.normalize('NFKD', character)
    return ''.join(letter for letter in decomposed if not unicodedata.combining(letter)).casefold()


def _fold(text: str) -> str:
    return ''.join(map(_fold_character, text))


def is_valid_nif(nif: str) -> bool:
    if len(nif) != 9 or not (nif.isascii() and nif.isdigit()):
        return False
    total = sum(int(digit) * weight for digit, weight in zip(nif, range(9, 1, -1)))
    check = 11 - total % 11
    return int(nif[8]) == (0 if check >= 10 else check)


def is_organisation_nif(nif: str) -> bool:
    return nif.startswith(ORGANISATION_NIF_PREFIXES) and is_valid_nif(nif)


def suppliers_of(contract: Contract, config: Config) -> tuple[Supplier, ...]:
    found: list[Supplier] = []
    for record in contract.suppliers or []:
        name = _value(record, 'descEntContrato')
        maskable = not is_organisation_nif(normalise_nif(_value(record, 'nifEntContrato')))
        hidden = maskable and config.privacy.hide_natural_persons
        found.append(Supplier(HIDDEN_SUPPLIER if hidden else name or NOT_STATED, hidden, maskable))
    return tuple(found)


def _folded_positions(text: str) -> tuple[str, list[int], list[int]]:
    folded: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for position, character in enumerate(text):
        plain = ' ' if character.isspace() else _fold_character(character)
        if character in 'ªº':
            plain = plain.upper()
        if not plain or (plain == ' ' and folded and folded[-1] == ' '):
            if ends:
                ends[-1] = position + 1
            continue
        for letter in plain:
            folded.append(letter)
            starts.append(position)
            ends.append(position + 1)
    return ''.join(folded), starts, ends


def _name_pattern(name: str) -> str | None:
    wanted = ' '.join(_fold(name).split())
    words = sum(any(map(str.isalnum, word)) for word in wanted.split())
    if not words:
        return None
    if words > 2:
        return f'(?i:{re.escape(wanted)})'
    edge = _LETTER if any(map(str.isalpha, wanted)) else _LETTER_OR_DIGIT
    return f'(?<!{edge})(?i:{re.escape(wanted)})(?!{edge})'


def _identifier_pattern(identifier: str) -> str | None:
    wanted = ''.join(filter(str.isalnum, _fold(identifier))).removeprefix('pt')
    if len(wanted) < 5 or not any(map(str.isdigit, wanted)) or len(set(wanted)) == 1:
        return None
    edge = '[0-9]' if _NINE_DIGITS.fullmatch(wanted) else _LETTER_OR_DIGIT
    body = _GAP.join(map(re.escape, wanted))
    return f'(?:(?<!{_LETTER_OR_DIGIT})pt{_GAP}|(?<!{edge})){body}(?!{edge})'


def remove_suppliers(text: str, hidden: Sequence[Record], marker: str) -> str:
    if not hidden:
        return text
    folded, starts, ends = _folded_positions(text)
    spans = sorted(
        (starts[found.start()], ends[found.end() - 1])
        for record in hidden
        for pattern in (
            _name_pattern(_value(record, 'descEntContrato')),
            _identifier_pattern(_value(record, 'nifEntContrato')),
        )
        if pattern
        for found in re.finditer(pattern, folded)
    )
    pieces: list[str] = []
    done = 0
    for start, end in spans:
        if start >= done:
            pieces += [text[done:start], marker]
        done = max(done, end)
    return ''.join(pieces) + text[done:]


def object_text(contract: Contract, suppliers: Sequence[Supplier], marker: str = HIDDEN_NAME) -> str:
    hidden = [record for record, supplier in zip(contract.suppliers or [], suppliers) if supplier.hidden]
    return remove_suppliers(contract.object or '', hidden, marker)


def reasons_text(estimated: Estimate, window: ActionWindow | None, framework: bool) -> str:
    if window is None:
        parts = ['No action window: the contract price is not stated']
    else:
        parts = [
            f'Window opens {window.opens.isoformat()}, {window.days_before} days before the estimated end '
            f'on {estimated.end.isoformat()} ({window.price_band})'
        ]
    if framework:
        parts.append(FRAMEWORK_NOTE)
    if estimated.changed:
        before = 'not stated' if estimated.original_days is None else f'{estimated.original_days} days'
        parts.append(f'Deadline changed by a modification from {before} to {estimated.deadline_days} days')
    if estimated.low_confidence:
        parts.append('Low confidence: the changed deadline is shorter than the original one')
    return '. '.join(parts) + '.'


def build_listing(contract: Contract, config: Config) -> Listing | None:
    estimated = estimate(contract)
    signed = signing_date(contract)
    if estimated is None or signed is None:
        return None
    window = action_window(contract.price, estimated.end, config.windows)
    framework = is_framework(contract)
    suppliers = suppliers_of(contract, config)
    buyers = contract.buyers or []
    return Listing(
        contract.id,
        tuple(_value(buyer, 'descEntContrato') for buyer in buyers),
        tuple(''.join(_value(buyer, 'nifEntContrato').split()) for buyer in buyers),
        object_text(contract, suppliers),
        tuple(supplier.shown for supplier in suppliers),
        contract.price,
        signed,
        estimated.deadline_days,
        estimated.end,
        window.opens if window else None,
        window.closes if window else None,
        reasons_text(estimated, window, framework),
        estimated.low_confidence,
        framework,
        any(supplier.maskable for supplier in suppliers),
    )


def week_of(as_of: date) -> tuple[date, date]:
    monday = _shift(as_of, -as_of.weekday())
    return monday, _shift(monday, 6)


def _select(contracts: Iterable[Contract], config: Config, earliest: date, latest: date, still_open: date) -> list[Listing]:
    found: list[tuple[date, str, Listing]] = []
    for contract in contracts:
        estimated = estimate(contract)
        if estimated is None:
            continue
        window = action_window(contract.price, estimated.end, config.windows)
        if window is None or not (earliest <= window.opens <= latest and window.closes >= still_open):
            continue
        if not is_eligible(contract, config):
            continue
        listing = build_listing(contract, config)
        if listing is not None:
            found.append((window.closes, listing.contract_id, listing))
    return [listing for _, _, listing in sorted(found, key=lambda item: item[:2])]


def select_week(contracts: Iterable[Contract], config: Config, as_of: date) -> list[Listing]:
    monday, sunday = week_of(as_of)
    return _select(contracts, config, monday, sunday, date.min)


def select_open(contracts: Iterable[Contract], config: Config, as_of: date) -> list[Listing]:
    return _select(contracts, config, date.min, as_of, as_of)


def _candidates(
    connection: sqlite3.Connection, config: Config, end_between: tuple[date, date]
) -> Iterator[Contract]:
    filters = config.filters
    return iter_candidates(connection, filters.min_price, filters.include_closed, end_between)


def week_listings(connection: sqlite3.Connection, config: Config, as_of: date) -> list[Listing]:
    monday, sunday = week_of(as_of)
    earliest = _shift(monday, min(window.opens for window in config.windows))
    latest = _shift(sunday, max(window.opens for window in config.windows))
    return select_week(_candidates(connection, config, (earliest, latest)), config, as_of)


def open_listings(connection: sqlite3.Connection, config: Config, as_of: date) -> list[Listing]:
    earliest = _shift(as_of, min(window.closes for window in config.windows))
    latest = _shift(as_of, max(window.opens for window in config.windows))
    return select_open(_candidates(connection, config, (earliest, latest)), config, as_of)
