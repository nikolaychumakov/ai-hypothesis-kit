#!/usr/bin/env python3
"""Баллы, сегменты, первая волна и проверка перекоса по правилам из scoring.json.

    python3 score.py companies.csv scoring.json scored.csv

Что делает:
1. Убирает явные исключения (сегмент X, причина в score_reason): конкуренты, ликвидированные, гиганты и т.п.
2. Остальным начисляет баллы по правилам и пишет, за что (колонка score_reason).
3. Ставит сегмент по первому подходящему описанию (колонка segment).
4. Отмечает первую волну (колонка wave1 = да/нет): top_n лучших среди прошедших порог,
   сначала по порядку сегментов из wave1_segments, внутри по баллам.
5. Печатает отчет «на основании чего отобрано»: какие признаки дали баллы, перекос по полю
   (обычно ниша) в обе стороны, кого отсекло в шаге от порога.

Формат scoring.json (полный пример: examples/scoring_example.json):
{
  "threshold": 5,                    # порог прохождения
  "top_n": 100,                      # размер первой волны (столько обработают за неделю)
  "wave1_segments": ["A", "B"],      # из каких сегментов и в каком порядке набирать первую волну
  "skew_field": "industry",          # по какому полю искать перекос
  "exclude": [                       # исключения до баллов: любое сработавшее условие -> сегмент X
    {"field": "company_status", "op": "in", "value": ["ликвидируется"], "why": "ликвидируется"}
  ],
  "rules": [
    {"field": "revenue_mln", "op": "gte", "value": 600, "points": 4, "why": "выручка 600+ млн", "exclusive_group": "rev"},
    {"field": "vacancy_date", "op": "within_days", "value": 30, "points": 3, "why": "вакансия за 30 дней"}
  ],
  "segments": [
    {"key": "A", "min_score": 7, "when": [{"field": "phone", "op": "nonempty"}]},
    {"key": "Добрать", "min_score": 3, "when_any": [{"field": "revenue_mln", "op": "empty"}, {"field": "inn", "op": "empty"}]},
    {"key": "B", "min_score": 5},
    {"key": "C"}
  ]
}
Операции: eq, ne, in, not_in, contains_any (подстрока, регистр не важен; для ниш лучше in или ОКВЭД),
gte, lte, between [a, b] (a <= x < b), nonempty, empty,
within_days N (дата в поле не старше N дней; форматы 2026-11-30 и 30.11.2026), older_than_days N.
exclusive_group: в группе срабатывает только первое подходящее правило (диапазоны выручки не складываются).
Сегмент: min_score, when (все условия), when_any (хотя бы одно). Проверяются по порядку, берется первый подходящий.
Только стандартная библиотека Python 3.9+, в интернет не ходит.
"""
import csv
import datetime as dt
import io
import json
import sys
from collections import Counter

EXCLUDED = "X"


