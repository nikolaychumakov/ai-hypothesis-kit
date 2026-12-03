#!/usr/bin/env python3
"""Проверка email перед рассылкой: без отправки писем и без подключения к чужим почтовым серверам.

    python3 check_email.py companies.csv checked.csv [--column email] [--resolver cloudflare|google]

Что проверяет по каждому адресу:
  1. синтаксис;
  2. есть ли у домена почтовые записи (MX) через публичный DNS (DNS-over-HTTPS);
  3. «нулевой» MX (домен явно не принимает почту);
  4. тип адреса: общий ящик компании (info@, sales@) или похоже на личный (ivanov@), бесплатная почта.

Колонки на выходе:
  email_ok      адреса, которые прошли проверку (через «; »)
  email_status  ok / no_mx / null_mx / no_domain / bad_syntax / empty / dns_error
  email_kind    role (общий ящик) / personal (похоже на сотрудника: это персональные данные) / free (бесплатная почта)
  email_mx      почтовые серверы домена (видно, где живет почта: свой сервер, Яндекс, Google, тот же хостинг, что и сайт)

Что скрипт НЕ делает и почему: не «стучится» на почтовый сервер с вопросом «есть ли такой ящик» (SMTP RCPT).
Так делают некоторые сервисы, но с обычного компьютера это быстро приводит к блокировке вашего IP и домена.
Если нужна проверка ящиков до конкретного адреса, используйте платный сервис проверки (см. references/email_check.md).
В DNS уходят только домены, без адресов. Только стандартная библиотека Python 3.9+.
"""
import argparse
import csv
import json
import re
import time
import urllib.parse
import urllib.request

RESOLVERS = {
    "cloudflare": "https://cloudflare-dns.com/dns-query?name={}&type={}",
    "google": "https://dns.google/resolve?name={}&type={}",
}
EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$", re.I)
ROLE = {"info", "sales", "office", "zakaz", "order", "orders", "shop", "mail", "admin", "support", "manager", "hello",
        "contact", "contacts", "opt", "buh", "secretary", "reception", "service", "post", "market", "marketing",
        "help", "client", "clients", "partner", "partners", "tender", "snab", "dealer", "b2b", "sale", "director"}
FREE = {"mail.ru", "bk.ru", "list.ru", "inbox.ru", "internet.ru", "yandex.ru", "ya.ru", "yandex.com", "gmail.com",
        "rambler.ru", "outlook.com", "hotmail.com", "icloud.com", "yahoo.com", "me.com", "proton.me"}
CACHE = {}


def doh(name, rtype, resolver):
    url = RESOLVERS[resolver].format(urllib.parse.quote(name), rtype)
    req = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(1 + attempt)
    return None


def domain_status(domain, resolver):
    if domain in CACHE:
        return CACHE[domain]
    d = doh(domain, "MX", resolver)
    if d is None:
        res = ("dns_error", "")
    elif d.get("Status") == 3:
        res = ("no_domain", "")
    else:
        mx = [a["data"] for a in d.get("Answer", []) if a.get("type") == 15]
        hosts = sorted({m.split()[-1].rstrip(".") for m in mx})
        if hosts == [""] or any(m.strip() in ("0 .", "0") for m in mx):
            res = ("null_mx", "")
        elif hosts:
            res = ("ok", ", ".join(hosts))
        else:
            res = ("no_mx", "")
    CACHE[domain] = res
    time.sleep(0.05)
    return res


def kind(email):
    local, dom = email.split("@", 1)
    if dom in FREE:
        return "free" if local.split(".")[0] in ROLE else "personal"
    return "role" if re.split(r"[._\-+0-9]", local)[0] in ROLE else "personal"


def check_cell(cell, resolver):
    emails = [e.strip().lower() for e in re.split(r"[;,\s]+", cell or "") if e.strip()]
    if not emails:
        return {"email_ok": "", "email_status": "empty", "email_kind": "", "email_mx": ""}
    ok, statuses, kinds, mxs = [], [], [], []
    for e in dict.fromkeys(emails):
        if not EMAIL_RE.match(e):
            statuses.append("bad_syntax")
            continue
        st, mx = domain_status(e.split("@", 1)[1], resolver)
        statuses.append(st)
        if st == "ok":
            ok.append(e)
            kinds.append(kind(e))
            mxs.append(mx)
    best = "ok" if ok else statuses[0]
    return {"email_ok": "; ".join(ok), "email_status": best, "email_kind": "; ".join(dict.fromkeys(kinds)),
            "email_mx": "; ".join(dict.fromkeys(mxs))}


def main():
    ap = argparse.ArgumentParser(description="Проверка email без отправки писем")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--column", default="email")
    ap.add_argument("--resolver", default="cloudflare", choices=RESOLVERS)
    a = ap.parse_args()
    with open(a.src, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or a.column not in rows[0]:
        raise SystemExit(f"В файле нет колонки {a.column}")
    extra = ["email_ok", "email_status", "email_kind", "email_mx"]
    fields = list(rows[0].keys()) + [c for c in extra if c not in rows[0]]
    stat = {}
    for i, r in enumerate(rows, 1):
        r.update(check_cell(r[a.column], a.resolver))
        stat[r["email_status"]] = stat.get(r["email_status"], 0) + 1
        if i % 200 == 0:
            print(f"  {i}/{len(rows)} {stat}")
    with open(a.dst, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    personal = sum(1 for r in rows if "personal" in r["email_kind"])
    print("Итог:", stat)
    if personal:
        print(f"Похоже на личные адреса сотрудников: {personal}. Это персональные данные (152-ФЗ): "
              f"в рассылку только после проверки оснований, см. references/legal.md")


if __name__ == "__main__":
    main()
