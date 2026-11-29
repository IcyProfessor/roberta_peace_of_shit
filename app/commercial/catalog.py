"""Fail-closed runtime access to the diagnostic commercial catalog.

Observations are never offers. This module intentionally has no network or
mutation behavior; updates are an explicit, reviewed operator action.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any

DEFAULT_CATALOG = Path(__file__).resolve().parents[2] / "knowledge" / "commercial" / "catalog.json"
COLLECTIONS = ("offers", "promotions", "payment_plans", "matcapital_policies")


class CatalogError(ValueError):
    """Catalog missing, malformed, or unsafe for runtime use."""


def validate_catalog(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise CatalogError("catalog root must be an object")
    if data.get("schema_version") != "1.0":
        raise CatalogError("unsupported commercial catalog schema_version")
    if not isinstance(data.get("runtime_configuration"), dict):
        raise CatalogError("runtime_configuration is required")
    if not isinstance(data.get("offers"), list) or not isinstance(data.get("observations"), list):
        raise CatalogError("offers and observations must be arrays")
    for collection in COLLECTIONS:
        if not isinstance(data.get(collection), list):
            raise CatalogError(f"{collection} must be an array")
    if len(data["observations"]) < 1:
        raise CatalogError("expected at least one diagnostic observation")
    ids: set[str] = set()
    for item in data["observations"]:
        if not isinstance(item, dict) or item.get("status") != "observation_only" or item.get("quote_eligible") is not False:
            raise CatalogError("observations must remain non-quotable diagnostic records")
    for collection in COLLECTIONS:
        for row in data[collection]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise CatalogError(f"invalid record in {collection}")
            if row["id"] in ids:
                raise CatalogError("duplicate commercial record id")
            ids.add(row["id"])
    # Structural schema validation when the optional standard validator exists.
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError:
        pass
    else:
        try:
            Draft202012Validator.check_schema(data.get("record_schema", {}))
            errors = list(Draft202012Validator(data["record_schema"], format_checker=FormatChecker()).iter_errors(data))
        except Exception as exc:
            raise CatalogError(f"catalog schema cannot be checked: {exc}") from exc
        if errors:
            first = errors[0]
            raise CatalogError(f"schema violation at {list(first.absolute_path)}: {first.message}")
    return data


def load_catalog(path: str | Path = DEFAULT_CATALOG) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"cannot read commercial catalog: {exc}") from exc
    return validate_catalog(data)


def _time(value: str | datetime) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return value.astimezone(timezone.utc)


def _current(row: dict[str, Any], now: datetime, max_age_hours: float) -> bool:
    validity = row.get("validity") or {}
    verified = validity.get("verified_at")
    revalidate = validity.get("revalidate_after")
    try:
        checked = _time(verified) if verified else None
        expiry = _time(validity["expires_at"]) if validity.get("expires_at") else None
        refresh = _time(revalidate) if revalidate else None
    except (TypeError, ValueError, KeyError):
        return False
    return bool(checked and checked <= now and now - checked <= timedelta(hours=max_age_hours)
                and refresh and now <= refresh and (expiry is None or now < expiry))


def applicable(row: dict[str, Any], request: dict[str, Any]) -> bool:
    """Exact matching of known requested scope; unknown requested scope is not inferred."""
    scope = row.get("scope") or {}
    keys = ("market", "currency", "grade", "academic_year", "tariff", "contract_type")
    for key in keys:
        wanted = request.get(key)
        actual = scope.get(key)
        if wanted is not None and (actual is None or actual != wanted):
            return False
    if scope.get("duration", {}).get("confirmed") is not True:
        return False
    gia = scope.get("GIA") or {}
    grade = scope.get("grade")
    gia_ok = (gia.get("confirmed") is True
              or (isinstance(grade, int) and grade < 9 and gia.get("status") == "not_applicable"))
    if scope.get("attestation") == "unknown" or not gia_ok:
        return False
    if scope.get("services", {}).get("complete") is not True:
        return False
    if row.get("eligibility", {}).get("confirmed") is not True:
        return False
    return True


def select_offers(catalog: dict[str, Any], request: dict[str, Any], *, now: str | datetime,
                  max_age_hours: float | None = None, limit: int = 2) -> list[dict[str, Any]]:
    """Return only explicitly approved, fresh offers; output is a minimized projection."""
    validate_catalog(catalog)
    cfg = catalog["runtime_configuration"]
    age = max_age_hours if max_age_hours is not None else cfg.get("freshness_max_age_hours")
    if cfg.get("price_publication_enabled") is not True or not isinstance(age, (int, float)) or age <= 0:
        return []
    if limit < 1:
        return []
    current = _time(now)
    approved_sources = set(cfg.get("approved_price_source_ids", []))
    result = []
    for row in catalog["offers"]:
        if (row.get("status") != "active" or row.get("quote_eligible") is not True
                or row.get("source", {}).get("source_id") not in approved_sources
                or row.get("verification", {}).get("status") != "verified"
                or row.get("verification", {}).get("conditions_confirmed") is not True
                or row.get("verification", {}).get("open_questions")
                or not _current(row, current, float(age)) or not applicable(row, request)):
            continue
        price = row.get("price", {})
        scope = row["scope"]
        if not isinstance(price.get("amount"), (int, float)) or scope.get("currency") is None:
            continue
        result.append({"id": row["id"], "name": scope["tariff"], "market": scope["market"],
                       "currency": scope["currency"], "grade": scope["grade"],
                       "academic_year": scope["academic_year"], "price": deepcopy(price),
                       "source_url": row["source"].get("url"), "verified_at": row["validity"]["verified_at"]})
    return result[:limit]


_MONEY = re.compile(
    # Currency-adjacent amounts: "$500", "1100 USD", "50 000 ₽", "1100 руб."
    r"(?<![\w-])(?:(?P<cur1>[$€£])\s?(?P<num1>\d{1,3}(?:[\s\u00a0,]\d{3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?)|(?P<num2>\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s?(?P<cur2>RUB|USD|EUR|руб(?:лей|ля|ль|лями|лях|\.)?|₽))(?![\w-])",
    re.I,
)
_MONTHLY_HINT = re.compile(r"в\s+месяц|за\s+1?\s*месяц|ежемесячн|помесячн|/\s*мес\b|в\s+мес\b|per\s+month", re.I)
_SCALED_MONEY = re.compile(r"(?<![\w-])(?P<num>\d+(?:[.,]\d+)?)\s*(?P<scale>тыс(?:яч\w*|\.)?|млн|миллион\w*)\s*(?P<cur>руб(?:лей|ля|ль|лями|лях|\.)?|RUB|₽|USD|\$|EUR|€|GBP|£)(?![\w-])", re.I)
_TARIFF_NAMES = ("базов", "классн", "персональн", "заочн")


def _claim_currency(match) -> str | None:
    cur = (match.group("cur1") or match.group("cur2") or "").strip()
    if not cur:
        return None
    if cur == "$":
        return "USD"
    if cur == "€":
        return "EUR"
    if cur == "£":
        return "GBP"
    if cur == "₽" or cur.upper() == "RUB" or cur.lower().startswith("руб"):
        return "RUB"
    if cur.upper() == "USD":
        return "USD"
    if cur.upper() == "EUR":
        return "EUR"
    return None


def _claim_amount(match) -> int | None:
    num = match.group("num1") or match.group("num2")
    if not num:
        return None
    plain = re.sub(r"[\u00a0 ]", "", num.strip("., "))
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", plain):  # 1,100 grouping
        digits = plain.replace(",", "")
    elif re.fullmatch(r"\d+[.,]\d+", plain):  # decimal remainder
        digits = plain.split(",")[0].split(".")[0]
    else:
        digits = re.sub(r"[^\d]", "", plain)
    return int(digits) if digits else None


def _clause_tariffs(text: str, start: int, end: int) -> set[str]:
    """Find tariff stems mentioned in the same clause/segment as the money claim."""
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start), text.rfind(";", 0, start),
               text.rfind("—", 0, start), text.rfind(",", 0, start))
    right_candidates = [pos for pos in (text.find(".", end), text.find("\n", end),
                                        text.find(";", end), text.find(",", end)) if pos != -1]
    right = min(right_candidates) if right_candidates else len(text)
    segment = text[max(0, left):right].casefold()
    return {stem for stem in _TARIFF_NAMES if stem in segment}


def validate_claims(text: str, selected: list[dict[str, Any]]) -> bool:
    """Check monetary claims against authorized projected offers (conservative).

    Fixes the reproduced defects: float amounts, the $-prefix capture bug,
    scaled thousand/million amounts, monthly equivalents, and tariff/currency
    binding when a specific tariff is named in the same clause.
    """
    text = text or ""
    money_claims = [(m, _claim_amount(m), _claim_currency(m)) for m in _MONEY.finditer(text)]
    covered = {m.span() for m, _, _ in money_claims}
    for match in _SCALED_MONEY.finditer(text):
        if any(not (match.end() <= a or match.start() >= b) for a, b in covered):
            continue
        try:
            base = float(match.group("num").replace(",", "."))
        except ValueError:
            continue
        scale = 1_000_000 if match.group("scale").lower().startswith(("млн", "миллион")) else 1_000
        cur = match.group("cur")
        currency = ("RUB" if cur == "₽" or cur.upper() == "RUB" or cur.lower().startswith("руб")
                    else "USD" if cur == "$" or cur.upper() == "USD"
                    else "EUR" if cur == "€" or cur.upper() == "EUR"
                    else "GBP" if cur == "£" or cur.upper() == "GBP" else None)
        money_claims.append((match, round(base * scale), currency))
    if not money_claims:
        return True
    if not selected:
        return False
    for match, amount, currency in money_claims:
        if amount is None:
            continue
        if _MONTHLY_HINT.search(text[max(0, match.start() - 25):match.end() + 25]):
            return False
        clause_tariffs = _clause_tariffs(text, match.start(), match.end())
        ok = False
        for item in selected:
            price = item.get("price", {})
            offer_amount = price.get("amount")
            if isinstance(offer_amount, bool) or not isinstance(offer_amount, (int, float)):
                continue
            if int(round(offer_amount)) != amount:
                continue
            offer_currency = price.get("currency") or item.get("currency")
            if currency is not None and currency != offer_currency:
                continue
            item_name = str(item.get("name") or item.get("scope", {}).get("tariff") or "").casefold()
            item_stems = {stem for stem in _TARIFF_NAMES if stem in item_name}
            if clause_tariffs and item_stems and not (clause_tariffs & item_stems):
                continue
            ok = True
            break
        if not ok:
            return False
    return True
