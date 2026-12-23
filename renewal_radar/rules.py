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

HIDDEN_SUPPLIER = 'natural person (hidden)'
HIDDEN_NAME = '[hidden]'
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

_WORD_START = r'(?<![^\W_])'
_WORD_END = r'(?![^\W_])'
_LEGAL_WORDS = (
    'associacao associacio associacion asociacion asociacio association associazione associatie biedriba '
    'fundacao fundacio fundacion fundazioa foundation fondation fondazione stichting stiftung verein vereniging '
    'cooperativa cooperative consorcio consorci consortium consorzio gesellschaft aktiengesellschaft '
    'sociedade sociedad societe societa society spolka społka'
).split()
_CLEAR_FORM = re.compile(
    _WORD_START
    + rf'(?:{"|".join(_LEGAL_WORDS)}|unlimited company'
    + r'|lda|l\.da|ld\.a|limitada|unipessoal|unipersonal|gmbh|mbh|llc|l\.l\.c|llp|ltd|ltda|limited'
    + r'|inc|incorporated|corp|corporation|plc|srl|s\. ?r\. ?l|sarl|s\. ?a\. ?r\. ?l|s\.r\.o|pty|sgps|crl|c\.r\.l'
    + r'|eireli|e\.p\.e|epe|sp\. ?z ?o\. ?o|d\.o\.o|kft|aps'
    + r'|sasu|s\.a\.s\.u|eurl|e\.u\.r\.l|aisbl|a\.i\.s\.b\.l|asbl|a\.s\.b\.l|ivzw|vzw|v\.z\.w|bvba|b\.v\.b\.a|cvba'
    + r'|sprl|s\.p\.r\.l|sccl|s\.c\.c\.l|scrl|s\.c\.r\.l|scarl|s\.c\.a\.?r\.l|oyj|pllc|p\.l\.l\.c|eeig|kgaa|eood|nyrt'
    + r'|slne|s\.l\.n\.e|s\.a\.p\.i|s\.a r\.l|sa/nv|nv/sa|sp\. ?z\.o\.o|sp\.k|co\., ?lt|s\.coop|s\. coop\.'
    + r'|(?:soc|sdad)\.? ?coop|unipersonale|snc di|s\.a\.s\.? di)'
    + _WORD_END
)
_LONG_DOTTED = r's\s*\.\s*a\s*\.\s*[sul]|s\s*\.\s*l\s*\.\s*[ulo]|s\s*\.\s*p\s*\.\s*a'
_SHORT_DOTTED = r's\s*\.\s*[ale]|b\s*\.\s*v|n\s*\.\s*v|a\s*\.\s*[gsb]'
_DOTTED_FORM = re.compile(f'{_WORD_START}(?:{_LONG_DOTTED}|{_SHORT_DOTTED}){_WORD_END}', re.IGNORECASE)
_LONG_DOTTED_FIRST = re.compile(f'(?:{_LONG_DOTTED}){_WORD_END}', re.IGNORECASE)
_LEADING_FORM = re.compile(r'(?:SAS|UAB)\s+\S')
_AFTER_FORM = re.compile(r'\.?\s*(?:$|[,;(/\-–—])')
_SHORT_FORM = r'(?:SA|SAS|SAU|SL|SLU|SLL|BV|NV|AG|AB|AS|SE|SPA|SpA|KG|OY|Oy)'
_SEPARATED_FORM = re.compile(rf'[,\-–—]\s*{_SHORT_FORM}(?=\.?\s*(?:$|[,;(\-–—]))')
_LAST_FORM = re.compile(rf'([^\s.,]+)[\s.]+({_SHORT_FORM})$')
_PAIR_FORM = r'LP|SC|KK|eV|(?i:l\.p|s\.c|e\.v|k\.k|k\.g)'
_LONGER_FORM = (
    r'SLP|SLL|SCP|SCA|SCS|SNC|SCL|SCoop|SCOOP|Sl|sl|Sas|SaS|Spa|spa|UAB|OU|OÜ|Oü|GbR|GBR|OHG|DAC|ACE|AIE|PTE|Pte'
    r'|PVT|Pvt|ASA|EHF|DOO|Doo|SRO|VOF|CIC|ETS|A/S|a/s'
    r'|(?i:s\.l\.p|s\.l\.l|s\.c\.p|s\.c\.a|s\.c\.s|s\.n\.c|s\.c\.l|g\.b\.r|o\.h\.g|d\.a\.c|a\.c\.e|a\.i\.e|v\.o\.f)'
)
_GUARDED_FORM = re.compile(
    rf'(?<![^\s,\-–—])(?:(?P<pair>{_PAIR_FORM})|{_LONGER_FORM})(?=\.?\s*(?:$|[,;(/\-–—]))'
)
_PARTNERS_FORM = re.compile(r'&.*,\s*P\.\s?C$')
_INTERIOR_SL = re.compile(r'(?<![^\s,])(?:SL|Sl|S\.L\.?)(?=[\s\-–—])')
_TRADE_WORDS = frozenset('centro comunicaciones ensayos ingenieria laboral servicios sistemas soluciones'.split())
_DECORATION = re.compile(
    r'(?:\([^()]*\)?'
    r'|[\s,\-–—]+(?:sucursal|suc\.)(?![^\W\d_]).*'
    r'|[\s,\-–—]+(?:portugal|espanha|españa|spain|france|frança|italia|itália|deutschland|germany))$',
    re.IGNORECASE,
)
_PARTICLES = frozenset({'de', 'da', 'do', 'das', 'dos', 'e'})
_GIVEN_NAMES = frozenset(
    'alexandra alexandre ana andre andreia antonio armando artur beatriz bruno carla carlos catarina claudia cristina '
    'daniel david diana diogo duarte eduardo elisabete fatima fernanda fernando filipa filipe francisco goncalo helder '
    'helena henrique hugo ines isabel joana joao joaquim jorge jose julio liliana luis luisa manuel manuela marcia '
    'marco margarida maria mario marisa marta miguel monica nelson nuno patricia paula paulo pedro rafael raquel '
    'ricardo rita roberto rodrigo rosa rui sandra sara sergio silvia sofia sonia susana tania teresa tiago vanessa '
    'vera vitor'.split()
)
_SURNAMES = frozenset(
    'almeida alves antunes cardoso carvalho coelho correia costa cruz cunha fernandes ferreira fonseca gomes goncalves '
    'lopes machado marques martins matos mendes monteiro moreira neves nunes oliveira pereira pinto pires ramos reis '
    'ribeiro rocha rodrigues santos silva simoes soares sousa teixeira vieira'.split()
)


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


