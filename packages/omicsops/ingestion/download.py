"""Streaming download with resume + SHA-256 checksums (ticket 02).

Pure functions do the work; the CLI wrapper in omicsops.cli wires them to a
manifest. Idempotent: re-running verifies existing files and skips them.
"""
from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import requests

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RAW_DIR = REPO_ROOT / "data" / "raw"
DEFAULT_CHECKSUMS = REPO_ROOT / "datasets" / "manifests" / "checksums.csv"
FTP_BASE = "https://ftp.ncbi.nlm.nih.gov/geo/series"
CHUNK = 1 << 20  # 1 MiB
# GSE -> nnn directory bucket, e.g. GSE151530 -> GSE151nnn
_GSE_BUCKET = {  # verified supplement roots (ticket 01)
    "GSE151530": "GSE151nnn",
    "GSE189903": "GSE189nnn",
    "GSE326201": "GSE326nnn",
}
CHECKSUM_COLUMNS = ["accession", "file", "bytes", "sha256", "downloaded_at"]


@dataclass
class DownloadResult:
    accession: str
    file: str
    path: Path
    bytes: int
    sha256: str
    downloaded: bool  # False if skipped (already present + verified)


def file_url(accession: str, filename: str) -> str:
    bucket = _GSE_BUCKET.get(accession)
    if bucket is None:
        raise ValueError(f"no supplement bucket known for {accession}")
    return f"{FTP_BASE}/{bucket}/{accession}/suppl/{filename}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_resume(url: str, dest: Path) -> None:
    """Stream url -> dest, resuming a partial .part file via Range requests."""
    part = dest.with_suffix(dest.suffix + ".part")
    tmp = part
    have = tmp.stat().st_size if tmp.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    with requests.get(url, headers=headers, stream=True, timeout=120) as r:
        if have and r.status_code == 200:
            # server ignored Range; restart from scratch
            have = 0
            tmp = part
        r.raise_for_status()
        mode = "ab" if have and r.status_code == 206 else "wb"
        with tmp.open(mode) as fh:
            for chunk in r.iter_content(chunk_size=CHUNK):
                if chunk:
                    fh.write(chunk)
    shutil.move(str(tmp), str(dest))


def fetch_file(
    accession: str,
    filename: str,
    raw_dir: Path = DEFAULT_RAW_DIR,
    expected_sha256: str | None = None,
) -> DownloadResult:
    """Download one file idempotently. Skips + verifies if already present."""
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_dir / accession / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = file_url(accession, filename)

    if dest.exists():
        digest = sha256_file(dest)
        if expected_sha256 and digest != expected_sha256:
            raise ValueError(
                f"checksum mismatch for {dest}: expected {expected_sha256}, got {digest}"
            )
        return DownloadResult(accession, filename, dest, dest.stat().st_size, digest, False)

    _download_resume(url, dest)
    digest = sha256_file(dest)
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(
            f"checksum mismatch for {dest}: expected {expected_sha256}, got {digest}"
        )
    return DownloadResult(accession, filename, dest, dest.stat().st_size, digest, True)


def update_checksums(
    results: list[DownloadResult], csv_path: Path = DEFAULT_CHECKSUMS
) -> pd.DataFrame:
    """Upsert results into checksums.csv keyed by (accession, file). Idempotent."""
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    if csv_path.exists():
        existing = pd.read_csv(csv_path, dtype=str)
    else:
        existing = pd.DataFrame(columns=CHECKSUM_COLUMNS)

    now = datetime.now(UTC).isoformat()
    new_rows = [
        {
            "accession": r.accession,
            "file": r.file,
            "bytes": r.bytes,
            "sha256": r.sha256,
            "downloaded_at": now,
        }
        for r in results
    ]
    new = pd.DataFrame(new_rows, columns=CHECKSUM_COLUMNS)
    combined = pd.concat([existing, new], ignore_index=True)
    combined = (
        combined.drop_duplicates(subset=["accession", "file"], keep="last")
        .sort_values(["accession", "file"])
        .reset_index(drop=True)
    )
    combined.to_csv(csv_path, index=False)
    return combined


def verify_checksums(
    raw_dir: Path = DEFAULT_RAW_DIR,
    csv_path: Path = DEFAULT_CHECKSUMS,
) -> pd.DataFrame:
    """Re-hash every checksummed file. Returns rows; raises on any mismatch."""
    df = pd.read_csv(csv_path, dtype=str)
    problems: list[str] = []
    for _, row in df.iterrows():
        path = Path(raw_dir) / row["accession"] / row["file"]
        if not path.exists():
            problems.append(f"missing: {path}")
            continue
        digest = sha256_file(path)
        if digest != row["sha256"]:
            problems.append(f"mismatch: {path} expected {row['sha256']} got {digest}")
    if problems:
        raise ValueError("checksum verification failed:\n" + "\n".join(problems))
    return df