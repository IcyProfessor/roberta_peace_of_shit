# -*- coding: utf-8 -*-
r"""Commercial source parser, candidate builder, and source audit (TZ §7.1–7.4).

Fetches available public pages (no checkout, no login, no form submission),
extracts tariff/price observations with SHA-256 content hashes and locators.
Unknown scope blocks automatic maximum-price resolution and publication. Writes:
  - reports/commercial/raw_captures_manifest.json
  - reports/commercial/candidate_catalog.json (schema-validated via validate_catalog)
  - reports/commercial/parsed_cards.json and terms_evidence.json
  - reports/commercial/catalog_diff.json and source_audit.md
  - reports/commercial/captures/<sha256>.html (exact source bytes)

Manual operator command:
  .\.venv\Scripts\python.exe -X utf8 scripts/sync_commercial_catalog.py
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.commercial.catalog import DEFAULT_CATALOG, load_catalog, validate_catalog  # noqa: E402
from scripts.commercial_source_parser import (  # noqa: E402
    as_observation,
    intl_cards,
    parse_ru_cards,
    parse_terms,
)

PUBLIC_URLS = [
    ("PW_EDPALM_MAIN", "https://www.edpalm-school.online/", "INTL"),
    ("PW_HSS_MAIN", "https://hss.center/", "RU"),
    ("PW_HSS_GRADUATES", "https://hss.center/graduates", "RU"),
    ("PW_HSS_PERSONAL", "https://hss.center/personal", "RU"),
    ("PW_HSS_DIGITAL", "https://hss.center/digital-school", "RU"),
    ("PW_HSS_ATTESTATION", "https://hss.center/online-attestation", "RU"),
    ("PW_HSS_CORRESPONDENCE", "https://hss.center/correspondence", "RU"),
]

RUB_PRICE_RE = re.compile(r"(?:от\s*)?(\d{2,3}(?:[\s\u00a0]\d{3})+|\d{4,6})\s*(?:₽|руб(?:лей|\.|)?)", re.I)
USD_PRICE_RE = re.compile(r"(?:от\s*)?\$\s*(\d{2,3}(?:[\s,\u00a0]\d{3})*|\d{3,5})(?:\.\d{2})?", re.I)


def fetch_url(url: str, timeout: int = 20) -> dict:
    req = Request(url, headers={"User-Agent": "EdPalm-commercial-audit/2.1"})
    failures = []
    for attempt in range(3):
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read(25_000_001)
                if len(raw) > 25_000_000:
                    raise ValueError("public HTML exceeds 25 MB; truncated captures are rejected")
                html = raw.decode("utf-8", errors="replace")
                sha = hashlib.sha256(raw).hexdigest()
                return {"status": resp.status, "bytes": len(raw), "sha256": sha, "html": html,
                        "raw": raw, "error": None, "attempt_errors": failures}
        except Exception as exc:
            failures.append(f"{type(exc).__name__}: {exc}")
            # Do not retry permanent HTTP errors or an oversized response.
            if isinstance(exc, ValueError) or (getattr(exc, "code", 500) < 500):
                break
    return {"status": None, "bytes": 0, "sha256": None, "html": "", "raw": b"",
            "error": failures[-1], "attempt_errors": failures}


def atomic_json(path: Path, data: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def catalog_diff(previous: dict, candidate: dict) -> dict:
    """Record changes to reviewable commercial data, excluding capture timestamps."""
    def semantic(value):
        if isinstance(value, dict):
            return {key: semantic(child) for key, child in value.items()
                    if key not in ("captured_at", "checked_at", "content_hash")}
        if isinstance(value, list):
            return [semantic(child) for child in value]
        return value

    result = {}
    for collection in ("offers", "promotions", "payment_plans", "matcapital_policies", "observations"):
        key = "observation_id" if collection == "observations" else "id"
        old = {row[key]: row for row in previous[collection]}
        new = {row[key]: row for row in candidate[collection]}
        result[collection] = {"added": sorted(new.keys() - old.keys()),
                              "removed": sorted(old.keys() - new.keys()),
                              "changed": sorted(k for k in old.keys() & new.keys() if semantic(old[k]) != semantic(new[k])),
                              "recaptured": sorted(k for k in old.keys() & new.keys()
                                                   if old[k] != new[k] and semantic(old[k]) == semantic(new[k]))}
    return result


def build_test_fixture_catalog(base_catalog: dict, now_iso: str) -> dict:
    """Create an isolated synthetic test catalog for verifying positive price flows.

    Explicitly marked as synthetic test fixture; never installed as DEFAULT_CATALOG.
    """
    fixture = deepcopy(base_catalog)
    checked = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    revalidate = (checked + timedelta(hours=24)).isoformat().replace("+00:00", "Z")
    expires = (checked + timedelta(days=7)).isoformat().replace("+00:00", "Z")
    fixture["purpose"] = "SYNTHETIC_TEST_FIXTURE_ONLY_NEVER_USE_FOR_REAL_CUSTOMERS"
    fixture["catalog_status"] = "configured_live_catalog"
    fixture["runtime_ready_for_price_quotes"] = True
    fixture["runtime_configuration"]["price_publication_enabled"] = True
    fixture["runtime_configuration"]["approved_price_source_ids"] = ["SYNTHETIC_APPROVED_FIXTURE"]
    fixture["runtime_configuration"]["freshness_max_age_hours"] = 24

    def make_offer(oid: str, grade: int, tariff: str, amount: int, market: str = "RU",
                   currency: str = "RUB", year: str = "2026/2027"):
        gia_status = "not_applicable" if grade < 9 else "included"
        return {
            "id": oid,
            "record_type": "offer",
            "status": "active",
            "quote_eligible": True,
            "sku_key": f"SYNTH-{market}-{grade}-{tariff}-{year}",
            "scope": {
                "market": market,
                "currency": currency,
                "grade": grade,
                "academic_year": year,
                "tariff": tariff,
                "duration": {"label": "учебный год (9 месяцев)", "unit": "month", "quantity": 9, "confirmed": True},
                "attestation": "included",
                "GIA": {"status": gia_status, "confirmed": True},
                "services": {"included": ["Платформа", "Аттестация", "Сопровождение по тарифу"], "excluded": [], "complete": True},
                "contract_type": "educational_services",
                "provider_name": "EdPalm Synthetic Test Fixture",
                "provider_identifier": "SYNTHETIC-FIXTURE",
            },
            "price": {
                "kind": "base",
                "qualifier": "exact",
                "amount": amount,
                "currency": currency,
                "unit_label": "год",
                "billing_period": "academic_year",
                "tax_note": "НДС не облагается (тестовая запись)",
                "mandatory_extra_costs": [],
            },
            "eligibility": {
                "customer_segment": "new",
                "countries": [market],
                "country_restrictions_confirmed": True,
                "payment_methods": ["card"],
                "conditions": ["Синтетический тестовый каталог для проверки положительного коммерческого сценария"],
                "conditions_key": "synthetic_standard",
                "confirmed": True,
            },
            "promotion_ids": [],
            "payment_plan_ids": [],
            "matcapital_policy_ids": [],
            "source": {
                "source_id": "SYNTHETIC_APPROVED_FIXTURE",
                "url": "https://hss.center/synthetic-fixture",
                "locator": f"synthetic:{oid}",
                "captured_at": now_iso,
                "content_hash": hashlib.sha256(oid.encode("utf-8")).hexdigest(),
            },
            "validity": {
                "effective_at": now_iso,
                "expires_at": expires,
                "verified_at": now_iso,
                "revalidate_after": revalidate,
                "freshness_status": "fresh",
            },
            "verification": {
                "status": "verified",
                "verified_by": "automated_test_fixture",
                "conditions_confirmed": True,
                "conflict_resolution": "none",
                "open_questions": [],
                "notes": "Synthetic test fixture only.",
            },
        }

    fixture["offers"] = [
        make_offer("OFF_SYNTH_RU_G8_KLASSNY", 8, "Классный", 135000, "RU", "RUB", "2026/2027"),
        make_offer("OFF_SYNTH_RU_G8_BAZOVY", 8, "Базовый", 55000, "RU", "RUB", "2026/2027"),
        make_offer("OFF_SYNTH_RU_G8_PERSONAL", 8, "Персональный", 285000, "RU", "RUB", "2026/2027"),
        make_offer("OFF_SYNTH_RU_G5_KLASSNY", 5, "Классный", 125000, "RU", "RUB", "2026/2027"),
    ]
    validate_catalog(fixture)
    return fixture


def run_sync(output_dir: Path, *, base_path: Path = DEFAULT_CATALOG) -> dict:
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    base_catalog = load_catalog(base_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    captures = []
    parsed_intl_cards, parsed_ru_cards, terms, errors = [], [], [], []
    raw_dir = output_dir / "captures"
    raw_dir.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(fetch_url, [url for _, url, _ in PUBLIC_URLS]))
    for (source_id, url, market), res in zip(PUBLIC_URLS, responses):
        html = res["html"]
        rub_hits = sorted({re.sub(r"[\s\u00a0]", "", m.group(1)) for m in RUB_PRICE_RE.finditer(html)})[:15]
        usd_hits = sorted({re.sub(r"[\s,\u00a0]", "", m.group(1)) for m in USD_PRICE_RE.finditer(html)})[:15]
        card_count, parse_error = 0, None
        source = {"source_id": source_id, "url": url, "captured_at": now_iso, "content_hash": res["sha256"]}
        raw_path = None
        if html:
            raw_path = raw_dir / f"{res['sha256']}.html"
            if not raw_path.exists():
                raw_path.write_bytes(res["raw"])
            try:
                cards = intl_cards(html, source) if market == "INTL" else parse_ru_cards(html, source)
                card_count = len(cards)
                (parsed_intl_cards if market == "INTL" else parsed_ru_cards).extend(cards)
                terms.extend(parse_terms(html, source))
            except Exception as exc:
                parse_error = f"{type(exc).__name__}: {exc}"
        if res["error"] or parse_error:
            errors.append({"source_id": source_id, "error": res["error"] or parse_error})
        captures.append({
            "source_id": source_id,
            "url": url,
            "market": market,
            "captured_at": now_iso,
            "http_status": res["status"],
            "bytes": res["bytes"],
            "sha256": res["sha256"],
            "error": res["error"],
            "attempt_errors": res.get("attempt_errors", []),
            "parse_error": parse_error,
            "raw_capture": str(raw_path.relative_to(output_dir)) if raw_path else None,
            "structured_cards_parsed": card_count,
            "observed_rub_amounts_sample": rub_hits,
            "observed_usd_amounts_sample": usd_hits,
        })

    # Candidate catalog keeps fail-closed status for unconfirmed public observations
    candidate = deepcopy(base_catalog)
    candidate["prepared_at"] = now_iso[:10]
    candidate["implementation"]["daily_parser_implemented"] = True
    candidate["implementation"]["daily_parser_running"] = False
    candidate["implementation"]["note"] = "Public refresh prepares evidence and candidate only; schedule and reviewed publication are separate operator actions."
    observations = [as_observation(card, base_catalog["observations"][0])
                    for card in parsed_intl_cards + parsed_ru_cards]
    # Keep the working snapshot's approved records and original diagnostics intact.
    # A fetch cannot renew any verified_at or enable publication.
    by_id = {row["observation_id"]: row for row in candidate["observations"]}
    by_id.update({row["observation_id"]: row for row in observations})
    candidate["observations"] = list(by_id.values())
    candidate["public_terms_evidence"] = terms
    # Public snapshots never enable quoting or renew a reviewed offer.
    validate_catalog(candidate)

    manifest_path = output_dir / "raw_captures_manifest.json"
    candidate_path = output_dir / "candidate_catalog.json"
    atomic_json(manifest_path, {"captured_at": now_iso, "sources": captures,
                               "intl_cards_count": len(parsed_intl_cards), "ru_cards_count": len(parsed_ru_cards),
                               "terms_count": len(terms), "offers_count": len(candidate["offers"]),
                               "promotions_count": len(candidate["promotions"]), "errors": errors})
    atomic_json(output_dir / "parsed_cards.json", {"international": parsed_intl_cards, "russian": parsed_ru_cards})
    atomic_json(output_dir / "terms_evidence.json", terms)
    atomic_json(output_dir / "catalog_diff.json", catalog_diff(base_catalog, candidate))
    atomic_json(candidate_path, candidate)

    # Write human-readable audit report
    audit_md = output_dir / "source_audit.md"
    lines = [
        "# Public commercial source refresh",
        "",
        f"Дата снимка: `{now_iso}`. Сбор выполнен штатными публичными HTTP-запросами без обхода авторизации и без отправки форм.",
        "",
        "## 1. Статус проверенных публичных страниц",
        "",
        "| Source ID | URL | Рынок | HTTP | Размер (байт) | SHA-256 (префикс) | Структурных карточек | Наблюдения сумм |",
        "|---|---|---|---:|---:|---|---:|---|",
    ]
    for c in captures:
        sha_short = (c["sha256"] or "—")[:12]
        amounts = []
        if c["observed_rub_amounts_sample"]:
            amounts.append("RUB: " + ", ".join(c["observed_rub_amounts_sample"][:5]))
        if c["observed_usd_amounts_sample"]:
            amounts.append("$: " + ", ".join(c["observed_usd_amounts_sample"][:5]))
        lines.append(f"| `{c['source_id']}` | {c['url']} | {c['market']} | {c['http_status'] or c['error']} | {c['bytes']} | `{sha_short}` | {c['structured_cards_parsed']} | {'; '.join(amounts) or 'нет в статическом HTML'} |")

    lines.extend(["", f"International cards: {len(parsed_intl_cards)}; Russian price observations: {len(parsed_ru_cards)}; terms evidence: {len(terms)}; active offers: {len(candidate['offers'])}.",
                  "", "Russian grade prices are present in public Next Flight JSON (byClass / flatPrice / giaPrice).",
                  "No JavaScript execution, login, form, checkout or purchase is used.",
                  "All parsed prices and terms remain observation_only / quote_eligible=false until year, currency, tariff scope and contract eligibility are reviewed.",
                  "Expired CMS promotions (e.g. WHITEFRIDAY, BIGSALE) retain their original end dates and are never treated as current discounts.",
                  "", "Errors: " + (json.dumps(errors, ensure_ascii=False) if errors else "none"), "", "Examples (diagnostic only):"])
    for card in (parsed_ru_cards[:2] + parsed_intl_cards[:2]):
        lines.append(f"- {card['market']} grade {card['grade']} {card['name']}: {card['amount']} {card['currency'] or '$ (ISO unknown)'}; {card['source']['locator']}")
    audit_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if output_dir.resolve() == (ROOT / "reports" / "commercial").resolve():
        (ROOT / "reports" / "commercial_source_audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"captured_at": now_iso, "sources_checked": len(captures), "intl_cards": len(parsed_intl_cards),
            "ru_cards": len(parsed_ru_cards), "terms": len(terms), "offers": len(candidate["offers"]),
            "promotions": len(candidate["promotions"]), "payment_plans": len(candidate["payment_plans"]),
            "matcapital_policies": len(candidate["matcapital_policies"]), "errors": errors,
            "candidate": str(candidate_path), "audit_report": str(audit_md)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "reports" / "commercial")
    parser.add_argument("--base-catalog", type=Path, default=DEFAULT_CATALOG)
    args = parser.parse_args()
    summary = run_sync(args.output_dir, base_path=args.base_catalog)
    print(json.dumps(summary, ensure_ascii=True, indent=2))
    if summary["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
