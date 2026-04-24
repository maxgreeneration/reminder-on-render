#!/usr/bin/env python3
"""
Агент-закупщик строительных материалов для бытовки/site cabin 6×3 м — Дубай, ОАЭ.
Использует Claude API (claude-haiku-4-5) для анализа цен и составления отчёта.
Валюта: дирхам ОАЭ (AED). Поставщики: Danube BuildMat, ACE Hardware, Bin Dasmal и др.
"""

import os
import json
import time
import re
import requests
from datetime import datetime
import anthropic

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
TELEGRAM_TOKEN = os.getenv("TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

# ---------------------------------------------------------------------------
# Спецификация материалов — каркасная бытовка/site cabin 6×3 м, Дубай
# Стальной каркас + сэндвич-панели (стандарт для UAE, соответствует Dubai
# Municipality fire & building codes для временных/вспомогательных строений)
# ---------------------------------------------------------------------------
BYTOVKA_BOM = [
    {"id": 1,  "name": "Стальная проф. труба SHS 100×100×4 мм, 6 м",    "qty": 8,  "unit": "шт",    "search": "steel hollow section 100x100 6m"},
    {"id": 2,  "name": "Стальная проф. труба RHS 60×40×3 мм, 3 м",      "qty": 14, "unit": "шт",    "search": "steel rectangular hollow section 60x40"},
    {"id": 3,  "name": "Стальной прогон C-purlin 100 мм, 6 м",           "qty": 20, "unit": "шт",    "search": "steel c purlin 100mm 6m"},
    {"id": 4,  "name": "Сэндвич-панель стеновая 50 мм (м²)",             "qty": 45, "unit": "м²",    "search": "sandwich panel wall 50mm UAE"},
    {"id": 5,  "name": "Сэндвич-панель кровельная 50 мм (м²)",           "qty": 22, "unit": "м²",    "search": "sandwich panel roof 50mm UAE"},
    {"id": 6,  "name": "Блок бетонный пустотелый 200×200×400 мм",        "qty": 24, "unit": "шт",    "search": "hollow concrete block 200 400 dubai"},
    {"id": 7,  "name": "Окно алюминиевое двойное остекление 600×900 мм", "qty": 2,  "unit": "шт",    "search": "aluminium window double glazing 600 900"},
    {"id": 8,  "name": "Дверь стальная входная 2000×800 мм",             "qty": 1,  "unit": "шт",    "search": "steel security door 2000x800 UAE"},
    {"id": 9,  "name": "Болты с гайками M12×75 мм (уп. 50 шт)",         "qty": 3,  "unit": "уп",    "search": "bolts nuts M12 75mm pack"},
    {"id": 10, "name": "Саморезы для сэндвич-панелей (уп. 250 шт)",      "qty": 5,  "unit": "уп",    "search": "self drilling screws sandwich panel"},
    {"id": 11, "name": "Алюминиевый угловой профиль 40×40 мм, 6 м",     "qty": 10, "unit": "шт",    "search": "aluminium angle profile 40x40 6m"},
    {"id": 12, "name": "Полиуретановый герметик 600 мл (картридж)",      "qty": 10, "unit": "шт",    "search": "polyurethane sealant 600ml cartridge"},
    {"id": 13, "name": "Грунтовка эпоксидная антикоррозийная, 5 л",      "qty": 4,  "unit": "шт",    "search": "epoxy primer anticorrosion 5L"},
    {"id": 14, "name": "Кабель-канал ПВХ 40×25 мм, 2 м (электрика)",    "qty": 10, "unit": "шт",    "search": "cable trunking PVC 40x25 2m"},
]

# Рыночные цены AED (мин, макс, основной поставщик) — апрель 2025, Дубай
MARKET_PRICES_AED = {
    1:  (280,  420,  "Emirates Steel / Bin Dasmal"),
    2:  (90,   150,  "Emirates Steel / Bin Dasmal"),
    3:  (95,   145,  "Danube BuildMat / Al Mansoori"),
    4:  (85,   130,  "Danube BuildMat / National Panels"),
    5:  (95,   148,  "Danube BuildMat / National Panels"),
    6:  (4,    7,    "Danube BuildMat / Al Mansoori"),
    7:  (380,  650,  "ACE Hardware / Al Fajer"),
    8:  (550,  950,  "Bin Dasmal / ACE Hardware"),
    9:  (85,   140,  "ACE Hardware / Bin Dasmal"),
    10: (55,   90,   "ACE Hardware / Bin Dasmal"),
    11: (65,   115,  "ACE Hardware / Danube"),
    12: (35,   70,   "ACE Hardware / Bin Dasmal"),
    13: (180,  280,  "Jotun UAE / Danube"),
    14: (15,   30,   "ACE Hardware / Carrefour"),
}

# Ключевые поставщики в Дубае для справки
UAE_SUPPLIERS = {
    "Danube BuildMat":  "https://www.danubebuildmat.com  |  +971 4 227 0100",
    "Bin Dasmal":       "https://www.bindasmal.com       |  +971 4 338 5454",
    "ACE Hardware":     "https://www.acehardware.ae      |  +971 800 223",
    "Emirates Steel":   "https://www.emiratessteel.com   |  +971 2 449 5555",
    "Al Mansoori":      "Dubai Industrial City           |  +971 4 885 4444",
}


def _try_danube_search(query: str) -> float | None:
    """Попытка получить цену с сайта Danube BuildMat."""
    try:
        url = "https://www.danubebuildmat.com/search"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        resp = requests.get(url, params={"q": query}, headers=headers, timeout=8)
        if resp.status_code != 200:
            return None
        prices = re.findall(r'"price":\s*"?(\d+(?:\.\d+)?)"?', resp.text)
        if prices:
            vals = [float(p) for p in prices if 5 < float(p) < 50000]
            if vals:
                return min(vals)
    except Exception:
        pass
    return None


def get_item_price(item: dict) -> dict:
    """Получить цену позиции — сначала пробуем Danube, потом рыночная оценка AED."""
    min_p, max_p, source = MARKET_PRICES_AED.get(item["id"], (0, 0, "неизвестно"))

    live_price = _try_danube_search(item["search"])
    if live_price and min_p * 0.4 < live_price < max_p * 3:
        price = live_price
        source = "Danube BuildMat ✓"
    else:
        price = (min_p + max_p) / 2
        source = f"{source} (оценка)"

    return {
        "id": item["id"],
        "name": item["name"],
        "qty": item["qty"],
        "unit": item["unit"],
        "price_unit": round(price, 1),
        "total": round(price * item["qty"], 1),
        "range": f"{min_p}–{max_p} AED",
        "supplier": source,
    }


def send_telegram(text: str) -> bool:
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print(text)
        return True
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        r = requests.post(
            url,
            data={"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
        return r.ok
    except Exception as e:
        print(f"[TG ERROR] {e}")
        return False


TOOLS = [
    {
        "name": "create_procurement_report",
        "description": "Создать итоговый отчёт о закупке материалов для бытовки в Дубае",
        "input_schema": {
            "type": "object",
            "properties": {
                "telegram_message": {
                    "type": "string",
                    "description": (
                        "Готовое сообщение для Telegram (HTML-теги <b>,<i> разрешены). "
                        "Включает: заголовок с локацией Dubai, сводную таблицу материалов, "
                        "итоговую сумму в AED и USD (~0.27), рекомендации по экономии "
                        "с учётом специфики UAE рынка. Не более 4000 символов."
                    ),
                },
                "total_estimate_aed": {
                    "type": "number",
                    "description": "Итоговая оценочная сумма в дирхамах AED",
                },
                "economy_tips": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Советы по экономии при закупке в ОАЭ",
                },
            },
            "required": ["telegram_message", "total_estimate_aed"],
        },
    }
]

SYSTEM_PROMPT = (
    "Ты — опытный прораб и закупщик строительных материалов в ОАЭ (Дубай). "
    "Ты отлично знаешь местный рынок: Danube BuildMat, Bin Dasmal, ACE Hardware, Emirates Steel, Al Mansoori. "
    "Знаешь Dubai Municipality building codes для временных/вспомогательных строений, "
    "требования к материалам в жарком климате (жара до 50°C, влажность, пыльные бури). "
    "Знаешь, что деревянные каркасы в UAE практически не используются — только сталь и сэндвич-панели. "
    "Цены указываешь в AED, при необходимости дублируешь в USD (1 USD ≈ 3.67 AED). "
    "Отвечаешь кратко, по делу, на русском языке."
)


def run_procurement_agent() -> dict:
    """Основная функция: собирает цены, запускает Claude, шлёт отчёт в Telegram."""

    send_telegram(
        "🔍 <b>Агент-закупщик запущен</b>\n"
        "📍 Локация: <b>Дубай, ОАЭ</b>\n"
        "Собираю цены на материалы для site cabin / бытовки 6×3 м…"
    )

    # 1. Сбор цен
    prices = []
    for item in BYTOVKA_BOM:
        prices.append(get_item_price(item))
        time.sleep(0.3)

    # 2. Анализ через Claude с кешированием системного промпта
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    items_text = "\n".join(
        f'{p["id"]}. {p["name"]} — {p["qty"]} {p["unit"]} × {p["price_unit"]} AED = '
        f'{p["total"]} AED  [{p["supplier"]}]  диапазон: {p["range"]}'
        for p in prices
    )
    grand_total_aed = sum(p["total"] for p in prices)
    grand_total_usd = grand_total_aed / 3.67

    suppliers_text = "\n".join(f"  • {k}: {v}" for k, v in UAE_SUPPLIERS.items())

    user_message = (
        f"Дата: {datetime.now().strftime('%d.%m.%Y')}\n"
        f"Объект: каркасная бытовка / site cabin 6×3 м, Дубай, ОАЭ\n\n"
        f"Данные по ценам:\n\n{items_text}\n\n"
        f"Предварительная сумма: {grand_total_aed:,.0f} AED (~{grand_total_usd:,.0f} USD)\n\n"
        f"Основные поставщики в Дубае:\n{suppliers_text}\n\n"
        "Составь итоговый отчёт: сводная таблица (5 самых дорогих позиций выдели), "
        "итоговая сумма мин/макс по диапазонам в AED и USD, "
        "3–5 советов по экономии с учётом UAE-специфики (bulk discount, free zone, сезон). "
        "Используй инструмент create_procurement_report."
    )

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        system=[
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        tools=TOOLS,
        messages=[{"role": "user", "content": user_message}],
    )

    # 3. Извлечь отчёт
    report = None
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == "create_procurement_report":
            report = block.input
            break

    if report and report.get("telegram_message"):
        send_telegram(report["telegram_message"])
    else:
        lines = [
            "📦 <b>Закупка материалов — Бытовка 6×3 м, Дубай</b>",
            f"📅 {datetime.now().strftime('%d.%m.%Y %H:%M')}\n",
        ]
        for p in prices:
            lines.append(f"• {p['name']}: {p['qty']} {p['unit']} — <b>{p['total']:,} AED</b>")
        lines.append(f"\n<b>Итого: ~{grand_total_aed:,.0f} AED (~{grand_total_usd:,.0f} USD)</b>")
        lines.append("⚠️ Цены — рыночные оценки. Уточняйте у поставщиков.")
        send_telegram("\n".join(lines))

    print(f"[✓] Отчёт отправлен. Итого: ~{grand_total_aed:,.0f} AED (~{grand_total_usd:,.0f} USD)")
    return {"prices": prices, "total_aed": grand_total_aed, "report": report}


if __name__ == "__main__":
    run_procurement_agent()
