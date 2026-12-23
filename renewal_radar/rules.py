from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache

from renewal_radar.config import Config, Window, normalise_nif
from renewal_radar.store import Contract, Record, iter_candidates

HIDDEN_SUPPLIER = 'natural person (hidden)'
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

_WORD_START = r'(?<![^\W_])'
_WORD_END = r'(?![^\W_])'
_DISTINCTIVE = frozenset(
    'associacao associacio associacion asociacion asociacio association associazione associatie biedriba fundacao '
    'fundacio fundacion fundazioa foundation fondation fondazione stichting stiftung verein vereniging cooperativa '
    'cooperative consorcio consorci consortium consorzio gesellschaft aktiengesellschaft sociedade sociedad societe '
    'societa society spolka społka lda limitada unipessoal unipersonal unipersonale gmbh ggmbh mbh llc llp ltd ltda '
    'limited inc incorporated corp corporation plc srl sarl sro pty sgps crl eireli epe spzoo spk doo kft aps sasu '
    'eurl aisbl asbl ivzw vzw bvba cvba sprl sccl scrl scarl oyj pllc eeig kgaa eood nyrt slne sapi scoop srls jsa '
    'ehf ets gbr ohg vof pte pvt sau slu slp sll'.split()
)
_ALSO_INITIALS = frozenset('sau slu slp sll'.split())
_NAMES_WHEN_CAPITALISED = frozenset('epe aps doo'.split())
_PHRASES = frozenset(
    (first, second)
    for first, second in (
        phrase.split()
        for phrase in 'unlimited company,co lt,soc coop,sdad coop,snc di,sas di,sa nv,nv sa,sp zoo'.split(',')
    )
)
_AMBIGUOUS = frozenset(
    'sa sl bv nv ag ab as se lp sc spa kk ev ace uab sas slo sal kg oy ou ug dac aie asa cic scp sca scs snc scl'.split()
)
_CLASSIC = frozenset('sa sl bv nv sas slo sal spa'.split())
_NOT_IN_NAMES = frozenset('sl bv nv slo'.split())
_PAIRS = frozenset('lp sc kk ev kg spa'.split())
_NEEDS_MARKS = frozenset('sa se as ab ag ace ou spa sc ev kk'.split())
_LOOKS_LIKE_A_NAME = frozenset('sa se ag ab ace ou'.split())
_LEADING = frozenset('nv bv sas uab'.split())
_MIDDLE = frozenset('sl bv nv'.split())
_TRADE_WORDS = frozenset('centro comunicaciones ensayos ingenieria laboral servicios sistemas soluciones'.split())
_PARTNERS_FORM = re.compile(r'&.*,\s*P\.\s?C\.?$')
_WORD = re.compile(r'[^\W_]+')
_SEPARATOR_MARK = re.compile(r'[,;/(\-–—]')
_BRANCH = re.compile(
    r'(?:[\s,\-–—]+(?:sucursal|suc\.)(?![^\W\d_]).*'
    r'|[\s,\-–—]+(?:portugal|espanha|españa|spain|france|frança|italia|itália|deutschland|germany))[\s.;]*$',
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
    total = sum(int(digit) * weight for digit, weight in zip(nif, range(9, 1, -1)))
    check = 11 - total % 11
    return int(nif[8]) == (0 if check >= 10 else check)


@dataclass(frozen=True)
class _Token:
    pieces: tuple[str, ...]
    start: int
    end: int
    spaced: bool = False
    separated: bool = False
    follower: str = ''
    stopped: bool = False

    @property
    def closing(self) -> bool:
        return not self.follower or _SEPARATOR_MARK.match(self.follower) is not None

    @property
    def raw(self) -> str:
        return ''.join(self.pieces)

    @property
    def text(self) -> str:
        return _fold(self.raw)

    @property
    def dotted(self) -> bool:
        return len(self.pieces) > 1

    @property
    def initials(self) -> bool:
        return self.dotted and self.spaced and all(len(piece) == 1 for piece in self.pieces)


def _continues(token: _Token, gap: str, word: str, dot_follows: bool) -> bool:
    previous, mark = token.pieces[-1], gap.strip()
    if len(token.pieces[0]) > 2 or len(previous) > 2:
        return False
    complete = len(token.pieces) > 2 and any(map(str.isspace, gap))
    if complete and (not token.spaced or word in ('a', 'e', 'y')):
        return False
    if mark == '.':
        if gap == '.':
            return len(word) <= 2 or word.casefold() == 'coop'
        return len(word) == 1 and word not in ('e', 'y')
    if len(previous) != 1 or len(word) != 1:
        return False
    return mark == '/' or (not mark and token.dotted and dot_follows)


def _tokens(name: str) -> list[_Token]:
    found: list[_Token] = []
    for match in _WORD.finditer(name):
        word, start, end = match[0], match.start(), match.end()
        if found:
            last = found[-1]
            gap = name[last.end : start]
            if _continues(last, gap, word, name.startswith('.', end)):
                spaced = last.spaced or any(map(str.isspace, gap))
                found[-1] = replace(last, pieces=(*last.pieces, word), end=end, spaced=spaced)
                continue
        found.append(_Token((word,), start, end))
    for position, token in enumerate(found):
        before = name[found[position - 1].end : token.start] if position else ''
        after = name[token.end :].lstrip('. ')
        separated = _SEPARATOR_MARK.search(before) is not None
        stopped = name.startswith('.', token.end)
        found[position] = replace(token, separated=separated, follower=after[:1], stopped=stopped)
    return found


def _reads_as_initials(token: _Token, last: bool, given: bool) -> bool:
    if not token.initials:
        return False
    if not token.separated:
        return True
    if token.text in _ALSO_INITIALS:
        return not token.closing or (given and not last)
    return given and not token.closing


def _reads_as_name(token: _Token) -> bool:
    form = token.text
    if len(form) < 6 and form != 'sarl' and form != token.raw.casefold():
        return True
    return form in _NAMES_WHEN_CAPITALISED and not token.dotted and token.raw.istitle()


def _is_german_association(tokens: Sequence[_Token], position: int) -> bool:
    token = tokens[position]
    if token.pieces != ('E', 'V') or token.spaced or token.follower not in ('', '/', ','):
        return False
    listed = _GIVEN_NAMES | _SURNAMES
    return sum(len(word.raw) > 1 and word.text not in listed for word in tokens[:position]) >= 2


def _has_distinctive_form(name: str) -> bool:
    tokens = _tokens(name)
    given = any(token.text in _GIVEN_NAMES for token in tokens)
    for token in tokens:
        if token.text not in _DISTINCTIVE or _reads_as_name(token):
            continue
        if not _reads_as_initials(token, token is tokens[-1], given):
            return True
    if any((first.text, second.text) in _PHRASES for first, second in zip(tokens, tokens[1:])):
        return True
    return any(
        first.text == 's' and second.text == 'coop' and name.startswith('.', second.end)
        for first, second in zip(tokens, tokens[1:])
    )


def _is_classic(token: _Token) -> bool:
    return token.text in _CLASSIC and (token.dotted or token.text != 'spa')


def _looks_personal(tokens: Sequence[_Token], position: int, words: frozenset[str]) -> bool:
    token, form = tokens[position], tokens[position].text
    previous = tokens[position - 1] if position else None
    if form != token.raw.casefold() and form != 'ou':
        return True
    if not token.dotted and token.raw.istitle() and form in _LOOKS_LIKE_A_NAME:
        return True
    if previous and not token.separated and previous.text in _PARTICLES:
        return True
    initial = previous is not None and len(previous.raw) == 1 and previous.text != 'y'
    if form in _PAIRS and (initial or words & (_GIVEN_NAMES | _SURNAMES)):
        return True
    complete = token.stopped or position == len(tokens) - 1
    return token.initials and not (_is_classic(token) and token.closing and complete)


def _closing_form_counts(tokens: Sequence[_Token], token: _Token, words: frozenset[str]) -> bool:
    if not words & _GIVEN_NAMES:
        return True
    if not _is_classic(token):
        return False
    if token.dotted or token.separated or token.text in _NOT_IN_NAMES:
        return True
    return tokens[0].text not in _GIVEN_NAMES


def _earlier_form_counts(tokens: Sequence[_Token], position: int, words: frozenset[str]) -> bool:
    token = tokens[position]
    if words & _GIVEN_NAMES:
        return False
    if token.dotted and _is_classic(token):
        return True
    if words & _SURNAMES:
        return False
    if token.separated:
        return True
    if not position:
        return token.text in _LEADING and token.raw.isupper()
    if token.text not in _MIDDLE or not (token.raw.isupper() or token.raw == 'Sl'):
        return False
    return len(tokens) - position > 2 or bool(words & _TRADE_WORDS)


def _counts_as_form(tokens: Sequence[_Token], position: int, words: frozenset[str]) -> bool:
    token = tokens[position]
    if _is_german_association(tokens, position):
        return True
    marked = token.separated or (token.dotted and not token.spaced)
    if not marked and (token.initials or token.text in _NEEDS_MARKS):
        return False
    if token.text not in _AMBIGUOUS or len(tokens) == 1 or _looks_personal(tokens, position, words):
        return False
    if token.closing:
        return _closing_form_counts(tokens, token, words)
    return _earlier_form_counts(tokens, position, words)


@lru_cache(maxsize=65536)
def has_company_form(name: str) -> bool:
    name = unicodedata.normalize('NFC', ' '.join(name.split()))
    if _has_distinctive_form(name):
        return True
    core = _BRANCH.sub('', re.sub(r'\([^()]*\)?', ';', name))
    tokens = _tokens(core)
    words = frozenset(token.text for token in tokens)
    if any(_counts_as_form(tokens, position, words) for position in range(len(tokens))):
        return True
    return _PARTNERS_FORM.search(core) is not None


def is_organisation_nif(nif: str) -> bool:
    return nif.startswith(ORGANISATION_NIF_PREFIXES) and is_valid_nif(nif)


def is_natural_person(nif: str | None, name: str) -> bool:
    number = normalise_nif(nif or '')
    if number.startswith(('1', '2', '3', '45')):
        return True
    return not is_organisation_nif(number) and not has_company_form(name)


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
