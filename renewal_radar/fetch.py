from __future__ import annotations

import http.client
import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urljoin, urlsplit

from renewal_radar.store import RadarError, YearCount, YearFiles, load_years

DEFAULT_API_URL = 'https://dados.gov.pt/api/1/datasets'
CONTRACTS_SLUG = 'contratos-publicos-portal-base-impic-contratos-de-2012-a-2026'
MODIFICATIONS_SLUG = 'contratos-publicos-portal-base-impic-modificacoes-contratuais-de-2012-a-2026'
USER_AGENT = 'renewal-radar'
CHUNK_SIZE = 1 << 20
YEARS_BACK = 4

Result = TypeVar('Result')


@dataclass(frozen=True)
class Network:
    timeout: float = 60.0
    retries: int = 4
    retry_wait: float = 5.0


class _Incomplete(Exception):
    pass


def _require_web_address(url: str) -> None:
    if urlsplit(url).scheme.lower() not in ('http', 'https'):
        raise RadarError(f'only http and https addresses are allowed, not {url}')


class _WebRedirects(urllib.request.HTTPRedirectHandler):
    def http_error_302(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        target = headers.get('location') or headers.get('uri')
        if target:
            _require_web_address(urljoin(req.full_url, target))
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _opener() -> urllib.request.OpenerDirector:
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.UnknownHandler(),
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        _WebRedirects(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


def _receive(url: str, network: Network, sink: Callable[[bytes], object]) -> None:
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with _opener().open(request, timeout=network.timeout) as response:
        declared = response.headers.get('Content-Length', '').strip()
        received = 0
        while chunk := response.read(CHUNK_SIZE):
            received += len(chunk)
            sink(chunk)
    if declared.isdigit() and received < int(declared):
        raise _Incomplete(f'received {received} of {declared} bytes')


def _with_retries(url: str, network: Network, attempt: Callable[[], Result]) -> Result:
    _require_web_address(url)
    for remaining in range(network.retries, -1, -1):
        try:
            return attempt()
        except urllib.error.HTTPError as error:
            error.close()
            if error.code != 429 and error.code < 500:
                raise RadarError(f'{url} answered HTTP {error.code}') from error
            reason = f'HTTP {error.code}'
        except (http.client.InvalidURL, ValueError) as error:
            raise RadarError(f'invalid address {url}: {error}') from error
        except (OSError, http.client.HTTPException, _Incomplete) as error:
            reason = str(error) or type(error).__name__
        if remaining:
            time.sleep(network.retry_wait)
    raise RadarError(f'could not download {url} after {network.retries + 1} attempts: {reason}')


def _read(url: str, network: Network) -> bytes:
    def attempt() -> bytes:
        parts: list[bytes] = []
        _receive(url, network, parts.append)
        return b''.join(parts)

    return _with_retries(url, network, attempt)


def _download(url: str, target: Path, network: Network) -> None:
    def attempt() -> None:
        with target.open('wb') as handle:

            def write(chunk: bytes) -> None:
                try:
                    handle.write(chunk)
                except OSError as error:
                    raise RadarError(f'cannot write the temporary file {target.name}: {error}') from error

            _receive(url, network, write)

    _with_retries(url, network, attempt)


def _resources(api_url: str, slug: str, network: Network) -> dict[str, str]:
    url = f'{api_url.rstrip("/")}/{slug}/'
    body = _read(url, network)
    try:
        listed = json.loads(body.decode('utf-8-sig'))['resources']
        found: dict[str, str] = {}
        for resource in listed:
            title = resource.get('title')
            address = resource.get('latest') or resource.get('url')
            if isinstance(title, str) and isinstance(address, str):
                found.setdefault(title.strip().casefold(), address)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise RadarError(f'unexpected answer from {url}: no list of resources') from error
    return found


def _names(year: int) -> tuple[str, str]:
    return f'contratos{year}.zip', f'modcontrats{year}.json'


def _select_years(
    requested: Sequence[int] | None, contracts: dict[str, Any], modifications: dict[str, Any], place: str
) -> list[int]:
    if requested:
        years = sorted(set(requested))
    else:
        current = date.today().year
        years = list(range(current - YEARS_BACK, current + 1))
        name, changes = _names(current)
        if name not in contracts or changes not in modifications:
            print(f'warning: {current} is not published yet, going on without it', file=sys.stderr)
            years.remove(current)
    _require_files(years, contracts, modifications, place)
    return years


def _require_files(years: Sequence[int], contracts: dict[str, Any], modifications: dict[str, Any], place: str) -> None:
    missing = [
        name
        for year in years
        for name, available in zip(_names(year), (contracts, modifications))
        if name not in available
    ]
    if missing:
        raise RadarError(f'missing {", ".join(missing)} in {place}; nothing was loaded')


def _folder_sources(folder: Path, requested: Sequence[int] | None) -> list[YearFiles]:
    if not folder.is_dir():
        raise RadarError(f'folder {folder} not found')
    files = {path.name.casefold(): path for path in sorted(folder.iterdir()) if path.is_file()}
    if requested:
        years = sorted(set(requested))
    else:
        years = sorted(
            int(name[9:-4])
            for name in files
            if name.startswith('contratos') and name.endswith('.zip') and name[9:-4].isdecimal()
        )
    if not years:
        raise RadarError(f'no contratosYYYY.zip file in {folder}')
    _require_files(years, files, files, str(folder))
    return [YearFiles(year, *(files[name] for name in _names(year))) for year in years]


def _downloaded_sources(
    folder: Path, api_url: str, requested: Sequence[int] | None, network: Network
) -> list[YearFiles]:
    contracts = _resources(api_url, CONTRACTS_SLUG, network)
    modifications = _resources(api_url, MODIFICATIONS_SLUG, network)
    sources: list[YearFiles] = []
    for year in _select_years(requested, contracts, modifications, 'the published datasets'):
        name, changes = _names(year)
        files = YearFiles(year, folder / name, folder / changes)
        print(f'Downloading {name} and {changes}', flush=True)
        _download(contracts[name], files.contracts, network)
        _download(modifications[changes], files.modifications, network)
        sources.append(files)
    return sources


def fetch(
    database: Path,
    from_dir: Path | None = None,
    years: Sequence[int] | None = None,
    api_url: str = DEFAULT_API_URL,
    network: Network = Network(),
) -> Iterator[YearCount]:
    if from_dir is not None:
        yield from load_years(database, _folder_sources(from_dir, years))
        return
    database.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.renewal-radar-download-', dir=database.parent) as temporary:
        yield from load_years(database, _downloaded_sources(Path(temporary), api_url, years, network))