def is_eligible(contract: Contract, config: Config) -> bool:
    filters = config.filters
    estimated = estimate(contract)
    types = [kind.strip() for kind in contract.types or []]
    excluded = {status.casefold() for status in filters.excluded_statuses}
    return (
        estimated is not None
        and estimated.deadline_days >= filters.min_deadline_days
        and contract.price is not None
        and contract.price >= filters.min_price
        and bool(types)
        and all(kind in filters.types for kind in types)
        and (filters.include_closed or not is_closed(contract))
        and (contract.status or '').strip().casefold() not in excluded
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
    if nif.startswith('0') or (nif.startswith('4') and not nif.startswith('45')):
        return False
    total = sum(int(digit) * weight for digit, weight in zip(nif, range(9, 1, -1)))
    check = 11 - total % 11
    return int(nif[8]) == (0 if check >= 10 else check)


def _without_decoration(name: str) -> str:
    while True:
        trimmed = _DECORATION.sub('', name.strip(' .,;-–—/')).strip(' .,;-–—/')
        if trimmed == name:
            return name
        name = trimmed


def _has_dotted_form(name: str) -> bool:
    if _LONG_DOTTED_FIRST.match(name):
        return True
    return any(_AFTER_FORM.match(name, found.end()) for found in _DOTTED_FORM.finditer(name))


def _ends_in_short_form(name: str) -> bool:
    found = _LAST_FORM.search(name)
    if found is None:
        return False
    before, form = _fold(found[1]), found[2]
    if before in _PARTICLES:
        return False
    return form != 'SA' or _fold(name.split()[0]) not in _GIVEN_NAMES


def _words(name: str) -> frozenset[str]:
    return frozenset(re.findall(r'[^\W\d_]+', _fold(name)))


def _follows_name(before: str, pair: bool) -> bool:
    words = before.rstrip(' ,-–—').split()
    if not words or _fold(words[-1]) in _PARTICLES:
        return False
    return not pair or len(words[-1].rstrip('.')) > 1


def _has_guarded_form(name: str) -> bool:
    words = _words(name)
    if words & _GIVEN_NAMES:
        return False
    for found in _GUARDED_FORM.finditer(name):
        pair = found['pair'] is not None or found[0].casefold() == 'spa'
        if _follows_name(name[: found.start()], pair) and not (pair and words & _SURNAMES):
            return True
    return False


def _has_interior_sl(name: str) -> bool:
    words = _words(name)
    if words & _GIVEN_NAMES or not words & _TRADE_WORDS:
        return False
    return any(_follows_name(name[: found.start()], False) for found in _INTERIOR_SL.finditer(name))


def has_company_form(name: str) -> bool:
    name = unicodedata.normalize('NFC', ' '.join(name.split()))
    if _CLEAR_FORM.search(_fold(name)):
        return True
    core = _without_decoration(name)
    if _LEADING_FORM.match(core):
        return True
    if _has_dotted_form(core) or _SEPARATED_FORM.search(core) is not None or _ends_in_short_form(core):
        return True
    return _has_guarded_form(core) or _has_interior_sl(core) or _PARTNERS_FORM.search(core) is not None


def is_natural_person(nif: str | None, name: str) -> bool:
    number = normalise_nif(nif or '')
    if number.startswith(('1', '2', '3')):
        return True
    return not is_valid_nif(number) and not has_company_form(name)


def suppliers_of(contract: Contract, config: Config) -> tuple[Supplier, ...]:
    found: list[Supplier] = []
    for record in contract.suppliers or []:
        name = _value(record, 'descEntContrato')
        maskable = is_natural_person(_value(record, 'nifEntContrato'), name)
        hidden = maskable and config.privacy.hide_natural_persons
        found.append(Supplier(HIDDEN_SUPPLIER if hidden else name or NOT_STATED, hidden, maskable))
    return tuple(found)


def _folded_positions(text: str) -> tuple[str, list[int], list[int]]:
    folded: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for position, character in enumerate(text):
        plain = ' ' if character.isspace() else _fold_character(character)
        if not plain or (plain == ' ' and folded and folded[-1] == ' '):
            if ends:
                ends[-1] = position + 1
            continue
        for letter in plain:
            folded.append(letter)
            starts.append(position)
            ends.append(position + 1)
    return ''.join(folded), starts, ends


def _occurrences(folded: str, name: str) -> Iterator[tuple[int, int]]:
    words = _fold(name).split()
    if sum(character.isalnum() for word in words for character in word) < 3:
        return
    wanted = re.escape(' '.join(words))
    if len(words) == 1:
        wanted = f'{_WORD_START}{wanted}{_WORD_END}'
    for found in re.finditer(wanted, folded):
        yield found.span()


def remove_names(text: str, names: Sequence[str], marker: str = HIDDEN_NAME) -> str:
    if not names:
        return text
    folded, starts, ends = _folded_positions(text)
    spans = sorted(
        (starts[first], ends[last - 1]) for name in names for first, last in _occurrences(folded, name)
    )
    pieces: list[str] = []
    done = 0
    for start, end in spans:
        if start >= done:
            pieces += [text[done:start], marker]
        done = max(done, end)
    return ''.join(pieces) + text[done:]


def object_text(contract: Contract, suppliers: Sequence[Supplier], marker: str = HIDDEN_NAME) -> str:
    hidden = [
        _value(record, 'descEntContrato')
        for record, supplier in zip(contract.suppliers or [], suppliers)
        if supplier.hidden
    ]
    return remove_names(contract.object or '', hidden, marker)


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
