import hashlib
import json
from pathlib import Path

import pytest

from app.commercial.catalog import DEFAULT_CATALOG, load_catalog, validate_catalog
from scripts.commercial_source_parser import as_observation, flight_records, intl_cards, parse_ru_cards, parse_terms
from scripts.sync_commercial_catalog import catalog_diff, run_sync
from scripts.update_commercial_catalog import install


SOURCE = {"source_id": "PUBLIC_TEST", "url": "https://hss.center/",
          "captured_at": "2026-12-01T10:00:00Z", "content_hash": "a" * 64}


def flight(value):
    payload = "f:" + json.dumps(value, ensure_ascii=False) + "\n"
    # Flight chunks need not end at a row or JSON token boundary.
    middle = len(payload) // 2
    return "".join("<script>self.__next_f.push(" + json.dumps([1, chunk]) + ")</script>"
                   for chunk in (payload[:middle], payload[middle:]))


def test_flight_grade_maps_flat_gia_variants_and_missing_values():
    html = flight({"tariffs": [
        {"key": "basic", "title": "Базовый", "enabled": True,
         "byClass": {"1": 12500, "2": True, "12": 99000, "3": "$undefined"}},
        {"key": "class", "title": "Классный", "giaTitle": "Классный с ГИА", "enabled": True,
         "byClass": {"8": 85000}, "grades": [8, 9, 11], "giaPrice": 150000},
        {"key": "closed", "title": "Disabled", "enabled": False, "byClass": {"1": 10}},
        {"key": "gia", "title": "Базовый с ГИА", "enabled": True,
         "byClass": {}, "grades": [9, 11], "flatPrice": 125000},
    ]})
    assert len(flight_records(html)) == 1
    cards = parse_ru_cards(html, SOURCE)
    assert [(r["grade"], r["amount"]) for r in cards] == [
        (1, 12500), (8, 85000), (9, 150000), (11, 150000), (9, 125000), (11, 125000)]
    assert all(r["quote_eligible"] is False and r["academic_year"] is None for r in cards)
    assert all(r["source"]["locator"].startswith("next_f:f:") for r in cards)
    assert flight_records('<script>self.__next_f.push([1, dangerous()])</script>') == []


def test_terms_preserve_expired_promo_code_limits_and_unconfirmed_payment_schedule():
    html = flight({"heading": "White Friday: скидка до 25% по промокоду WHITEFRIDAY",
                   "startsAt": "2026-11-22T21:00:00Z", "endsAt": "2026-11-27T20:59:00Z"})
    html += '<section><p>Рассрочка 0% без переплат</p><p>Можно оплатить маткапиталом</p></section>'
    terms = parse_terms(html, SOURCE)
    promo = next(r for r in terms if r["record_type"] == "promotion")
    assert promo["advertised_percent_texts"] == ["до 25%"]
    assert promo["promocodes_observed"] == ["WHITEFRIDAY"]
    assert promo["temporal_status"] == "expired"
    payment = next(r for r in terms if r["record_type"] == "payment_plan")
    assert payment["schedule"] == [] and payment["total_payable"] is None
    assert all(r["quote_eligible"] is False for r in terms)


def test_international_cards_preserve_structural_evidence_and_unknown_iso_currency():
    html = ('<div role="tab" id="tab" aria-controls="prices">8</div>'
            '<div role="tabpanel" aria-labelledby="tab"><div id="prices">'
            '<div role="listitem" id="card-eight">'
            '<div data-testid="richTextElement">Тариф «Классный»</div>'
            '<div data-testid="richTextElement">Обучение с наставником</div>'
            '<div data-testid="richTextElement">от $1200 / год</div>'
            '<p>✅ Живой классный наставник</p></div></div></div>')
    cards = intl_cards(html, SOURCE)
    assert len(cards) == 1
    card = cards[0]
    assert card["amount"] == 1200 and card["currency"] is None and card["qualifier"] == "from"
    assert card["evidence"]["tab_id"] == "tab"
    assert card["evidence"]["panel_id"] == "prices"
    assert card["source"]["locator"] == "#card-eight"
    base = load_catalog()
    row = as_observation(card, base["observations"][0])
    base["observations"].append(row)
    validate_catalog(base)
    assert row["scope"]["academic_year"] is None and row["quote_eligible"] is False
    assert row["parsed_card"]["services"] == ["Живой классный наставник"]


