"""Manually install a reviewed commercial-catalog candidate.

No scraping, schedule, publishing, or client notifications occur. Operator must
provide an actual reviewed candidate JSON and a change note.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.commercial.catalog import CatalogError, DEFAULT_CATALOG, validate_catalog  # noqa: E402


def install(candidate: Path, catalog: Path, *, note: str, now: datetime | None = None) -> str:
    if not note.strip():
        raise ValueError("a non-empty change note is required")
    # Validate current snapshot too; never overwrite a corrupt or unreadable one.
    validate_catalog(json.loads(catalog.read_text(encoding="utf-8")))
    raw = candidate.read_bytes()
    new_data = validate_catalog(json.loads(raw.decode("utf-8")))
    digest = hashlib.sha256(raw).hexdigest()
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    history = catalog.parent / "commercial_catalog_history"
    history.mkdir(exist_ok=True)
    # Snapshot exact prior bytes and append log before replacing. Failure to stage
    # either artifact aborts publication; temp file replace is atomic on-volume.
    prior = catalog.read_bytes()
    prior_hash = hashlib.sha256(prior).hexdigest()
    snapshot = history / f"{stamp.replace(':', '-')}_{prior_hash[:12]}.json"
    if not snapshot.exists():
        snapshot.write_bytes(prior)
    log = history / "changes.jsonl"
    entry = {"at": stamp, "previous_sha256": prior_hash, "new_sha256": digest,
             "candidate": candidate.name, "note": note.strip(),
             "offers": len(new_data["offers"]), "observations": len(new_data["observations"])}
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary = catalog.with_name(catalog.name + ".tmp")
    try:
        with temporary.open("wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, catalog)
    finally:
        if temporary.exists():
            temporary.unlink()
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True, help="manually reviewed full catalog JSON")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--note", required=True, help="human-readable source/review summary")
    args = parser.parse_args()
    print(json.dumps({"installed_sha256": install(args.candidate, args.catalog, note=args.note)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
