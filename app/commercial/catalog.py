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

DEFAULT_CATALOG = (Path(__file__).resolve().parents[2] / "EdPalm_RAG_Lab" /
                   "EdPalm_RAG_Lab" / "edpalm_rag_v1" / "edpalm_rag_v1" /
                   "commercial_data.json")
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
    if len(data["observations"]) != 8:
        raise CatalogError("expected eight diagnostic observations")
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
    if scope.get("attestation") == "unknown" or scope.get("GIA", {}).get("confirmed") is not True:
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


_MONEY = re.compile(r"(?<!\w)(?:[$€£]\s?\d|\d[\d ,.]*\s?(?:RUB|USD|EUR|руб\.?|₽))", re.I)


def validate_claims(text: str, selected: list[dict[str, Any]]) -> bool:
    """Check monetary claims against authorized projected offers (conservative)."""
    claims = _MONEY.findall(text or "")
    if not claims:
        return True
    if not selected:
        return False
    for claim in claims:
        digits = re.sub(r"\D", "", claim).lstrip("0")
        currency = ("USD" if "$" in claim else "EUR" if "€" in claim else
                    "GBP" if "£" in claim else "RUB" if re.search(r"RUB|руб|₽", claim, re.I) else None)
        if not any(digits == re.sub(r"\D", "", str(item["price"]["amount"])).lstrip("0")
                   and (currency is None or currency == item.get("currency")) for item in selected):
            return False
    return True
