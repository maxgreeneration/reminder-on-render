#!/usr/bin/env python3
"""
Агент-закупщик строительных материалов для бытовки 6×3 м.
Использует Claude API (claude-haiku-4-5) для анализа цен и составления отчёта.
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

# Спецификация материалов — бытовка 6×3 м каркасная
BYTOVKA_BOM = [
    {"id": 1,  "name": "Блок фундаментный 200×200×400 мм",        "qty": 24, "unit": "шт",    "search": "блок фундаментный 200 400"},
    {"id": 2,  "name": "Брус 150×150×6000 мм",                    "qty": 8,  "unit": "шт",    "search": "брус 150x150 6000"},
    {"id": 3,  "name": "Брус 100×100×3000 мм",                    "qty": 14, "unit": "шт",    "search": "брус 100x100 3000"},
    {"id": 4,  "name": "Доска обрезная 50×150×6000 мм",           "qty": 20, "unit": "шт",    "search": "доска обрезная 50 150 6000"},
    {"id": 5,  "name": "ОСБ-плита 9 мм 1250×2500 мм",             "qty": 40, "unit": "лист",  "search": "осб плита 9мм 2500"},
    {"id": 6,  "name": "Профлист С-8 оцинкованный 0.5 мм",        "qty": 67, "unit": "м²",    "search": "профлист с8 оцинкованный"},
    {"id": 7,  "name": "Утеплитель минвата 50 мм (уп. 0.432 м³)", "qty": 15, "unit": "упак",  "search": "минвата утеплитель 50мм"},
    {"id": 8,  "name": "Пароизоляция плёнка 1.6×50 м",            "qty": 2,  "unit": "рулон", "search": "пароизоляция пленка 50м"},
    {"id": 9,  "name": "Дверь металлическая входная 2000×800 мм", "qty": 1,  "unit": "шт",    "search": "дверь металлическая входная 2000 800"},
    {"id": 10, "name": "Окно ПВХ двухкамерное 600×900 мм",        "qty": 2,  "unit": "шт",    "search": "окно пвх 600 900"},
    {"id": 11, "name": "Саморезы универсальные 3.5×55 мм, 1 кг",  "qty": 5,  "unit": "уп",    "search": "саморезы 3.5x55"},
    {"id": 12, "name": "Гвозди строительные 3.5×100 мм, 1 кг",    "qty": 3,  "unit": "уп",    "search": "гвозди строительные 100мм"},
    {"id": 13, "name": "Уголок монтажный усиленный 90×65 мм",     "qty": 40, "unit": "шт",    "search": "уголок монтажный усиленный 90"},
    {"id": 14, "name": "Рубероид РКП-350 (рулон 10 м²)",          "qty": 5,  "unit": "рулон", "search": "рубероид ркп 350"},
]

# Рыночные цены руб. (мин, макс, источник) — обновлено апрель 2025
MARKET_PRICES = {
    1:  (60,    90,    "стройрынок / Леруа Мерлен"),
    2:  (3200,  4800,  "пилорама / Леруа Мерлен"),
    3:  (680,   980,   "пилорама / Леруа Мерлен"),
    4:  (780,   1100,  "пилорама / Леруа Мерлен"),
    5:  (950,   1300,  "Леруа Мерлен / ОБИ"),
    6:  (340,   490,   "металлобаза / Леруа Мерлен"),
    7:  (1700,  2500,  "Леруа Мерлен (Knauf / Rockwool)"),
    8:  (1300,  1900,  "Леруа Мерлен (Технониколь)"),
    9:  (9500,  17000, "поставщик дверей / маркетплейс"),
    10: (4800,  7800,  "оконный завод / маркетплейс"),
    11: (180,   270,   "Леруа Мерлен / хозмаг"),
    12: (120,   200,   "Леруа Мерлен / хозмаг"),
    13: (65,    115,   "Леруа Мерлен / металлобаза"),
    14: (380,   580,   "Леруа Мерлен / кровельный"),
}


def _try_leroymerlin(query: str) -> float | None:
    """Попытка получить цену с сайта Леруа Мерлен через поиск."""
    try:
        url = "https://leroymerlin.ru/search/"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "ru-RU,ru;q=0.9",
        }
        resp = requests.get(url, params={"q": query}, headers=headers, timeout=8)
        if resp.status_code != 200:
            return None
        # Ищем цену в JSON-LD / __NEXT_DATA__
        text = resp.text
        prices = re.findall(r'"price":\s*"?(\d{2,6})"?', text)
        if prices:
            vals = [float(p) for p in prices if 50 < float(p) < 200000]
            if vals:
                return min(vals)
    except Exception:
        pass
    return None


def get_item_price(item: dict) -> dict:
    """Получить цену позиции — сначала пробуем сайт, потом рыночная оценка."""
    min_p, max_p, source = MARKET_PRICES.get(item["id"], (0, 0, "неизвестно"))

    live_price = _try_leroymerlin(item["search"])
    if live_price and min_p * 0.5 < live_price < max_p * 2.5:
        price = live_price
        source = "Леруа Мерлен ✓"
    else:
        price = (min_p + max_p) / 2
        source = f"{source} (оценка)"

    return {
        "id": item["id"],
        "name": item["name"],
        "qty": item["qty"],
        "unit": item["unit"],
        "price_unit": round(price),
        "total": round(price * item["qty"]),
        "range": f"{min_p:,}–{max_p:,} ₽",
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
        "description": "Создать итоговый отчёт о закупке материалов для бытовки",
        "input_schema": {
            "type": "object",
            "properties": {
                "telegram_message": {
                    "type": "string",
                    "description": (
                        "Готовое сообщение для Telegram (HTML-теги <b>,<i> разрешены). "
                        "Включает: заголовок, сводную таблицу материалов, итоговую сумму, "
                        "рекомендации по экономии. Не более 4000 символов."
                    ),
                },
                "total_estimate": {
                    "type": "number",
                    "description": "Итоговая оценочная сумма в рублях",
                },
                "economy_tips": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Советы по экономии при закупке",
                },
            },
            "required": ["telegram_message", "total_estimate"],
        },
    }
]

SYSTEM_PROMPT = (
    "Ты — опытный прораб и закупщик строительных материалов для малых объектов в России. "
    "Ты хорошо знаешь рынок строительных материалов, умеешь оптимизировать бюджет, "
    "знаешь надёжных поставщиков и типичные ловушки при закупке. "
    "Отвечаешь кратко, по делу, на русском языке."
)


def run_procurement_agent() -> dict:
    """Основная функция: собирает цены, запускает Claude, шлёт отчёт в Telegram."""

    send_telegram("🔍 <b>Агент-закупщик запущен</b>\nСобираю цены на материалы для бытовки 6×3 м…")

    # 1. Сбор цен
    prices = []
    for item in BYTOVKA_BOM:
        prices.append(get_item_price(item))
        time.sleep(0.3)

    # 2. Анализ через Claude с кешированием системного промпта
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    items_text = "\n".join(
        f'{p["id"]}. {p["name"]} — {p["qty"]} {p["unit"]} × {p["price_unit"]:,} ₽ = '
        f'{p["total"]:,} ₽  [{p["supplier"]}]  диапазон: {p["range"]}'
        for p in prices
    )
    grand_total = sum(p["total"] for p in prices)

    user_message = (
        f"Дата: {datetime.now().strftime('%d.%m.%Y')}\n\n"
        f"Собранные данные по ценам (бытовка 6×3 м):\n\n"
        f"{items_text}\n\n"
        f"Предварительная сумма: {grand_total:,} ₽\n\n"
        "Составь итоговый отчёт: короткая сводная таблица (5 самых дорогих позиций отдельно), "
        "общая сумма минимальная/максимальная по диапазонам, "
        "3–4 совета по снижению бюджета. "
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
        # Запасной вариант — простой текстовый отчёт
        lines = [f"<b>📦 Закупка материалов — Бытовка 6×3 м</b>",
                 f"Дата: {datetime.now().strftime('%d.%m.%Y %H:%M')}\n"]
        for p in prices:
            lines.append(f"• {p['name']}: {p['qty']} {p['unit']} — <b>{p['total']:,} ₽</b>")
        lines.append(f"\n<b>Итого: ~{grand_total:,} ₽</b>")
        lines.append("⚠️ Цены — рыночные оценки. Уточняйте у поставщиков.")
        send_telegram("\n".join(lines))

    print(f"[✓] Отчёт отправлен. Итого: ~{grand_total:,} ₽")
    return {"prices": prices, "total": grand_total, "report": report}


if __name__ == "__main__":
    run_procurement_agent()
