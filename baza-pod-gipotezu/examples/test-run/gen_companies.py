#!/usr/bin/env python3
"""Генератор вымышленной базы для тестового прогона (все компании выдуманы, домены .example)."""
import csv
import datetime as dt
import random
import sys

random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 11)
OUT = sys.argv[1]
TODAY = dt.date(2026, 11, 30)

# подниша: (доля, ОКВЭД, профиль выручки, вероятность свежей вакансии, маркетплейсы, есть B2B-кабинет)
NICHES = [
    ("Молочная продукция", 0.42, ["10.51", "10.52"], "dairy", 0.30, 0.25, 0.15),
    ("Хлеб и кондитерка", 0.14, ["10.71", "10.72", "10.82"], "small", 0.22, 0.35, 0.10),
    ("Мясная продукция", 0.12, ["10.13", "10.11"], "mid", 0.22, 0.20, 0.20),
    ("Напитки", 0.11, ["11.07", "11.05"], "big", 0.20, 0.45, 0.25),
    ("Бакалея и масло", 0.10, ["10.41", "10.61", "10.83", "10.84"], "big", 0.20, 0.55, 0.20),
    ("Консервы и заморозка", 0.07, ["10.39", "10.20", "10.85"], "mid", 0.18, 0.40, 0.15),
    ("Детское и здоровое питание", 0.04, ["10.86", "10.89"], "mid", 0.25, 0.70, 0.20),
]
REV = {  # веса коридоров: неизв., <150, 150-300, 300-3000, 3000-10000, 10000+
    "dairy": [0.08, 0.30, 0.18, 0.40, 0.03, 0.01],
    "small": [0.12, 0.42, 0.20, 0.24, 0.02, 0.00],
    "mid":   [0.10, 0.25, 0.20, 0.40, 0.04, 0.01],
    "big":   [0.08, 0.18, 0.17, 0.48, 0.07, 0.02],
}
REGIONS = ["Татарстан", "Свердловская обл.", "Краснодарский край", "Новосибирская обл.", "Башкортостан",
           "Воронежская обл.", "Алтайский край", "Московская обл.", "Ростовская обл.", "Самарская обл.",
           "Нижегородская обл.", "Белгородская обл.", "Вологодская обл.", "Челябинская обл.", "Омская обл."]
VAC = ["менеджер по работе с маркетплейсами", "оператор по приему заказов"]
N = 300


def inn10(i):
    d = [0, 0] + [int(c) for c in f"{(i * 7919) % 10 ** 7:07d}"]
    k = [2, 4, 10, 3, 5, 9, 4, 6, 8]
    d.append(sum(a * b for a, b in zip(d, k)) % 11 % 10)
    return "".join(map(str, d))


def inn12(i):
    d = [0, 0] + [int(c) for c in f"{(i * 104729) % 10 ** 8:08d}"]
    k1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    d.append(sum(a * b for a, b in zip(d, k1)) % 11 % 10)
    k2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    d.append(sum(a * b for a, b in zip(d, k2)) % 11 % 10)
    return "".join(map(str, d))


def pick(weights):
    r, acc = random.random(), 0
    for i, w in enumerate(weights):
        acc += w
        if r < acc:
            return i
    return len(weights) - 1


def source_of(i):
    if i <= 40:
        return "свои лиды (выставка 2025)"
    if i <= 85:
        return "участники выставки 2026"
    if i <= 100:
        return "hh.ru API (вакансии)"
    return "реестр МСП ФНС + ГИР БО"


