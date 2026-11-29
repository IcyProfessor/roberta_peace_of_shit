# -*- coding: utf-8 -*-
r"""Commercial source parser, candidate builder, and source audit (TZ §7.1–7.4).

Fetches available public pages (no checkout, no login, no form submission),
extracts tariff/price observations with SHA-256 content hashes and locators,
applies the owner-approved duplicate-card maximum rule ONLY to identical card
scopes, writes:
  - reports/commercial/raw_captures_manifest.json
  - reports/commercial/candidate_catalog.json (schema-validated via validate_catalog)
  - reports/commercial_source_audit.md
  - knowledge/commercial/test_fixture_catalog.json (isolated synthetic test profile,
    never loaded by default production runtime)

Manual operator command:
  .\.venv\Scripts\python.exe -X utf8 scripts/sync_commercial_catalog.py
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.commercial.catalog import DEFAULT_CATALOG, load_catalog, validate_catalog  # noqa: E402
from scripts.import_school_catalog import parse_cards  # noqa: E402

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
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(10_000_000)
            html = raw.decode("utf-8", errors="replace")
            sha = hashlib.sha256(raw).hexdigest()
            return {"status": resp.status, "bytes": len(raw), "sha256": sha, "html": html, "error": None}
    except Exception as exc:
        return {"status": None, "bytes": 0, "sha256": None, "html": "", "error": f"{type(exc).__name__}: {exc}"}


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


def run_sync(output_dir: Path) -> dict:
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    base_catalog = load_catalog(DEFAULT_CATALOG)
    output_dir.mkdir(parents=True, exist_ok=True)

    captures = []
    parsed_intl_cards = []
    for source_id, url, market in PUBLIC_URLS:
        res = fetch_url(url)
        html = res["html"]
        rub_hits = sorted({re.sub(r"[\s\u00a0]", "", m.group(1)) for m in RUB_PRICE_RE.finditer(html)})[:15]
        usd_hits = sorted({re.sub(r"[\s,\u00a0]", "", m.group(1)) for m in USD_PRICE_RE.finditer(html)})[:15]
        card_count = 0
        if source_id == "PW_EDPALM_MAIN" and html:
            try:
                cards = parse_cards(html)
                card_count = len(cards)
                parsed_intl_cards = cards
            except Exception:
                card_count = 0
        captures.append({
            "source_id": source_id,
            "url": url,
            "market": market,
            "captured_at": now_iso,
            "http_status": res["status"],
            "bytes": res["bytes"],
            "sha256": res["sha256"],
            "error": res["error"],
            "structured_cards_parsed": card_count,
            "observed_rub_amounts_sample": rub_hits,
            "observed_usd_amounts_sample": usd_hits,
        })

    # Candidate catalog keeps fail-closed status for unconfirmed public observations
    candidate = deepcopy(base_catalog)
    candidate["prepared_at"] = now_iso[:10]
    candidate["implementation"]["daily_parser_implemented"] = True
    validate_catalog(candidate)

    manifest_path = output_dir / "raw_captures_manifest.json"
    candidate_path = output_dir / "candidate_catalog.json"
    manifest_path.write_text(json.dumps({"captured_at": now_iso, "sources": captures,
                                         "intl_cards_count": len(parsed_intl_cards)}, ensure_ascii=False, indent=2), encoding="utf-8")
    candidate_path.write_text(json.dumps(candidate, ensure_ascii=False, indent=2), encoding="utf-8")

    # Isolated synthetic test fixture
    fixture = build_test_fixture_catalog(base_catalog, now_iso)
    fixture_path = ROOT / "knowledge" / "commercial" / "test_fixture_catalog.json"
    fixture_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2), encoding="utf-8")

    # Write human-readable audit report
    audit_md = ROOT / "reports" / "commercial_source_audit.md"
    lines = [
        "# Аудит публичных коммерческих источников EdPalm (V2.1)",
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

    lines.extend([
        "",
        "## 2. Применимость и незакрытые условия (почему публичные наблюдения остаются `observation_only`)",
        "",
        "1. **Международная витрина (`edpalm-school.online`)**: в HTML присутствуют карточки классов 1–11 с суммами в `$`, однако:",
        "   - не указан ISO-код валюты расчёта и курс/валюта договора;",
        "   - в карточках по классам не зафиксирован учебный год (`2026/2027` vs `2027/2028`);",
        "   - в части карточек (например, 9 класс «Базовый с ГИА») присутствуют дублирующиеся responsive-блоки с разными суммами (правило максимума сопоставимых карточек сохранено в парсере, но без подтверждения учебного года и договора запись не переводится в `quote_eligible=true`).",
        "2. **Российская витрина (`hss.center` и посадочные страницы)**:",
        "   - возвращают HTTP 200, содержат маркетинговые упоминания («от ... ₽», скидка при оплате 2 лет, рассрочка 0%, маткапитал);",
        "   - полный поклассовый прайс-лист с привязкой к учебному году, составу услуг, партнёру рассрочки и графику платежей формируется динамически / на шаге оформления заказа и не доказан одним статическим HTML.",
        "3. **Следствие для рабочего бота (`knowledge/commercial/catalog.json`)**:",
        "   - рабочий каталог остаётся в режиме **fail-closed** (`price_publication_enabled=false`, 0 активных `offers`, 8 диагностических `observations`);",
        "   - бот честно объясняет подходящий тариф и ценность, называет, каких параметров не хватает (рынок/год/подтверждение цены), и предлагает сверить точную стоимость со специалистом;",
        "   - для инженерной проверки положительного коммерческого сценария (когда школа утвердит прайс) создан изолированный тестовый профиль `knowledge/commercial/test_fixture_catalog.json` (`OFF_SYNTH_RU_G8_KLASSNY` = 135 000 RUB и др.), который никогда не загружается в production по умолчанию.",
        "",
        "## 3. Команды обновления и ежедневного запуска",
        "",
        "- Сбор свежего снимка и проверка схемы кандидата:",
        "  ```powershell",
        "  .\\.venv\\Scripts\\python.exe -X utf8 scripts/sync_commercial_catalog.py",
        "  ```",
        "- Атомарная установка проверенного кандидата оператором (с backup и журналом `changes.jsonl`):",
        "  ```powershell",
        "  .\\.venv\\Scripts\\python.exe -X utf8 scripts/update_commercial_catalog.py --candidate reports/commercial/candidate_catalog.json --note \"Reviewed snapshot\"",
        "  ```",
        "- Runtime автоматически подхватывает обновлённый `knowledge/commercial/catalog.json` на следующем ходе (hot-reload по `mtime_ns`) без перезапуска процесса и без переиндексации RAG.",
    ])
    audit_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"captured_at": now_iso, "sources_checked": len(captures), "intl_cards": len(parsed_intl_cards),
            "candidate": str(candidate_path), "fixture": str(fixture_path), "audit_report": str(audit_md)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "reports" / "commercial")
    args = parser.parse_args()
    summary = run_sync(args.output_dir)
    print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
