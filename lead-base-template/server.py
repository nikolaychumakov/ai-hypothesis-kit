#!/usr/bin/env python3
"""Отдельная база и воронка для отдела продаж под одну гипотезу.

Без зависимостей: только Python 3.9+ и SQLite из стандартной библиотеки.

    python3 server.py --demo              # создать demo.csv с вымышленными компаниями и загрузить
    python3 server.py --import leads.csv  # загрузить свой CSV (повторная загрузка обновляет поля, статусы не трогает)
    python3 server.py                     # открыть http://localhost:8787

Что показывать и по чему фильтровать, задается в config.json (см. README.md).
"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import random
import sqlite3
import sys
import base64
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "leads.db")
CONFIG = os.path.join(HERE, "config.json")
INDEX = os.path.join(HERE, "index.html")


def load_config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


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


def import_csv(path, cfg):
    key = cfg["key"]
    first_status = cfg["statuses"][0]["key"]
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or key not in rows[0]:
        sys.exit(f"В CSV нет колонки «{key}» (ключ из config.json)")
    conn = db()
    added = updated = 0
    for r in rows:
        lid = (r.get(key) or "").strip()
        if not lid:
            continue
        data = json.dumps(r, ensure_ascii=False)
        if conn.execute("SELECT 1 FROM leads WHERE id=?", (lid,)).fetchone():
            conn.execute("UPDATE leads SET data=? WHERE id=?", (data, lid))
            updated += 1
        else:
            conn.execute("INSERT INTO leads(id,data,status,updated_at) VALUES(?,?,?,?)", (lid, data, first_status, now()))
            added += 1
    conn.commit()
    print(f"Загружено: новых {added}, обновлено {updated}")


def make_demo(path):
    random.seed(7)
    industries = ["Автозапчасти", "Шины и диски", "Мебель", "Стройматериалы", "Инструмент", "Электрика", "Сантехника"]
    cities = ["Москва", "Санкт-Петербург", "Екатеринбург", "Казань", "Новосибирск", "Краснодар", "Самара"]
    cms = ["1С-Битрикс", "WordPress", "OpenCart", "Tilda", "своя"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["domain", "company", "segment", "industry", "city", "cms", "revenue_mln", "email_alive", "phone", "score"])
        for i in range(1, 301):
            ind = random.choice(industries)
            seg = "A" if ind in ("Автозапчасти", "Шины и диски") else random.choice(["B", "B", "E"])
            rev = random.choice(["", "", str(random.randint(20, 300)), str(random.randint(300, 900)), str(random.randint(900, 5000))])
            w.writerow([f"demo-shop-{i:03d}.example", f"ООО «Демо {i:03d}»", seg, ind, random.choice(cities),
                        random.choice(cms), rev, random.choice(["да", "да", "нет"]),
                        f"+7 900 000-{i:02d}-{i % 100:02d}"[:16], random.randint(3, 10)])
    print(f"Демо-данные: {path} (все компании вымышленные)")


def lead_dict(row, cfg):
    d = json.loads(row["data"])
    d.update(id=row["id"], status=row["status"], assignee=row["assignee"], next_touch=row["next_touch"],
             updated_at=row["updated_at"])
    return d


def matches(d, q, cfg):
    for col in cfg.get("filters", []):
        v = q.get(col)
        if v and str(d.get(col, "")) != v:
            return False
    for col in cfg.get("min_filters", []):
        v = q.get("min_" + col)
        if v:
            try:
                if float(d.get(col) or "nan") < float(v):
                    return False
            except ValueError:
                return False
    for k in ("status", "assignee"):
        if q.get(k) and d.get(k) != q[k]:
            return False
    s = (q.get("q") or "").lower()
    if s and not any(s in str(d.get(c, "")).lower() for c in cfg.get("search", [cfg["key"]])):
        return False
    return True


def all_leads(cfg):
    conn = db()
    return [lead_dict(r, cfg) for r in conn.execute("SELECT * FROM leads")]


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
            values = {c: sorted({str(l.get(c, "")) for l in leads if l.get(c, "") != ""}) for c in cfg.get("filters", [])}
            return self.json({"config": {k: v for k, v in cfg.items() if k != "password"}, "values": values,
                              "assignees": sorted({l["assignee"] for l in leads if l["assignee"]})})
        if u.path == "/api/leads":
            leads = [l for l in all_leads(cfg) if matches(l, {**q, "status": ""}, cfg)]
            counts = {}
            for l in leads:
                counts[l["status"]] = counts.get(l["status"], 0) + 1
            if q.get("status"):
                leads = [l for l in leads if l["status"] == q["status"]]
            sort = cfg.get("sort")
            if sort:
                def sk(l):
                    try:
                        return -float(l.get(sort) or 0)
                    except ValueError:
                        return 0
                leads.sort(key=sk)
            return self.json({"total": len(leads), "counts": counts, "items": leads[:500]})
        if u.path.startswith("/api/lead/"):
            lid = urllib.parse.unquote(u.path[len("/api/lead/"):])
            conn = db()
            r = conn.execute("SELECT * FROM leads WHERE id=?", (lid,)).fetchone()
            if not r:
                return self.json({"error": "нет такого"}, 404)
            notes = [dict(n) for n in conn.execute("SELECT * FROM notes WHERE lead_id=? ORDER BY id DESC", (lid,))]
            return self.json({"lead": lead_dict(r, cfg), "notes": notes})
        if u.path == "/api/export.csv":
            leads = [l for l in all_leads(cfg) if matches(l, q, cfg)]
            cols = list(dict.fromkeys([k for l in leads for k in l.keys()]))
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(leads)
            return self.send(200, "﻿" + buf.getvalue(), "text/csv; charset=utf-8",
                             {"Content-Disposition": "attachment; filename=leads.csv"})
        self.send(404, "not found", "text/plain")

    def do_POST(self):
        if not self.guard():
            return
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--import", dest="imp")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    cfg = load_config()
    if a.demo:
        p = os.path.join(HERE, "demo.csv")
        make_demo(p)
        import_csv(p, cfg)
        return
    if a.imp:
        import_csv(a.imp, cfg)
        return
    H.cfg = cfg
    print(f"Открыть: http://{a.host}:{a.port}")
    ThreadingHTTPServer((a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
