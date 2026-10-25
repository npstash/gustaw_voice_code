"""The model downloader (SRS.md, REQ-077)."""
from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

import aiohttp

from voice_code_common import logs, tls

log = logs.get("downloader")
CHUNK = 1024 * 1024


class DownloadError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelFile:
    model: str
    url: str
    sha256: str | None = None

    @property
    def name(self) -> str:
        return Path(unquote(urlparse(self.url).path)).name


def files_of(models: dict, names: Iterable[str]) -> list[ModelFile]:
    out: list[ModelFile] = []
    for name in dict.fromkeys(names):
        for item in models[name]["files"]:
            out.append(ModelFile(name, item["url"], item.get("sha256")))
    return out


def path_of(folder: Path, model_file: ModelFile) -> Path:
    return Path(folder) / model_file.name


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


async def _remote_size(http: aiohttp.ClientSession, url: str) -> int | None:
    async with http.head(url, allow_redirects=True) as response:
        if response.status >= 400:
            raise DownloadError(f"{url}: the server answered {response.status}")
        length = response.headers.get("Content-Length")
        return int(length) if length and length.isdigit() else None


def _marker(target: Path) -> Path:
    """The marker of a complete download: it holds the size of the file in bytes."""
    return target.with_name(target.name + ".done")


def _mark(target: Path) -> None:
    _marker(target).write_text(str(target.stat().st_size), encoding="ascii")


def _marked(target: Path) -> bool:
    """True if a complete download made the file and the file did not change size since."""
    try:
        return target.is_file() and int(_marker(target).read_text(encoding="ascii")) == target.stat().st_size
    except (OSError, ValueError):
        return False


def _hash_ok(model_file: ModelFile, path: Path) -> bool:
    return model_file.sha256 is None or _sha256(path) == model_file.sha256.lower()


async def fetch(http: aiohttp.ClientSession, model_file: ModelFile, folder: Path) -> Path:
    """Make sure that one file is complete. Download it if necessary.

    A download goes to "<name>.download". The rename to "<name>" and the marker
    "<name>.done" follow only a complete download. If the server cannot give the size,
    the local file is used only with a correct marker (SRS.md, REQ-077).
    """
    target = path_of(folder, model_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        size = await _remote_size(http, model_file.url)
    except (aiohttp.ClientError, asyncio.TimeoutError, DownloadError) as exc:
        if _marked(target) and _hash_ok(model_file, target):
            log.warning("%s: the size could not be checked (%s); the completed download is used", target.name, exc)
            return target
        raise DownloadError(f"{target.name}: no completed download, and the size check failed: {exc}") from None
    if target.is_file() and (size is None or target.stat().st_size == size):
        if _hash_ok(model_file, target):
            if not _marked(target):
                _mark(target)
            log.debug("%s is present", target.name)
            return target
        log.warning("%s has a wrong SHA-256; download again", target.name)
    _marker(target).unlink(missing_ok=True)
    part = target.with_name(target.name + ".download")
    start = part.stat().st_size if part.is_file() else 0
    if size is not None and start > size:
        part.unlink()
        start = 0
    headers = {"Range": f"bytes={start}-"} if start else {}
    async with http.get(model_file.url, headers=headers, allow_redirects=True) as response:
        if response.status == 200:
            start = 0
        elif response.status != 206:
            raise DownloadError(f"{target.name}: the server answered {response.status}")
        total = size or (start + int(response.headers.get("Content-Length", "0")) or None)
        log.info("Download of %s starts%s", target.name,
                 f" at {start // CHUNK} MB" if start else "")
        done = start
        next_report = 10
        with part.open("ab" if start else "wb") as handle:
            async for block in response.content.iter_chunked(CHUNK):
                handle.write(block)
                done += len(block)
                if total:
                    percent = done * 100 // total
                    if percent >= next_report:
                        log.info("%s: %d%% (%d of %d MB)", target.name, percent, done // CHUNK, total // CHUNK)
                        next_report = (percent // 10 + 1) * 10
    if size is not None and part.stat().st_size != size:
        raise DownloadError(f"{target.name}: incomplete download ({part.stat().st_size} of {size} bytes)")
    if not _hash_ok(model_file, part):
        part.unlink()
        raise DownloadError(f"{target.name}: wrong SHA-256")
    part.replace(target)
    _mark(target)
    log.info("%s is complete", target.name)
    return target


async def fetch_all(files: list[ModelFile], folder: Path, attempts: int = 3) -> dict[ModelFile, Path]:
    """Make sure that all files are complete. Try each download up to ``attempts`` times."""
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=120)
    result: dict[ModelFile, Path] = {}
    connector = aiohttp.TCPConnector(ssl=tls.public_context())
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as http:
        for model_file in files:
            for attempt in range(1, attempts + 1):
                try:
                    result[model_file] = await fetch(http, model_file, folder)
                    break
                except (aiohttp.ClientError, asyncio.TimeoutError, DownloadError) as exc:
                    log.error("%s: download failed (attempt %d of %d): %s",
                              model_file.name, attempt, attempts, exc)
                    if attempt == attempts:
                        raise DownloadError(f"{model_file.name}: {exc}") from None
                    await asyncio.sleep(5 * attempt)
    return result