def test_diff_separates_recapture_from_terms_and_validity_changes():
    from copy import deepcopy
    old = load_catalog()
    new = deepcopy(old)
    new["observations"][0]["source"]["captured_at"] = "2026-12-01T10:00:00Z"
    result = catalog_diff(old, new)["observations"]
    assert result["changed"] == [] and result["recaptured"] == [old["observations"][0]["observation_id"]]
    new["observations"][0]["amount_displayed"] += 1
    result = catalog_diff(old, new)["observations"]
    assert len(result["changed"]) == 1 and result["recaptured"] == []


LAB_DIAGNOSTIC_CATALOG = (Path(__file__).resolve().parents[1] / "EdPalm_RAG_Lab" /
                          "EdPalm_RAG_Lab" / "edpalm_rag_v1" / "edpalm_rag_v1" /
                          "commercial_data.json")


def test_refresh_persists_cards_evidence_candidate_and_errors_without_touching_base(tmp_path, monkeypatch):
    import scripts.sync_commercial_catalog as sync
    base = tmp_path / "base.json"
    original = LAB_DIAGNOSTIC_CATALOG.read_bytes()
    base.write_bytes(original)
    html = flight({"key": "basic", "title": "Базовый", "enabled": True, "byClass": {"8": 24000}})
    raw = html.encode()
    monkeypatch.setattr(sync, "PUBLIC_URLS", [("TEST_RU", "https://hss.center/", "RU"),
                                             ("TEST_FAIL", "https://hss.center/fail", "RU")])
    def fetch(url):
        return {"status": 200 if not url.endswith("fail") else None,
                "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                "raw": raw, "html": html if not url.endswith("fail") else "",
                "error": "TimeoutError: timed out" if url.endswith("fail") else None}
    monkeypatch.setattr(sync, "fetch_url", fetch)
    summary = run_sync(tmp_path / "out", base_path=base)
    assert summary["ru_cards"] == 1 and len(summary["errors"]) == 1
    assert base.read_bytes() == original
    candidate = load_catalog(tmp_path / "out/candidate_catalog.json")
    assert len(candidate["observations"]) == len(load_catalog(base)["observations"]) + 1
    assert candidate["runtime_configuration"]["price_publication_enabled"] is False
    assert candidate["offers"] == []
    assert json.loads((tmp_path / "out/parsed_cards.json").read_text(encoding="utf-8"))["russian"][0]["amount"] == 24000
    capture = next((tmp_path / "out/captures").glob("*.html"))
    assert capture.read_bytes() == raw


def test_review_hash_lock_and_failed_replace_preserve_prior_and_do_not_log_success(tmp_path, monkeypatch):
    import scripts.update_commercial_catalog as update
    target = tmp_path / "catalog.json"
    candidate = tmp_path / "candidate.json"
    raw = DEFAULT_CATALOG.read_bytes()
    target.write_bytes(raw)
    candidate.write_bytes(raw)
    with pytest.raises(ValueError, match="SHA-256"):
        install(candidate, target, note="review", expected_sha256="0" * 64)
    lock = target.with_name("catalog.json.publish.lock")
    lock.write_text("other operator")
    with pytest.raises(FileExistsError):
        install(candidate, target, note="review")
    assert lock.read_text() == "other operator"
    lock.unlink()
    def fail_replace(*args):
        raise PermissionError("simulated Windows sharing violation")
    monkeypatch.setattr(update.os, "replace", fail_replace)
    with pytest.raises(PermissionError):
        install(candidate, target, note="review")
    assert target.read_bytes() == raw
    assert not lock.exists() and not list(tmp_path.glob("*.tmp"))
    history = tmp_path / "commercial_catalog_history"
    assert not (history / "changes.jsonl").exists()
    journal = json.loads((history / "publication_journal.jsonl").read_text(encoding="utf-8"))
    assert journal["event"] == "prepared"
    assert next(history.glob("*.json")).read_bytes() == raw


def test_success_publication_logs_exact_hash_and_snapshot(tmp_path):
    target, candidate = tmp_path / "catalog.json", tmp_path / "candidate.json"
    prior = DEFAULT_CATALOG.read_bytes()
    target.write_bytes(prior)
    data = json.loads(prior)
    data["implementation"]["daily_parser_implemented"] = True
    raw = json.dumps(data, ensure_ascii=False).encode()
    candidate.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    assert install(candidate, target, note="reviewed diagnostic refresh", expected_sha256=digest) == digest
    assert target.read_bytes() == raw
    validate_catalog(json.loads(raw))
    log = json.loads((tmp_path / "commercial_catalog_history/changes.jsonl").read_text(encoding="utf-8"))
    assert log["event"] == "installed" and log["new_sha256"] == digest