rows = []
niche_names = [n[0] for n in NICHES]
for i in range(1, N + 1):
    src = source_of(i)
    nm, _, okveds, prof, p_vac, p_mp, p_b2b = NICHES[pick([n[1] for n in NICHES])]
    band = pick(REV[prof])
    if src.startswith("реестр"):
        # в реестре МСП нет компаний крупнее 2 млрд выручки (средние до 2 млрд)
        while band >= 4 or band == 0:
            band = pick(REV[prof])
    rev = ["", round(random.uniform(20, 149), 1), round(random.uniform(150, 299), 1),
           round(random.uniform(300, 2999), 1), round(random.uniform(3000, 9500), 1),
           round(random.uniform(11000, 40000), 1)][band]
    if src.startswith("реестр") and rev and rev > 2000:
        rev = round(random.uniform(300, 1990), 1)
    kind = "ul"
    inn = inn10(i)
    if band == 0:
        if random.random() < 0.5:
            kind, inn = "ip", inn12(i)
        elif src.startswith(("свои", "участники")):
            inn = ""  # ИНН еще не нашли
    region = random.choice(REGIONS)
    if src.startswith(("свои", "участники")) and random.random() < 0.10:
        region = "Москва"
    status = "действует"
    if random.random() < 0.015:
        status = "ликвидируется"
    exclude = []
    if region == "Москва":
        exclude.append("Москва вне портрета")
    if status != "действует":
        exclude.append("ликвидируется")
    if rev and rev >= 10000:
        exclude.append("выручка 10+ млрд, не наш масштаб")
    has_domain = random.random() < (0.97 if not src.startswith("реестр") else 0.82) or not inn
    domain = f"pishcheprom-{i:03d}.example" if has_domain else ""
    site_now, final_url, b2b, mp, email, est, ekind, tg = "", "", "", "", "", "", "", ""
    if has_domain:
        site_now = random.choices(["работает", "не открывается", "переехал", "проверить руками"], [90, 4, 3, 3])[0]
        final_url = f"https://{domain}/" if site_now == "работает" else (
            f"https://new-pishcheprom-{i:03d}.example/" if site_now == "переехал" else "")
        if site_now in ("работает", "переехал"):
            b2b = "есть" if random.random() < p_b2b else "нет"
            tg = "есть на сайте" if random.random() < 0.18 else ""
        if random.random() < 0.85:
            email = f"info@{domain}"
            est = random.choices(["ok", "no_mx", "dns_error"], [90, 7, 3])[0]
            ekind = "role"
    mp = "есть" if random.random() < p_mp else "нет"
    # сигнал: свежая вакансия, чаще у растущих (средних и крупных)
    boost = 1.3 if band in (2, 3) else 0.7
    vac, vdate, vdays = "", "", ""
    if src.startswith("hh.ru") or random.random() < p_vac * boost:
        vac = random.choice(VAC)
        days = random.randint(1, 30) if (src.startswith("hh.ru") or random.random() < 0.7) else random.randint(31, 120)
        vdate = (TODAY - dt.timedelta(days=days)).isoformat()
        vdays = str(days)
    has_phone = random.random() < (0.95 if src.startswith(("свои", "участники")) else 0.78 if has_domain else 0.15)
    phone = f"+7 900 000-{i // 100:02d}-{i % 100:02d}" if has_phone else ""
    company = f"ИП Демо-пищепром {i:03d}" if kind == "ip" else f"ООО «Демо-пищепром {i:03d}»"
    rows.append({
        "lead_key": inn or domain,
        "domain": domain, "company": company, "inn": inn, "kind": kind,
        "okved": random.choice(okveds), "industry": nm, "region": region,
        "revenue_mln": rev, "revenue_year": "2025" if rev != "" else "",
        "company_status": status, "exclude_reason": "; ".join(exclude),
        "site_now": site_now, "final_url": final_url, "b2b_cabinet": b2b, "marketplaces": mp,
        "vacancy": vac, "vacancy_date": vdate, "vacancy_days": vdays,
        "email": email, "email_status": est or ("empty" if has_domain else ""), "email_kind": ekind,
        "phone": phone, "telegram": tg, "source": src,
        "checked_at": "2026-11-30" if has_domain else "",
    })

with open(OUT, "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
from collections import Counter
print(Counter(r["industry"] for r in rows))
print("без ключа:", sum(1 for r in rows if not r["lead_key"]))
