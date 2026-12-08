#!/usr/bin/env python3
"""Мини-CRM под одну гипотезу: отдельная база и воронка для отдела продаж.

Без зависимостей: только Python 3.9+ и SQLite из стандартной библиотеки.

    python3 server.py --demo              # загрузить вымышленные компании для пробы
    python3 server.py --import leads.csv  # загрузить свой CSV (повторная загрузка обновляет поля, статусы не трогает)
    python3 server.py                     # открыть http://localhost:8787

Что показывать, по чему фильтровать, какие сегменты и статусы, задается в config.json (см. README.md).
Ключ записи по умолчанию lead_key: если такой колонки в CSV нет, CRM берет ИНН, а без ИНН домен сайта.
"""
import argparse
import base64
import csv
import datetime as dt
import io
import json
import os
import random
import re
import sqlite3
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "leads.db")
CONFIG = os.path.join(HERE, "config.json")
INDEX = os.path.join(HERE, "index.html")
# Служебные имена: такие колонки в CSV не загружаются, их ведет сама CRM
SERVICE = {"id", "status", "status_label", "assignee", "next_touch", "updated_at", "rank", "last_note"}
NO_SEGMENT = "__none__"  # значение фильтра «без сегмента»
PAGE = 200  # сколько строк отдавать за раз (кнопка «Показать еще»)


def load_config():
    with open(CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.setdefault("key", "lead_key")
    cfg.setdefault("segment_field", "segment")
    cfg.setdefault("segments", [])
    cfg.setdefault("reason_field", "score_reason")
    cfg.setdefault("top_n", 100)
    cfg.setdefault("wave_field", "wave1")
    cfg.setdefault("closed_statuses", [])
    return cfg


def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS leads (
            id TEXT PRIMARY KEY, data TEXT NOT NULL,
            status TEXT NOT NULL, assignee TEXT DEFAULT '', next_touch TEXT DEFAULT '',
            updated_at TEXT);
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id TEXT, author TEXT, text TEXT, created_at TEXT);
    """)
    return conn


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def num(v):
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def clean_inn(v):
    """ИНН как текст: только цифры; 9 и 11 цифр значит, что Excel потерял ведущий ноль."""
    d = re.sub(r"\D", "", v or "")
    if len(d) in (9, 11):
        d = "0" + d
    return d


def clean_domain(v):
    v = (v or "").strip().lower()
    v = re.sub(r"^[a-z]+://", "", v)
    v = v.split("/")[0].split("?")[0]
    return v[4:] if v.startswith("www.") else v


def row_key(r, key):
    """Ключ строки: колонка key, а для lead_key без такой колонки ИНН или домен."""
    if (r.get(key) or "").strip():
        return r[key].strip()
    if key == "lead_key":
        return clean_inn(r.get("inn")) or clean_domain(r.get("domain"))
    return ""


def import_rows(rows, cfg):
    """Новые строки добавляет, у старых обновляет поля из CSV. Статусы, ответственных и заметки не трогает.
    Возвращает счетчики и список пропущенных строк с номером строки файла и причиной."""
    key = cfg["key"]
    cols = set(rows[0].keys()) if rows else set()
    usable = {key} | ({"inn", "domain"} if key == "lead_key" else set())
    if not rows:
        raise ValueError("Файл пустой: нет ни одной строки с данными")
    if not cols & usable:
        need = "lead_key, inn или domain" if key == "lead_key" else key
        raise ValueError(f"В файле нет колонки {need}. Проверьте первую строку файла (названия колонок)")
    first_status = cfg["statuses"][0]["key"]
    conn = db()
    added = updated = 0
    skipped, seen = [], set()
    reason = "нет ИНН и домена" if key == "lead_key" else f"пустая колонка {key}"
    for n, r in enumerate(rows, start=2):  # строка 1 в файле: названия колонок
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k and k.strip() not in SERVICE and isinstance(v, (str, type(None)))}
        if "inn" in r:
            r["inn"] = clean_inn(r["inn"])
        lid = row_key(r, key)
        if not lid:
            skipped.append({"line": n, "reason": reason, "row": r})
            continue
        if key == "lead_key":
            r["lead_key"] = lid
        old = conn.execute("SELECT data FROM leads WHERE id=?", (lid,)).fetchone()
        if old:
            merged = {**json.loads(old["data"]), **{k: v for k, v in r.items() if v != "" or k not in json.loads(old["data"])}}
            conn.execute("UPDATE leads SET data=? WHERE id=?", (json.dumps(merged, ensure_ascii=False), lid))
            if lid not in seen:
                updated += 1
        else:
            conn.execute("INSERT INTO leads(id,data,status,updated_at) VALUES(?,?,?,?)",
                         (lid, json.dumps(r, ensure_ascii=False), first_status, now()))
            added += 1
        seen.add(lid)
    conn.commit()
    return {"added": added, "updated": updated, "skipped": len(skipped), "skipped_rows": skipped[:1000]}


def decode(raw):
    """UTF-8, а если файл сохранен в Excel как «CSV (разделители - запятые)», то Windows-1251."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1251")


