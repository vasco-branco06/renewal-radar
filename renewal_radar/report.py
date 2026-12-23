from __future__ import annotations

import csv
import html
import io
import os
import secrets
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from renewal_radar.rules import (
    CSV_COLUMNS,
    FRAMEWORK_NOTE,
    HIDDEN_SUPPLIER,
    NOT_STATED,
    Listing,
    week_of,
)
from renewal_radar.store import RadarError

_FORMULA_STARTS = ('=', '+', '-', '@')
_CONTROL_STARTS = ('\t', '\r')

_HEADINGS = (
    'Contracting entity',
    'Object',
    'Current supplier',
    'Price at signing',
    'Signed',
    'Deadline',
    'Estimated end',
    'Action window',
    'Date confidence',
    'Why it is listed',
    'Portal BASE',
)

_STYLE = """
:root { color-scheme: light dark; --back: #ffffff; --text: #1b1d21; --muted: #5a606b; --line: #d8dbe0;
  --band: #f3f4f6; --link: #0b57b7; }
@media (prefers-color-scheme: dark) {
  :root { --back: #14161a; --text: #e7e9ec; --muted: #a3aab5; --line: #343942; --band: #1d2026;
    --link: #8ab8ff; }
}
body { margin: 0; padding: 1rem; background: var(--back); color: var(--text);
  font: 15px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
h1 { font-size: 1.4rem; margin: 0 0 .25rem; }
.summary { font-weight: 600; }
.legend { color: var(--muted); max-width: 60rem; padding-left: 1.2rem; }
table { border-collapse: collapse; width: 100%; font-size: .87rem; }
th, td { border-bottom: 1px solid var(--line); padding: .5rem; text-align: left; vertical-align: top;
  overflow-wrap: break-word; }
th { background: var(--band); }
td:nth-child(2) { min-width: 14rem; }
td:nth-child(10) { min-width: 14rem; color: var(--muted); }
td:nth-child(4), td:nth-child(5), td:nth-child(7), td:nth-child(8) { white-space: nowrap; }
a { color: var(--link); }
small { color: var(--muted); display: block; }
@media (max-width: 70rem) {
  thead { display: none; }
  table, tbody, tr, td { display: block; }
  tr { border: 1px solid var(--line); border-radius: .5rem; margin-bottom: .8rem; padding: .3rem .6rem; }
  td { border: 0; padding: .25rem 0; }
  td::before { display: block; color: var(--muted); font-size: .75rem; font-weight: 600; }
  td:nth-child(n) { min-width: 0; white-space: normal; }
}
"""


def write_atomically(path: Path, text: str, encoding: str = 'utf-8') -> None:
    temporary = path.parent / f'.renewal-radar-{secrets.token_hex(8)}.tmp'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with temporary.open('x', encoding=encoding, errors='replace', newline='') as handle:
                handle.write(text)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as error:
        raise RadarError(f'cannot write {path}: {error.strerror or error}') from None


def guard_formula(cell: str) -> str:
    if cell.startswith(_CONTROL_STARTS) or cell.lstrip().startswith(_FORMULA_STARTS):
        return "'" + cell
    return cell


def csv_text(listings: Sequence[Listing]) -> str:
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer, delimiter=';', quoting=csv.QUOTE_ALL)
    writer.writerow(CSV_COLUMNS)
    for listing in listings:
        columns = listing.columns()
        writer.writerow(guard_formula(columns[name]) for name in CSV_COLUMNS)
    return buffer.getvalue()


def _escape(text: str) -> str:
    return html.escape(text, quote=True)


def _portuguese(text: str) -> str:
    if text in (HIDDEN_SUPPLIER, NOT_STATED):
        return _escape(text)
    return f'<span lang="pt">{_escape(text)}</span>'


def _entities(listing: Listing) -> str:
    names = ' | '.join(map(_portuguese, listing.entities)) or NOT_STATED
    nifs = f'<small>NIF {_escape(listing.entity_nif)}</small>' if listing.entity_nif else ''
    return names + nifs


def _price(listing: Listing) -> str:
    return NOT_STATED if listing.price is None else f'{listing.price:,.2f} EUR'


def _window(listing: Listing) -> str:
    if listing.window_opens is None or listing.window_closes is None:
        return NOT_STATED
    return f'{listing.window_opens.isoformat()} to {listing.window_closes.isoformat()}'


def _cells(listing: Listing) -> tuple[str, ...]:
    return (
        _entities(listing),
        _portuguese(listing.object) if listing.object else NOT_STATED,
        ' | '.join(map(_portuguese, listing.suppliers)) or NOT_STATED,
        _price(listing),
        listing.signing_date.isoformat(),
        f'{listing.deadline_days} days',
        f'{listing.estimated_end.isoformat()}<small>estimate</small>',
        _window(listing),
        listing.date_confidence,
        _escape(listing.reasons),
        f'<a href="{_escape(listing.link)}">{_escape(listing.contract_id)}</a>',
    )


def _row(listing: Listing) -> str:
    return '<tr>' + ''.join(f'<td>{cell}</td>' for cell in _cells(listing)) + '</tr>'


def _phone_labels() -> str:
    return '\n'.join(
        f'@media (max-width: 70rem) {{ td:nth-child({number})::before {{ content: "{heading}"; }} }}'
        for number, heading in enumerate(_HEADINGS, 1)
    )


def _summary(count: int, as_of: date, all_open: bool) -> str:
    monday, sunday = week_of(as_of)
    noun = 'contract' if count == 1 else 'contracts'
    scope = 'with an action window open on the as-of date' if all_open else 'with an action window opening this week'
    return f'As of {as_of.isoformat()}, week {monday.isoformat()} to {sunday.isoformat()}: {count} {noun} {scope}.'


def html_text(listings: Sequence[Listing], as_of: date, all_open: bool) -> str:
    title = 'Contracts inside their action window' if all_open else 'Contracts to act on this week'
    headings = ''.join(f'<th scope="col">{heading}</th>' for heading in _HEADINGS)
    lines = [
        '<!DOCTYPE html>',
        '<html lang="en">',
        '<head>',
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<title>Renewal radar {as_of.isoformat()}</title>',
        f'<style>{_STYLE}{_phone_labels()}</style>',
        '</head>',
        '<body>',
        f'<h1>{title}</h1>',
        f'<p class="summary">{_summary(len(listings), as_of, all_open)}</p>',
        '<ul class="legend">',
        '<li>End dates are estimates: signing date plus execution deadline. Check them before you act.</li>',
        "<li>The day counts of the action windows are this tool's choice, not law.</li>",
        f'<li>{FRAMEWORK_NOTE}.</li>',
        '<li>Date confidence is low when a modification made the deadline shorter than the original one.</li>',
        '<li>Source: public Portal BASE data, which arrives with a delay.</li>',
        '</ul>',
        '<table>',
        f'<thead><tr>{headings}</tr></thead>',
        '<tbody>',
        *map(_row, listings),
        '</tbody>',
        '</table>',
        '</body>',
        '</html>',
        '',
    ]
    return '\n'.join(lines)


def write_report(listings: Sequence[Listing], as_of: date, all_open: bool, folder: Path) -> tuple[Path, Path]:
    stem = f'report-{as_of.isoformat()}' + ('-all-open' if all_open else '')
    page, table = folder / f'{stem}.html', folder / f'{stem}.csv'
    write_atomically(page, html_text(listings, as_of, all_open))
    write_atomically(table, csv_text(listings), 'utf-8-sig')
    return page, table
