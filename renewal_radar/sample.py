from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from renewal_radar.config import Config
from renewal_radar.report import write_atomically
from renewal_radar.rules import Listing, open_listings, week_listings
from renewal_radar.store import Contract, RadarError, contract_by_id


@dataclass(frozen=True)
class SampleRequest:
    size: int
    as_of: date
    seed: int
    out: Path


@dataclass(frozen=True)
class Sample:
    path: Path
    count: int
    population: int


def _population(connection: sqlite3.Connection, config: Config, as_of: date) -> list[Listing]:
    found = {
        listing.contract_id: listing
        for select in (week_listings, open_listings)
        for listing in select(connection, config, as_of)
        if not listing.has_maskable_supplier
    }
    return [found[identifier] for identifier in sorted(found)]


def _source_fields(contract: Contract) -> dict[str, Any]:
    return {
        'idcontrato': contract.id,
        'tipoContrato': contract.types,
        'tipoprocedimento': contract.procedure,
        'objectoContrato': contract.object,
        'descContrato': contract.description,
        'adjudicante': contract.buyers,
        'adjudicatarios': contract.suppliers,
        'CPV': contract.cpvs,
        'precoContratual': contract.price,
        'dataCelebracaoContrato': contract.signed,
        'dataPublicacao': contract.published,
        'prazoExecucao': contract.deadline_days,
        'dataFechoContrato': contract.closed_on,
        'tipoFimContrato': contract.end_type,
        'estadoContrato': contract.status,
        'numAcordoQuadro': contract.framework_no,
    }


def _encoded(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _section(listing: Listing, contract: Contract) -> list[str]:
    lines = [f'## Contract {contract.id}', '', listing.link, '']
    lines += [f'- [ ] {name}: {_encoded(value)}' for name, value in _source_fields(contract).items()]
    changes = sorted(_encoded(change.source) for change in contract.modifications)
    lines += [f'- [ ] modification: {change}' for change in changes] or ['- [ ] modification: none']
    calculated = ('deadline_days', 'estimated_end', 'window_opens', 'window_closes', 'date_confidence',
                  'framework_agreement', 'reasons')
    columns = listing.columns()
    lines += ['', 'Calculated by renewal-radar (not source data):', '']
    lines += [f'- {name}: {columns[name]}' for name in calculated]
    return lines + ['']


def write_sample(connection: sqlite3.Connection, config: Config, request: SampleRequest) -> Sample:
    population = _population(connection, config, request.as_of)
    count = min(request.size, len(population))
    chosen = random.Random(request.seed).sample(population, count)
    lines = [
        f'# Sample of {count} contracts, as of {request.as_of.isoformat()}',
        '',
        'Compare every source value with the contract page on Portal BASE.',
        '',
    ]
    if count < request.size:
        lines += [f'Only {count} of the {request.size} requested contracts are available.', '']
    for listing in sorted(chosen, key=lambda item: item.contract_id):
        contract = contract_by_id(connection, listing.contract_id)
        if contract is None:
            raise RadarError(f'contract {listing.contract_id} disappeared from the database')
        lines += _section(listing, contract)
    write_atomically(request.out, '\n'.join(lines))
    return Sample(request.out, count, len(population))