def read_csv_text(text):
    text = text.lstrip("﻿")
    sample = text[:4096]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    return list(csv.DictReader(io.StringIO(text), delimiter=delim))


def import_file(path, cfg):
    with open(path, "rb") as f:
        res = import_rows(read_csv_text(decode(f.read())), cfg)
    print(f"Загружено: новых {res['added']}, обновлено {res['updated']}, пропущено {res['skipped']}")
    for s in res["skipped_rows"][:20]:
        print(f"  строка {s['line']}: {s['reason']}")
    if res["skipped"] > 20:
        print(f"  ... и еще {res['skipped'] - 20}")


def make_demo(path):
    """Вымышленные компании под config.json из комплекта (гипотеза про сбой хостинга)."""
    random.seed(7)
    industries = ["Автозапчасти", "Мебель", "Стройматериалы", "Инструмент", "Электрика", "Одежда", "Услуги"]
    cities = ["Москва", "Санкт-Петербург", "Екатеринбург", "Казань", "Новосибирск", "Краснодар", "Самара"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["domain", "company", "industry", "city", "site_now", "revenue_mln",
                    "email", "email_status", "phone", "score", "score_reason"])
        for i in range(1, 301):
            ind = random.choice(industries)
            shop = ind != "Услуги" and random.random() < 0.7
            rev = random.choice([None, None, random.randint(20, 300), random.randint(300, 900), random.randint(900, 5000)])
            site = random.choice(["не открывается", "не открывается", "заглушка", "работает"])
            score, why = 0, []
            if rev and rev >= 600:
                score += 4; why.append("выручка 600+ млн +4")
            elif rev and rev >= 100:
                score += 2; why.append("выручка 100-600 млн +2")
            if shop:
                score += 3; why.append("магазин +3")
            if site != "работает":
                score += 2; why.append("сайт лежит +2")
            if ind == "Автозапчасти":
                score += 1; why.append("профильная ниша +1")
            w.writerow([f"demo-{i:03d}.example", f"ООО «Демо {i:03d}»", ind, random.choice(cities), site,
                        rev or "", f"info@demo-{i:03d}.example", random.choice(["ok", "ok", "no_mx"]),
                        f"+7 900 000-{i // 100:02d}-{i % 100:02d}", score, "; ".join(why)])
    print(f"Демо-данные: {path} (все компании вымышленные)")


def lead_dict(row):
    d = json.loads(row["data"])
    d.update(id=row["id"], status=row["status"], assignee=row["assignee"], next_touch=row["next_touch"],
             updated_at=row["updated_at"])
    return d


def all_leads(cfg):
    leads = [lead_dict(r) for r in db().execute("SELECT * FROM leads")]
    sort = cfg.get("sort")
    if sort:
        leads.sort(key=lambda l: -(num(l.get(sort)) or 0))
    for i, l in enumerate(leads, 1):
        l["rank"] = i
    return leads


def in_wave(d, cfg):
    """Первая волна: колонка wave1 из score.py, а если ее нет, первые top_n по баллам."""
    wf = cfg["wave_field"]
    if wf in d:
        return str(d[wf]).lower() in ("да", "yes", "1", "true")
    return d["rank"] <= int(cfg["top_n"])


def matches(d, q, cfg):
    for col in cfg.get("filters", []) + [cfg["segment_field"]]:
        v = q.get(col)
        if v == NO_SEGMENT:
            if str(d.get(col, "")).strip():
                return False
        elif v and str(d.get(col, "")) != v:
            return False
    for col in cfg.get("min_filters", []):
        v = num(q.get("min_" + col))
        if v is not None:
            x = num(d.get(col))
            if x is None or x < v:
                return False
    for k in ("status", "assignee"):
        if q.get(k) and d.get(k) != q[k]:
            return False
    if q.get("top") and not in_wave(d, cfg):
        return False
    if q.get("due"):
        today = dt.date.today().isoformat()
        if not d.get("next_touch") or d["next_touch"] > today or d["status"] in cfg["closed_statuses"]:
            return False
    s = (q.get("q") or "").lower().strip()
    if s and not any(s in str(v).lower() for v in d.values()):  # поиск по всем полям записи
        return False
    return True


