"""Shared safeguards for manager material and unconfirmed model replies.

Redaction is applied to exports, never to the stored source conversation.
"""
import re


_HIDDEN = '[скрыто]'
_TOKEN = re.compile(
    r'\b(?:sk-|pk-)[A-Za-z0-9_-]{12,}|\bAIza[0-9A-Za-z_-]{20,}'
    r'|\bgh[pousr]_[A-Za-z0-9_]{16,}|\bxox[baprs]-[A-Za-z0-9-]{10,}'
)
_LABELED_TOKEN = re.compile(
    r'(\b(?:Bearer)\s+)[A-Za-z0-9._~+/=-]+'
    r'|(\b(?:api[_-]?key|token|secret|ключ|токен)\s*[:=#№-]?\s*)[A-Za-z0-9._~+/=-]{8,}'
    r'|(\b(?:key|hash|хеш|хэш)\s*[:=#№-]?\s*)[0-9a-f]{32,64}\b', re.I,
)
_PASSWORD = re.compile(
    r'(\b(?:парол\w*|password|пин\w*|pin)\b'
    r'(?:[ \t]+[^\W\d_]+){0,5}?[ \t]*(?:[:=—–-]|\bэто\b|\bis\b)[ \t]*)'
    r'[^\s,;«»"\[\]]+', re.I,
)
_DIRECT_PASSWORD = re.compile(
    r'(\b(?:парол\w*|password|пин\w*|pin)\b[ \t]+'
    r'(?:(?:от|для|в|личного|кабинета|входа|это|is)[ \t]+){0,5})'
    r'(?!(?:от|для|в|личного|кабинета|входа|это|is)\b)[^\s,;:—–=«»"\[\]]+', re.I,
)
_CODE = re.compile(
    r'(\b(?:код\w*|otp|cvv|cvc)\b'
    r'(?:[ \t]+(?:из|для|смс|sms|подтверждения|авторизации|доступа|входа|сообщения)){0,5}'
    r'[ \t]*[:=№#—–-]?[ \t]*)(?!sms\b)[A-Za-z0-9]{3,8}\b', re.I,
)
_DOCUMENT = re.compile(
    r'(\b(?:паспорт\w*|документ\w*|удостоверени\w*|свидетельств\w*)'
    r'(?:[ \t]+(?:серия|номер|о|рождении)){0,3}[ \t]*[:№#=-]?[ \t]*)'
    r'(?:\d{2}[ -]?\d{2}[ -]*(?:(?:№|номер)[ \t]*)?\d{6}'
    r'|[IVXLCDM]+[- ][А-ЯA-Z]{2}[ -]*(?:№[ \t]*)?\d{6}'
    r'|[A-ZА-Я]{1,3}[ -]?\d{6,9}|\d{6,10})(?!\d)', re.I,
)


def _hide_value(match):
    return next((group for group in match.groups() if group is not None), '') + _HIDDEN


def redact_sensitive_text(value: str) -> str:
    """Remove recognizable credentials, contacts and document/payment numbers."""
    text = str(value or '')
    # Handle labels before standalone tokens so a label cannot consume the
    # replacement marker or truncate a password containing punctuation.
    for pattern in (_PASSWORD, _DIRECT_PASSWORD, _CODE, _DOCUMENT, _LABELED_TOKEN):
        text = pattern.sub(_hide_value, text)
    text = _TOKEN.sub(_HIDDEN, text)
    text = re.sub(r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b', _HIDDEN, text)
    text = re.sub(r'(\b(?:телефон\w*|phone|тел\.)[ \t]*[:=]?[ \t]*)\+?\d(?:[ ()-]*\d){6,14}(?!\d)', _hide_value, text, flags=re.I)
    text = re.sub(r'(?<!\w)\+\d(?:[ ()-]*\d){6,14}(?!\d)', _HIDDEN, text)
    text = re.sub(r'(?<![\w/])(?:7|8)[ (\-]*\d{3}[) \-]*\d{3}[ \-]*\d{2}[ \-]*\d{2}(?![\d/])', _HIDDEN, text)
    text = re.sub(r'(?<!\w)(?:\d[ -]*){12,18}\d(?!\w)', _HIDDEN, text)
    # Russian document series + number can occur without a label.
    text = re.sub(r'(?<!\w)\d{2}[ -]?\d{2}[ -]+\d{6}(?!\d)', _HIDDEN, text)
    return text


_PERSON = r'(?:менеджер|специалист|консультант|сотрудник)\w*'
_CLAIM = re.compile(
    rf'\b(?:подключаю|подключил\w*|передаю|передал\w*|уведомил\w*|отправил\w*|связал\w*)\b[^.!?\n]*{_PERSON}'
    rf'|\b{_PERSON}\b[^.!?\n]*(?:подключ[её]н\w*|уведомл[её]н\w*|скоро\s+напишет|ответит\s+вам)'
    rf'|\b(?:запрос|вопрос|заявка)\b[^.!?\n]*(?:передан\w*|отправлен\w*)[^.!?\n]*{_PERSON}'
    r'|\b(?:поговорите|обсудите)\s+с\s+ним\s+здесь'
    r'|\bон\s+ответит\s+вам\s+в\s+этом\s+чате', re.I,
)
_FUTURE = re.compile(rf'\b(?:подключу|передам|уведомлю|отправлю)\b[^.!?\n]*{_PERSON}', re.I)
_OFFER = re.compile(r'\b(?:могу|можем|хотите|если|при\s+согласии)\b', re.I)
_FALLBACK = 'Продолжу помогать здесь; если нужно подключить менеджера, подтвердите, пожалуйста.'


def sanitize_unconfirmed_handoff_reply(text: str) -> str:
    """Discard affirmative transfer claims while retaining conditional offers."""
    if not text:
        return text
    kept = []
    for sentence in re.findall(r'[^.!?\n]+(?:[.!?]+|\n|$)', text):
        claims = list(_CLAIM.finditer(sentence))
        # A refusal such as "не передала" is not a successful transfer claim.
        affirmative = any(not re.search(r'\bне\s+$', sentence[:m.start()], re.I) for m in claims)
        future_claim = _FUTURE.search(sentence) and not _OFFER.search(sentence)
        if not affirmative and not future_claim:
            kept.append(sentence)
    result = ''.join(kept).strip()
    return result or _FALLBACK
