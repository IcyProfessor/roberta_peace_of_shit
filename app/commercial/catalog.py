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
        effective = _time(validity["effective_at"]) if validity.get("effective_at") else None
    except (AttributeError, TypeError, ValueError, KeyError):
        return False
    return bool(checked and checked <= now and now - checked <= timedelta(hours=max_age_hours)
                and (effective is None or effective <= now)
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
        projected = {
            "id": row["id"],
            "name": scope["tariff"],
            "market": scope["market"],
            "currency": scope["currency"],
            "grade": scope["grade"],
            "academic_year": scope["academic_year"],
            "price": deepcopy(price),
            "duration": deepcopy(scope.get("duration")),
            "attestation": scope.get("attestation"),
            "GIA": deepcopy(scope.get("GIA")),
            "services": deepcopy(scope.get("services", {}).get("included", [])),
            "conditions": deepcopy(row.get("eligibility", {}).get("conditions", [])),
            "conflict": deepcopy(row.get("conflict")),
            "source_url": row["source"].get("url"),
            "verified_at": row["validity"]["verified_at"],
        }
        result.append(projected)
    return result[:limit]


def lookup_commercial_context(catalog: dict[str, Any], request: dict[str, Any], *,
                              now: str | datetime, max_age_hours: float | None = None,
                              limit: int = 12) -> dict[str, Any]:
    """Return applicable offers plus promotions, payment plans and matcapital terms."""
    offers = select_offers(catalog, request, now=now, max_age_hours=max_age_hours, limit=limit)
    offer_ids = {o["id"] for o in offers}
    current = _time(now)
    cfg = catalog.get("runtime_configuration", {})
    age = max_age_hours if max_age_hours is not None else cfg.get("freshness_max_age_hours")
    pub_enabled = cfg.get("price_publication_enabled") is True and isinstance(age, (int, float)) and age > 0
    approved_sources = set(cfg.get("approved_price_source_ids", []))
    wanted_market = request.get("market")

    active_promotions: list[dict[str, Any]] = []
    expired_promotions: list[dict[str, Any]] = []
    for promo in catalog.get("promotions", []):
        exp_raw = (promo.get("validity") or {}).get("expires_at")
        is_expired = False
        if exp_raw:
            try:
                is_expired = _time(exp_raw) <= current
            except (TypeError, ValueError):
                pass
        if is_expired or promo.get("status") == "expired":
            expired_promotions.append({
                "id": promo.get("id"),
                "name": promo.get("name"),
                "promocode": promo.get("promocode"),
                "expires_at": exp_raw,
                "status": "expired",
            })
            continue
        if (pub_enabled and promo.get("status") == "active" and promo.get("quote_eligible") is True
                and promo.get("source", {}).get("source_id") in approved_sources
                and promo.get("verification", {}).get("status") == "verified"
                and _current(promo, current, float(age))):
            elig_ids = set(promo.get("eligible_offer_ids") or [])
            if not offer_ids or not elig_ids or (offer_ids & elig_ids):
                active_promotions.append({
                    "id": promo["id"],
                    "name": promo["name"],
                    "benefit": deepcopy(promo.get("benefit")),
                    "promocode": promo.get("promocode"),
                    "eligible_offer_ids": list(elig_ids),
                    "conditions": deepcopy(promo.get("eligibility", {}).get("conditions", [])),
                    "end_condition": promo.get("end_condition"),
                })

    active_payment_plans: list[dict[str, Any]] = []
    for pp in catalog.get("payment_plans", []):
        if wanted_market and pp.get("market") and pp.get("market") != wanted_market:
            continue
        if (pub_enabled and pp.get("status") == "active" and pp.get("quote_eligible") is True
                and pp.get("source", {}).get("source_id") in approved_sources
                and pp.get("verification", {}).get("status") == "verified"
                and _current(pp, current, float(age))):
            active_payment_plans.append({
                "id": pp["id"],
                "market": pp.get("market"),
                "currency": pp.get("currency"),
                "provider_name": pp.get("provider_name"),
                "advertised_rate_percent": pp.get("advertised_rate_percent"),
                "number_of_payments": pp.get("number_of_payments"),
                "term": pp.get("term"),
                "schedule": deepcopy(pp.get("schedule", [])),
                "total_payable": pp.get("total_payable"),
            })

    active_matcapital: list[dict[str, Any]] = []
    for mc in catalog.get("matcapital_policies", []):
        if (pub_enabled and mc.get("status") == "active" and mc.get("quote_eligible") is True
                and mc.get("source", {}).get("source_id") in approved_sources
                and mc.get("verification", {}).get("status") == "verified"
                and _current(mc, current, float(age))):
            active_matcapital.append({
                "id": mc["id"],
                "capital_type": mc.get("capital_type"),
                "education_provider": mc.get("education_provider"),
                "contract_url": mc.get("contract_url"),
                "eligible_service_description": mc.get("eligible_service_description"),
                "full_payment_allowed": mc.get("full_payment_allowed"),
                "partial_payment_allowed": mc.get("partial_payment_allowed"),
            })

    statements = [
        {"statement_id": s.get("statement_id"), "topic": s.get("topic"), "market": s.get("market"),
         "statement": s.get("statement"), "qualification": s.get("qualification")}
        for s in catalog.get("public_statements", [])
        if not wanted_market or not s.get("market") or s.get("market") == wanted_market
    ]
    return {
        "offers": offers,
        "promotions": active_promotions,
        "expired_promotions": expired_promotions,
        "payment_plans": active_payment_plans,
        "matcapital_policies": active_matcapital,
        "public_statements": statements,
    }


_MONEY = re.compile(
    # Currency-adjacent amounts: "$500", "1100 USD", "50 000 ₽", "1100 руб."
    r"(?<![\w-])(?:(?P<cur1>[$€£])\s?(?P<num1>\d{1,3}(?:[\s\u00a0,]\d{3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?)|(?P<num2>\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s?(?P<cur2>RUB|USD|EUR|руб(?:лей|ля|ль|лями|лях|\.)?|₽))(?![\w-])",
    re.I,
)
_NON_ANNUAL_PERIOD_HINT = re.compile(
    r"в\s+месяц|за\s+1?\s*месяц|ежемесячн|помесячн|/\s*мес\b|в\s+мес\b|per\s+month"
    r"|за\s+недел\w*|в\s+недел\w*|еженедельн|/\s*нед\b|per\s+week"
    r"|за\s+день|в\s+день|за\s+сутк\w*|/\s*день\b|per\s+day"
    r"|за\s+четверт\w*|за\s+семестр\w*|за\s+триместр\w*|за\s+полугоди\w*",
    re.I,
)
_SCALED_MONEY = re.compile(r"(?<![\w-])(?P<num>\d+(?:[.,]\d+)?)\s*(?P<scale>тыс(?:яч\w*|\.)?|млн|миллион\w*)\s*(?P<cur>руб(?:лей|ля|ль|лями|лях|\.)?|RUB|₽|USD|\$|EUR|€|GBP|£)(?![\w-])", re.I)
_TARIFF_NAMES = ("базов", "классн", "персональн", "заочн")

_RU_NUMBER_WORDS: dict[str, int] = {
    "один": 1, "одна": 1, "одну": 1, "одной": 1,
    "два": 2, "две": 2, "двух": 2,
    "три": 3, "трех": 3, "трёх": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4,
    "пять": 5, "пяти": 5,
    "шесть": 6, "шести": 6,
    "семь": 7, "семи": 7,
    "восемь": 8, "восьми": 8,
    "девять": 9, "девяти": 9,
    "десять": 10, "десяти": 10,
    "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14,
    "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
    "двадцать": 20, "двадцати": 20,
    "тридцать": 30, "тридцати": 30,
    "сорок": 40, "сорока": 40,
    "пятьдесят": 50, "пятидесяти": 50,
    "шестьдесят": 60, "шестидесяти": 60,
    "семьдесят": 70, "семидесяти": 70,
    "восемьдесят": 80, "восьмидесяти": 80,
    "девяносто": 90, "девяноста": 90,
    "сто": 100, "ста": 100,
    "двести": 200, "двухсот": 200,
    "триста": 300, "трехсот": 300, "трёхсот": 300,
    "четыреста": 400, "четырехсот": 400, "четырёхсот": 400,
    "пятьсот": 500, "пятисот": 500,
    "шестьсот": 600, "шестисот": 600,
    "семьсот": 700, "семисот": 700,
    "восемьсот": 800, "восьмисот": 800,
    "девятьсот": 900, "девятисот": 900,
}
_WORD_NUM_TOKEN = "|".join(sorted(_RU_NUMBER_WORDS, key=len, reverse=True))
_WORD_MONEY = re.compile(
    rf"(?<![\w-])(?P<words>(?:(?:{_WORD_NUM_TOKEN})(?:\s+с\s+половиной)?\s+)+)"
    r"(?P<scale>(?:тысяч\w*|тыс\.?|миллион\w*|млн\.?)\s+)?"
    r"(?P<cur>руб(?:лей|ля|ль|лями|лях|\.)?|RUB|₽|доллар\w*|USD|\$|евро|EUR|€)(?![\w-])",
    re.I,
)
_DISCOUNT_PERCENT_RE = re.compile(
    r"(?:(?:скидк\w*|акци\w*|кешбэк\w*|кэшбэк\w*|промокод\w*|выгод\w*)[^.!?\n]{0,40}?(?P<p1>\d+(?:[.,]\d+)?)\s*%)"
    r"|(?:(?P<p2>\d+(?:[.,]\d+)?)\s*%[^.!?\n]{0,30}?(?:скидк\w*|акци\w*|кешбэк\w*|кэшбэк\w*))",
    re.I,
)
_TAX_DEDUCTION_CONTEXT = re.compile(r"вычет\w*|ндфл|фнс|налог\w*", re.I)
_INSTALLMENT_ZERO_RE = re.compile(
    r"(?:рассроч\w*[^.!?\n]{0,35}?(?:0\s*%|ноль\s+процент\w*|без\s+переплат\w*))"
    r"|(?:(?:0\s*%|без\s+переплат\w*)[^.!?\n]{0,35}?рассроч\w*)",
    re.I,
)


def _parse_word_money(match) -> tuple[int | None, str | None]:
    words = (match.group("words") or "").casefold().split()
    total = 0.0
    half = False
    i = 0
    while i < len(words):
        w = words[i]
        if w == "с" and i + 1 < len(words) and words[i + 1].startswith("половин"):
            half = True
            i += 2
            continue
        if w in _RU_NUMBER_WORDS:
            total += _RU_NUMBER_WORDS[w]
        i += 1
    if total <= 0:
        return None, None
    if half:
        total += 0.5
    scale_raw = (match.group("scale") or "").strip().casefold()
    if scale_raw.startswith(("млн", "миллион")):
        total *= 1_000_000
    elif scale_raw.startswith("тыс"):
        total *= 1_000
    cur = (match.group("cur") or "").strip()
    cur_l = cur.casefold()
    if cur == "₽" or cur.upper() == "RUB" or cur_l.startswith("руб"):
        currency = "RUB"
    elif cur == "$" or cur.upper() == "USD" or cur_l.startswith("доллар"):
        currency = "USD"
    elif cur == "€" or cur.upper() == "EUR" or cur_l.startswith("евро"):
        currency = "EUR"
    else:
        currency = None
    return int(round(total)), currency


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
    """Find tariff stems mentioned in the same clause/segment as the money claim.

    Note: an em-dash '—' connects a tariff name to its price ('Базовый — 50 000 ₽')
    and must NOT split the clause.
    """
    left = max(text.rfind(".", 0, start), text.rfind("!", 0, start), text.rfind("?", 0, start),
               text.rfind("\n", 0, start), text.rfind(";", 0, start), text.rfind(",", 0, start))
    right_candidates = [pos for pos in (text.find(".", end), text.find("!", end), text.find("?", end),
                                        text.find("\n", end), text.find(";", end), text.find(",", end)) if pos != -1]
    right = min(right_candidates) if right_candidates else len(text)
    segment = text[max(0, left):right].casefold()
    return {stem for stem in _TARIFF_NAMES if stem in segment}


def validate_structured_claims(claims: list[dict[str, Any]], selected: list[dict[str, Any]],
                               *, promotions: list[dict[str, Any]] = (),
                               payment_plans: list[dict[str, Any]] = ()) -> bool:
    """Deterministically verify structured commercial_claims from submit_turn."""
    if not claims:
        return True
    offers_by_id = {item["id"]: item for item in (selected or []) if isinstance(item, dict) and item.get("id")}
    promos_by_id = {p["id"]: p for p in (promotions or []) if isinstance(p, dict) and p.get("id")}
    plans_by_id = {pp["id"]: pp for pp in (payment_plans or []) if isinstance(pp, dict) and pp.get("id")}
    for c in claims:
        if not isinstance(c, dict):
            return False
        oid = c.get("offer_id")
        if oid:
            offer = offers_by_id.get(oid)
            if offer is None:
                return False
            price = offer.get("price") or {}
            if c.get("amount") is not None and int(round(float(c["amount"]))) != int(round(float(price.get("amount", -1)))):
                return False
            if c.get("currency") and c["currency"] != (price.get("currency") or offer.get("currency")):
                return False
            if c.get("grade") is not None and offer.get("grade") is not None and int(c["grade"]) != int(offer["grade"]):
                return False
            if c.get("tariff"):
                t_claim = {s for s in _TARIFF_NAMES if s in str(c["tariff"]).casefold()}
                t_offer = {s for s in _TARIFF_NAMES if s in str(offer.get("name") or "").casefold()}
                if t_claim and t_offer and not (t_claim & t_offer):
                    return False
        elif c.get("amount") is not None:
            # An amount claim without a matching selected offer_id is rejected
            return False
        pid = c.get("promotion_id")
        if pid and pid not in promos_by_id:
            return False
        ppid = c.get("payment_plan_id")
        if ppid and ppid not in plans_by_id:
            return False
    return True


def validate_claims(text: str, selected: list[dict[str, Any]], *,
                    structured_claims: list[dict[str, Any]] | None = None,
                    promotions: list[dict[str, Any]] = (),
                    payment_plans: list[dict[str, Any]] = ()) -> bool:
    """Check monetary, discount-percent, installment, and period claims against authorized records."""
    if structured_claims is not None and not validate_structured_claims(
            structured_claims, selected, promotions=promotions, payment_plans=payment_plans):
        return False
    text = text or ""

    # 1. Check discount percentage claims (e.g. 'Скидка 40%')
    all_promos = list(promotions or []) + [
        item for item in (selected or [])
        if isinstance(item, dict) and (item.get("record_type") == "promotion" or "benefit" in item)
    ]
    for dm in _DISCOUNT_PERCENT_RE.finditer(text):
        window = text[max(0, dm.start() - 35):min(len(text), dm.end() + 35)]
        if _TAX_DEDUCTION_CONTEXT.search(window):
            continue
        raw_p = (dm.group("p1") or dm.group("p2") or "").replace(",", ".")
        try:
            pct = float(raw_p)
        except ValueError:
            return False
        if not any(
            (p.get("benefit") or {}).get("kind") == "percent"
            and isinstance((p.get("benefit") or {}).get("value"), (int, float))
            and float(p["benefit"]["value"]) == pct
            for p in all_promos
        ):
            return False

    # 2. Check 'Рассрочка 0%' / zero-overpayment claims
    all_plans = list(payment_plans or []) + [
        item for item in (selected or [])
        if isinstance(item, dict) and (item.get("record_type") == "payment_plan" or item.get("allow_installment_0pct") is True)
    ]
    if _INSTALLMENT_ZERO_RE.search(text):
        if not any(
            pp.get("allow_installment_0pct") is True
            or pp.get("advertised_rate_percent") == 0
            for pp in all_plans
        ):
            return False

    # 3. Collect numeric, scaled ('50 тыс. руб.'), and word ('пятьдесят тысяч рублей') money claims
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
        covered.add(match.span())
    for match in _WORD_MONEY.finditer(text):
        if any(not (match.end() <= a or match.start() >= b) for a, b in covered):
            continue
        amt, cur = _parse_word_money(match)
        if amt is not None:
            money_claims.append((match, amt, cur))
            covered.add(match.span())

    if not money_claims:
        return True
    if not selected:
        return False
    for match, amount, currency in money_claims:
        if amount is None:
            continue
        if _NON_ANNUAL_PERIOD_HINT.search(text[max(0, match.start() - 25):match.end() + 25]):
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
