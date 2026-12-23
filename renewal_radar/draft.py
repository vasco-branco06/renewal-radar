from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from renewal_radar.config import Config, Filters, is_works, load_do_not_contact, normalise_nif
from renewal_radar.report import write_atomically
from renewal_radar.rules import (
    FRAMEWORK_NOTE,
    NOT_STATED,
    Listing,
    build_listing,
    has_status,
    is_closed,
    object_text,
    suppliers_of,
)
from renewal_radar.store import Contract, RadarError, contract_by_id

_MONTHS = (
    'janeiro',
    'fevereiro',
    'março',
    'abril',
    'maio',
    'junho',
    'julho',
    'agosto',
    'setembro',
    'outubro',
    'novembro',
    'dezembro',
)
_HIDDEN_NAME = '[nome ocultado]'
_NIF = re.compile(r'[0-9]{9}')
_ATOM = r'[^\s@.<>()\[\],;:"\\|]+'
_ADDRESS = re.compile(rf'[^\s@<>()\[\],;:"\\|]+@{_ATOM}(?:\.{_ATOM})+')


@dataclass(frozen=True)
class DraftRequest:
    contract_id: str
    as_of: date
    recipient: str | None = None
    out: Path | None = None
    force: bool = False


@dataclass(frozen=True)
class Draft:
    path: Path
    warnings: tuple[str, ...]


def portuguese_date(day: date) -> str:
    return f'{day.day} de {_MONTHS[day.month - 1]} de {day.year}'


def _one_line(text: str) -> str:
    return ' '.join(''.join(letter if letter.isprintable() else ' ' for letter in text).split())


def _joined(names: Sequence[str]) -> str:
    if len(names) < 2:
        return ''.join(names)
    return f'{", ".join(names[:-1])} e {names[-1]}'


def _require_sender(config: Config) -> None:
    missing = [key for key in ('name', 'company', 'email') if not _one_line(getattr(config.sender, key))]
    if missing:
        raise RadarError(f'set {", ".join(missing)} under [sender] in the settings file before writing a draft')


def _require_address(address: str | None) -> None:
    if address is None:
        return
    if not address.isprintable() or not _ADDRESS.fullmatch(address):
        raise RadarError(f'--to needs one plain e-mail address, not {address!r}')


def _require_allowed(contract: Contract, config: Config) -> None:
    blocked = load_do_not_contact(config)
    if config.draft.do_not_contact is None:
        return
    nifs = [normalise_nif(str(buyer.get('nifEntContrato') or '')) for buyer in contract.buyers or []]
    listed = sorted(set(nifs) & blocked)
    if listed:
        raise RadarError(f'entity NIF {", ".join(listed)} is on the do-not-contact list; no draft written')
    if not nifs or not all(_NIF.fullmatch(nif) for nif in nifs):
        raise RadarError(
            f'contract {contract.id} has a contracting entity without a usable NIF, '
            'so the do-not-contact list cannot be checked; no draft written'
        )


def _listing(contract: Contract, config: Config) -> Listing:
    listing = build_listing(contract, config)
    if listing is None:
        raise RadarError(f'contract {contract.id} has no estimated end (signing date or deadline is missing)')
    return listing


def _entity_names(listing: Listing) -> list[str]:
    names = [name for name in map(_one_line, listing.entities) if name]
    if not names:
        raise RadarError(f'contract {listing.contract_id} names no contracting entity')
    return names


def _supplier_names(contract: Contract, config: Config) -> list[str]:
    return [
        _one_line(supplier.shown)
        for supplier in suppliers_of(contract, config)
        if not supplier.hidden and supplier.shown != NOT_STATED
    ]


def draft_text(listing: Listing, contract: Contract, config: Config, recipient: str | None) -> str:
    entities = _entity_names(listing)
    suppliers = _supplier_names(contract, config)
    end = portuguese_date(listing.estimated_end)
    sender = config.sender
    subject = object_text(contract, suppliers_of(contract, config), _HIDDEN_NAME)
    lines = [
        f'Para: {recipient or "[por preencher]"}',
        f'Assunto: Contrato com fim estimado em {end}',
        '',
        'Exmos. Senhores,',
        '',
        'Ao consultar os dados públicos do Portal BASE, identificámos o seguinte contrato:',
        '',
        f'{"Entidades adjudicantes" if len(entities) > 1 else "Entidade adjudicante"}: {_joined(entities)}',
        f'Objeto: {_one_line(subject) or "não indicado"}',
    ]
    if suppliers:
        lines.append(f'{"Adjudicatários" if len(suppliers) > 1 else "Adjudicatário"}: {_joined(suppliers)}')
    lines += [
        f'Fim estimado: {end}',
        f'Ligação: {listing.link}',
        '',
        'A data de fim é uma estimativa nossa, calculada a partir da data de celebração e do prazo de execução '
        'publicados, pelo que a data efetiva pode ser diferente.',
        '',
        'Caso venham a necessitar novamente de bens ou serviços deste tipo, teremos todo o gosto em apresentar '
        'a nossa empresa e em saber como poderemos ser consultados.',
        '',
        'Com os melhores cumprimentos,',
        '',
        _one_line(sender.name),
        _one_line(sender.company),
        _one_line(sender.email),
    ]
    if _one_line(sender.phone):
        lines.append(f'Telefone: {_one_line(sender.phone)}')
    lines += [
        '',
        'Se preferirem não voltar a ser contactados por nós, basta responderem a esta mensagem a indicá-lo.',
        '',
    ]
    return '\n'.join(lines)


def _warnings(listing: Listing, contract: Contract, as_of: date) -> tuple[str, ...]:
    found: list[str] = []
    if is_closed(contract):
        found.append(f'contract {contract.id} is already closed')
    if listing.estimated_end < as_of:
        found.append(f'the estimated end {listing.estimated_end.isoformat()} is before {as_of.isoformat()}')
    if listing.framework:
        found.append(f'contract {contract.id}: {FRAMEWORK_NOTE}')
    if any(map(is_works, contract.types or [])):
        found.append(f'contract {contract.id} is a public works contract')
    if has_status(contract, Filters.excluded_statuses):
        found.append(f'contract {contract.id} has the status {_one_line(contract.status or "")}')
    found.append(f'confirm the contracting entity on the contract page before contacting it: {listing.link}')
    return tuple(found)


def _default_path(identifier: str) -> Path:
    return Path('drafts') / f'draft-{re.sub(r"[^0-9A-Za-z_-]", "_", identifier)}.txt'


def write_draft(connection: sqlite3.Connection, config: Config, request: DraftRequest) -> Draft:
    _require_sender(config)
    _require_address(request.recipient)
    contract = contract_by_id(connection, request.contract_id)
    if contract is None:
        raise RadarError(f'contract {request.contract_id} is not in the database')
    _require_allowed(contract, config)
    listing = _listing(contract, config)
    text = draft_text(listing, contract, config, request.recipient)
    path = request.out or _default_path(contract.id)
    if path.exists() and not request.force:
        raise RadarError(f'{path} already exists; use --force to replace it')
    write_atomically(path, text)
    return Draft(path, _warnings(listing, contract, request.as_of))
