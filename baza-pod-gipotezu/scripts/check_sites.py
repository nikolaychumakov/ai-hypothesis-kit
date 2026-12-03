#!/usr/bin/env python3
"""Проверка актуальности: жив ли сайт компании прямо сейчас.

    python3 check_sites.py companies.csv sites.csv [--column domain] [--workers 10]

Для каждого домена: есть ли домен в DNS, открывается ли сайт, куда ведет редирект, заголовок страницы,
похоже ли на заглушку. Добавляет колонки:
  site_now      работает / заглушка / переехал / не открывается / домена нет / проверить руками
  http_code     код ответа
  final_url     адрес после редиректов
  site_title    заголовок страницы
  checked_at    когда проверили

Честные правила: один запрос на домен (https, при неудаче http), без повторов и обхода защиты.
Если сайт отвечает 403/429 или просит капчу, ставим «проверить руками» и идем дальше.
Скрипт возобновляемый: домены, уже записанные в выходной файл, пропускаются.
Только стандартная библиотека Python 3.9+.
"""
import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import html
import os
import re
import socket
import ssl
import urllib.error
import urllib.request

UA = "Mozilla/5.0 (compatible; site-availability-check/1.0)"
STUB_WORDS = [
    "сайт временно недоступен", "сайт находится на техническом обслуживании", "ведутся технические работы",
    "домен продается", "домен продаётся", "домен припаркован", "this domain is for sale", "domain is parked",
    "under construction", "coming soon", "сайт в разработке", "website is under maintenance",
    "account suspended", "аккаунт заблокирован", "сайт заблокирован", "default web page", "index of /",
    "welcome to nginx", "apache2 default page", "it works!",
]
CAPTCHA_WORDS = ["captcha", "капча", "checking your browser", "ddos-guard", "проверка браузера", "cf-chl"]
CTX = ssl.create_default_context()
CTX_NOVERIFY = ssl._create_unverified_context()


def norm_domain(v):
    v = (v or "").strip().lower()
    v = re.sub(r"^https?://", "", v).split("/")[0].split("?")[0]
    return v[4:] if v.startswith("www.") else v


def fetch(url, verify=True):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.5"})
    with urllib.request.urlopen(req, timeout=12, context=CTX if verify else CTX_NOVERIFY) as r:
        body = r.read(200_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
        return r.status, r.geturl(), body


def check(domain):
    res = {"site_now": "", "http_code": "", "final_url": "", "site_title": "",
           "checked_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    if not domain:
        res["site_now"] = "проверить руками"
        return res
    try:
        socket.getaddrinfo(domain, 443)
    except socket.gaierror:
        try:
            socket.getaddrinfo("www." + domain, 443)
        except socket.gaierror:
            res["site_now"] = "домена нет"
            return res
    code = url = body = None
    for u, verify in ((f"https://{domain}/", True), (f"https://{domain}/", False), (f"http://{domain}/", True)):
        try:
            code, url, body = fetch(u, verify)
            break
        except urllib.error.HTTPError as e:
            code, url = e.code, u
            body = e.read(50_000).decode("utf-8", "replace") if e.fp else ""
            break
        except ssl.SSLError:
            continue
        except Exception:
            continue
    if code is None:
        res["site_now"] = "не открывается"
        return res
    res["http_code"], res["final_url"] = code, url
    m = re.search(r"<title[^>]*>(.*?)</title>", body or "", re.S | re.I)
    title = html.unescape(re.sub(r"\s+", " ", m.group(1)).strip())[:150] if m else ""
    res["site_title"] = title
    low = (body or "").lower()
    final_host = norm_domain(url)
    if code in (401, 403, 429) or any(w in low for w in CAPTCHA_WORDS):
        res["site_now"] = "проверить руками"
    elif code >= 500 or code == 404:
        res["site_now"] = "не открывается"
    elif final_host and final_host != domain and not final_host.endswith("." + domain):
        res["site_now"] = "переехал"
    elif any(w in low for w in STUB_WORDS) or len(re.sub(r"<[^>]+>", "", low).strip()) < 300:
        res["site_now"] = "заглушка"
    else:
        res["site_now"] = "работает"
    return res


def main():
    ap = argparse.ArgumentParser(description="Жив ли сайт компании")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--column", default="domain")
    ap.add_argument("--workers", type=int, default=10, help="сколько сайтов проверять одновременно (это разные сайты, не один)")
    a = ap.parse_args()
    with open(a.src, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or a.column not in rows[0]:
        raise SystemExit(f"В файле нет колонки {a.column}")
    extra = ["site_now", "http_code", "final_url", "site_title", "checked_at"]
    fields = list(rows[0].keys()) + [c for c in extra if c not in rows[0]]
    done = set()
    if os.path.exists(a.dst):
        with open(a.dst, encoding="utf-8-sig", newline="") as f:
            done = {r[a.column] for r in csv.DictReader(f)}
    todo = [r for r in rows if r[a.column] not in done]
    print(f"Всего {len(rows)}, уже проверено {len(done)}, осталось {len(todo)}")
    new_file = not os.path.exists(a.dst)
    stat = {}
    with open(a.dst, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new_file:
            w.writeheader()
        with cf.ThreadPoolExecutor(a.workers) as ex:
            futs = {ex.submit(check, norm_domain(r[a.column])): r for r in todo}
            for i, fu in enumerate(cf.as_completed(futs), 1):
                r = futs[fu]
                r.update(fu.result())
                stat[r["site_now"]] = stat.get(r["site_now"], 0) + 1
                w.writerow(r)
                if i % 100 == 0:
                    f.flush()
                    print(f"  {i}/{len(todo)} {stat}")
    print("Итог:", stat)


if __name__ == "__main__":
    main()