def num(v):
    try:
        return float(str(v).replace(" ", "").replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def days_ago(v):
    v = (v or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return (dt.date.today() - dt.datetime.strptime(v, fmt).date()).days
        except ValueError:
            pass
    return None


def check(row, cond):
    v = (row.get(cond["field"]) or "").strip()
    op, target = cond["op"], cond.get("value")
    low = v.lower()
    if op == "eq":
        return low == str(target).lower()
    if op == "ne":
        return low != str(target).lower()
    if op == "in":
        return low in {str(t).lower() for t in target}
    if op == "not_in":
        return low not in {str(t).lower() for t in target}
    if op == "contains_any":
        return any(str(t).lower() in low for t in target)
    if op == "nonempty":
        return v != ""
    if op == "empty":
        return v == ""
    if op in ("within_days", "older_than_days"):
        d = days_ago(v)
        if d is None:
            return False
        return d <= target if op == "within_days" else d > target
    x = num(v)
    if x is None:
        return False
    if op == "gte":
        return x >= target
    if op == "lte":
        return x <= target
    if op == "between":
        return target[0] <= x < target[1]
    raise ValueError(f"Неизвестная операция {op}")


def score_row(row, cfg):
    total, why, used_groups = 0, [], set()
    for r in cfg["rules"]:
        g = r.get("exclusive_group")
        if g and g in used_groups:
            continue
        if check(row, r):
            total += r["points"]
            why.append(f"{r['why']} {'+' if r['points'] >= 0 else ''}{r['points']}")
            if g:
                used_groups.add(g)
    return total, "; ".join(why)


def segment_of(row, score, cfg):
    for s in cfg.get("segments", []):
        if score < s.get("min_score", float("-inf")):
            continue
        if not all(check(row, c) for c in s.get("when", [])):
            continue
        if s.get("when_any") and not any(check(row, c) for c in s["when_any"]):
            continue
        return s["key"]
    return ""


def share_table(rows, field):
    c = Counter((r.get(field) or "не указано") for r in rows)
    n = sum(c.values()) or 1
    return {k: (v, v / n) for k, v in c.most_common()}


def report(rows, cfg):
    th = cfg["threshold"]
    field = cfg.get("skew_field")
    excluded = [r for r in rows if r["segment"] == EXCLUDED]
    rows = [r for r in rows if r["segment"] != EXCLUDED]
    passed = [r for r in rows if r["score"] >= th]
    near = [r for r in rows if th - 2 <= r["score"] < th]
    print(f"Всего: {len(rows) + len(excluded)}, исключено до баллов: {len(excluded)}. "
          f"Прошли порог {th}: {len(passed)}. В шаге от порога (на 1-2 балла ниже): {len(near)}.")
    if excluded:
        print("Исключены:", dict(Counter(r["score_reason"] for r in excluded)))
    print("Сегменты:", dict(Counter(r["segment"] for r in rows)))
    print("Первая волна:", dict(Counter(r["segment"] for r in rows if r["wave1"] == "да")))
    warn = []
    contrib = Counter()
    for r in passed:
        for part in r["score_reason"].split("; "):
            if part:
                contrib[part.rsplit(" ", 1)[0]] += 1
    print("\nНа основании чего отобрано (у скольких прошедших сработал признак):")
    for k, v in contrib.most_common():
        sh = v / max(len(passed), 1)
        print(f"  {k}: {v} ({sh:.0%})")
        if sh >= 0.9 and len(passed) >= 20:
            warn.append(f"признак «{k}» есть у {sh:.0%} прошедших: по сути это фильтр, проверьте, что так и задумано")
    if field:
        all_t, pass_t = share_table(rows, field), share_table(passed, field)
        print(f"\nПерекос по полю «{field}»: доля во всей базе -> доля среди прошедших")
        for k, (cnt, base) in all_t.items():
            p_cnt, sh = pass_t.get(k, (0, 0))
            print(f"  {k}: {base:.0%} -> {sh:.0%} ({p_cnt} из {cnt})")
            if cnt < 10 or not passed:
                continue
            if sh > cfg.get("skew_max_share", 0.5) and base <= cfg.get("skew_max_share", 0.5):
                warn.append(f"«{k}» занимает {sh:.0%} прошедших при {base:.0%} в базе")
            elif base and sh >= 2 * base:
                warn.append(f"«{k}» среди прошедших в {sh / base:.1f} раза чаще, чем в базе")
            elif sh <= base / 2:
                warn.append(f"«{k}» среди прошедших в {base / max(sh, 0.001):.1f} раза реже, чем в базе"
                            if sh else f"«{k}» не прошел никто (в базе {cnt})")
        if near:
            print("\nВ шаге от порога (кого пересмотреть руками или поправить веса):")
            for k, (cnt, _) in list(share_table(near, field).items())[:8]:
                print(f"  {k}: {cnt}")
    if warn:
        print("\nВНИМАНИЕ, проверьте отбор:\n  - " + "\n  - ".join(warn))
        print("Вопрос себе и нейросети: на основании чего отобрано? Какой признак тянет одну группу вверх "
              "или режет другую, и не отсекаем ли подходящих по размеру компаний?")
    else:
        print("\nЯвного перекоса нет. Все равно просмотрите 20 случайных прошедших и 20 отсеянных.")


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    src, conf, dst = sys.argv[1:]
    with open(conf, encoding="utf-8") as f:
        cfg = json.load(f)
    with open(src, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    delim = ";" if text[:4096].count(";") > text[:4096].count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if not rows:
        sys.exit("Пустой CSV")
    fields = list(rows[0].keys())
    for r in rows:
        ex = next((c for c in cfg.get("exclude", []) if check(r, c)), None)
        if ex:
            r["score"], r["score_reason"], r["segment"] = 0, "исключен: " + ex["why"], EXCLUDED
            continue
        r["score"], r["score_reason"] = score_row(r, cfg)
        r["segment"] = segment_of(r, r["score"], cfg)
    order = {s: i for i, s in enumerate(cfg.get("wave1_segments") or [s["key"] for s in cfg.get("segments", [])])}
    rows.sort(key=lambda r: -r["score"])
    cand = [r for r in rows if r["score"] >= cfg["threshold"] and r["segment"] in order]
    cand.sort(key=lambda r: (order[r["segment"]], -r["score"]))
    wave = {id(r) for r in cand[:cfg.get("top_n", 100)]}
    for r in rows:
        r["wave1"] = "да" if id(r) in wave else "нет"
    out_fields = fields + [c for c in ("score", "score_reason", "segment", "wave1") if c not in fields]
    with open(dst, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=out_fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    report(rows, cfg)
    print(f"\nГотово: {dst}")


if __name__ == "__main__":
    main()