class H(BaseHTTPRequestHandler):
    cfg = None

    def log_message(self, *a):
        pass

    def auth_ok(self):
        pwd = self.cfg.get("password")
        if not pwd:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                return base64.b64decode(h[6:]).decode().split(":", 1)[1] == pwd
            except Exception:
                return False
        return False

    def send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def json(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False))

    def guard(self):
        if self.auth_ok():
            return True
        self.send(401, "Нужен пароль", "text/plain; charset=utf-8", {"WWW-Authenticate": 'Basic realm="leads"'})
        return False

    def do_GET(self):
        if not self.guard():
            return
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        cfg = self.cfg
        if u.path == "/":
            with open(INDEX, encoding="utf-8") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/meta":
            leads = all_leads(cfg)
            cols = cfg.get("filters", []) + [cfg["segment_field"]]
            values = {c: sorted({str(l.get(c, "")) for l in leads if l.get(c, "") != ""}) for c in cols}
            return self.json({"config": {k: v for k, v in cfg.items() if k != "password"}, "values": values,
                              "assignees": sorted({l["assignee"] for l in leads if l["assignee"]})})
        if u.path == "/api/leads":
            leads = all_leads(cfg)
            base = [l for l in leads if matches(l, {**q, "status": "", cfg["segment_field"]: ""}, cfg)]
            seg_counts = {}
            for l in base:
                s = str(l.get(cfg["segment_field"], ""))
                seg_counts[s] = seg_counts.get(s, 0) + 1
            sf = cfg["segment_field"]
            by_seg = [l for l in base if matches(l, {sf: q.get(sf, "")}, cfg)]
            counts = {}
            for l in by_seg:
                counts[l["status"]] = counts.get(l["status"], 0) + 1
            items = [l for l in by_seg if not q.get("status") or l["status"] == q["status"]]
            offset = int(q.get("offset") or 0)
            return self.json({"total": len(items), "counts": counts, "segments": seg_counts,
                              "due": sum(1 for l in leads if matches(l, {"due": "1"}, cfg)),
                              "wave": sum(1 for l in leads if in_wave(l, cfg)), "offset": offset,
                              "items": items[offset:offset + PAGE]})
        if u.path.startswith("/api/lead/"):
            lid = urllib.parse.unquote(u.path[len("/api/lead/"):])
            conn = db()
            r = conn.execute("SELECT * FROM leads WHERE id=?", (lid,)).fetchone()
            if not r:
                return self.json({"error": "нет такого"}, 404)
            notes = [dict(n) for n in conn.execute("SELECT * FROM notes WHERE lead_id=? ORDER BY id DESC", (lid,))]
            return self.json({"lead": lead_dict(r), "notes": notes})
        if u.path == "/api/export.csv":
            leads = [l for l in all_leads(cfg) if matches(l, q, cfg)]
            conn = db()
            last = {r["lead_id"]: r["text"] for r in conn.execute("SELECT lead_id, text FROM notes ORDER BY id")}
            labels = {s["key"]: s["label"] for s in cfg["statuses"]}
            for l in leads:
                l["status_label"] = labels.get(l["status"], l["status"])
                l["last_note"] = last.get(l["id"], "")
            cols = list(dict.fromkeys([k for l in leads for k in l.keys()]))
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(leads)
            name = "leads_" + dt.date.today().isoformat() + ".csv"
            return self.send(200, "﻿" + buf.getvalue(), "text/csv; charset=utf-8",
                             {"Content-Disposition": f"attachment; filename={name}"})
        self.send(404, "not found", "text/plain")

    def do_POST(self):
        if not self.guard():
            return
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        if u.path == "/api/import":
            try:
                return self.json(import_rows(read_csv_text(decode(raw)), self.cfg))
            except ValueError as e:
                return self.json({"error": str(e)}, 400)
        body = json.loads(raw or b"{}")
        if u.path.startswith("/api/lead/"):
            lid = urllib.parse.unquote(u.path[len("/api/lead/"):])
            conn = db()
            keys = {s["key"] for s in self.cfg["statuses"]}
            for f in ("status", "assignee", "next_touch"):
                if f in body:
                    if f == "status" and body[f] not in keys:
                        return self.json({"error": "неизвестный статус"}, 400)
                    conn.execute(f"UPDATE leads SET {f}=?, updated_at=? WHERE id=?", (body[f], now(), lid))
            if body.get("note"):
                conn.execute("INSERT INTO notes(lead_id,author,text,created_at) VALUES(?,?,?,?)",
                             (lid, body.get("author", ""), body["note"], now()))
                conn.execute("UPDATE leads SET updated_at=? WHERE id=?", (now(), lid))
            conn.commit()
            return self.json({"ok": True})
        self.send(404, "not found", "text/plain")


def main():
    ap = argparse.ArgumentParser(description="Мини-CRM под гипотезу")
    ap.add_argument("--import", dest="imp", help="загрузить CSV")
    ap.add_argument("--demo", action="store_true", help="загрузить вымышленные компании")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0, чтобы открыть доступ из сети (задайте password)")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    cfg = load_config()
    try:
        if a.demo:
            p = os.path.join(HERE, "demo.csv")
            make_demo(p)
            import_file(p, cfg)
            return
        if a.imp:
            import_file(a.imp, cfg)
            return
    except (ValueError, OSError) as e:
        raise SystemExit(f"Файл не загружен: {e}")
    if a.host != "127.0.0.1" and not cfg.get("password"):
        print("Внимание: доступ из сети без пароля. Задайте password в config.json.")
    H.cfg = cfg
    print(f"Открыть: http://{'localhost' if a.host == '127.0.0.1' else a.host}:{a.port}  (остановить: Ctrl+C)")
    ThreadingHTTPServer((a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
