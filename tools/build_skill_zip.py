#!/usr/bin/env python3
"""Собирает архив навыка baza-pod-gipotezu для claude.ai вместе с мини-CRM.

Код мини-CRM хранится в одном месте, в lead-base-template/. В архив он попадает
внутрь навыка, в папку baza-pod-gipotezu/assets/crm/.

    python3 tools/build_skill_zip.py   # -> baza-pod-gipotezu.zip в корне репозитория

Запускайте после каждой правки навыка или мини-CRM и коммитьте архив вместе с правкой.
"""
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = "baza-pod-gipotezu"
CRM_FILES = ["server.py", "index.html", "config.json", "example.csv", "README.md"]
SKIP_NAMES = {".DS_Store", "leads.db", "demo.csv", "__pycache__"}


def main():
    out = os.path.join(ROOT, SKILL + ".zip")
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(os.path.join(ROOT, SKILL)):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_NAMES)
            for f in sorted(files):
                if f in SKIP_NAMES or f.endswith((".db", ".pyc")):
                    continue
                path = os.path.join(base, f)
                z.write(path, os.path.relpath(path, ROOT))
                n += 1
        for f in CRM_FILES:
            z.write(os.path.join(ROOT, "lead-base-template", f), f"{SKILL}/assets/crm/{f}")
            n += 1
    print(f"{out}: {n} файлов")


if __name__ == "__main__":
    main()
