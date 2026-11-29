# -*- coding: utf-8 -*-
"""Проверка validate_claims на контрпримерах из ТЗ спасения."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.commercial.catalog import validate_claims

picked = [{'price': {'amount': 50000, 'currency': 'RUB'}},
          {'price': {'amount': 500, 'currency': 'USD'}}]

CHECKS = [
    # (name, text, selected, expected)
    ("1 bare amount, empty offers", "Стоимость 50 тысяч рублей", [], False),
    ("2 float 50000.0 offer", "Стоимость 50 000 \u20bd", [{'price': {'amount': 50000.0, 'currency': 'RUB'}}], True),
    ("3 $500 with USD offer", "Цена $500", picked, True),
    ("4 $5 wrong amount", "Цена $5", picked, False),
    ("5 40% discount not money", "Скидка 40%", picked, True),
    ("6 0% installment not money", "Рассрочка 0%", picked, True),
    ("7 correct annual RUB", "Стоимость 50 000 \u20bd", picked, True),
    ("8 wrong amount 49999", "Стоимость 49 999 \u20bd", picked, False),
    ("9 grade/duration numbers", "8 класс, 7 дней", picked, True),
    ("10 monthly of annual rejected", "Это 4166 \u20bd в месяц", picked, False),
    ("11 USD claim, RUB-only offer", "Цена $500", [{'price': {'amount': 500, 'currency': 'RUB'}}], False),
]

fails = 0
for name, text, selected, expected in CHECKS:
    got = validate_claims(text, selected)
    ok = got == expected
    fails += 0 if ok else 1
    print(("PASS" if ok else "FAIL"), name, "->", got)
print("FAILURES:", fails)
