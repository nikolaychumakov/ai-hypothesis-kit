# Тестовый прогон: пищевые производители, B2B-кабинет и маркетплейсы

Навык прогнан на вымышленной гипотезе: «региональные производители продуктов, которые растут и принимают заказы магазинов вручную, купят аудит каналов продаж за 60 тыс., а затем B2B-кабинет и выгрузку на маркетплейсы». Все компании выдуманы (домены `.example`), реальные данные не собирались.

| Файл | Что |
|---|---|
| [dialog.md](dialog.md) | диалог: интервью, сводка, итоговые сообщения навыка |
| [pishcheprom-b2b/plan.md](pishcheprom-b2b/plan.md) | план базы: цель недели, источники, актуальность, обогащение, почта, отбор, перенос в amoCRM, риски |
| [pishcheprom-b2b/score_report.txt](pishcheprom-b2b/score_report.txt) | отчет `score.py`: первая версия весов с перекосом и исправленная |
| `pishcheprom-b2b/scoring_v1.json`, `scoring.json` | веса до и после правки |
| `pishcheprom-b2b/companies.csv`, `scored.csv` | вымышленная база (300 компаний) и результат отбора |
| `pishcheprom-b2b/crm/config.json` | настройка мини-CRM под эту гипотезу |
| [tasks_sales.md](pishcheprom-b2b/tasks_sales.md), [tasks_marketing.md](pishcheprom-b2b/tasks_marketing.md) | задачи отделам |
| [checklist.md](pishcheprom-b2b/checklist.md) | чек-лист уроков под гипотезу |
| `gen_companies.py` | генератор вымышленной базы |

## Повторить
Из папки `baza-pod-gipotezu`:
```bash
python3 scripts/score.py examples/test-run/pishcheprom-b2b/companies.csv examples/test-run/pishcheprom-b2b/scoring_v1.json scored_v1.csv
```
```bash
python3 scripts/score.py examples/test-run/pishcheprom-b2b/companies.csv examples/test-run/pishcheprom-b2b/scoring.json scored.csv
```
Посмотреть в мини-CRM: скопируйте папку [lead-base-template](../../../lead-base-template/) в отдельное место, замените в ней `config.json` на файл из `pishcheprom-b2b/crm/`, затем в этой папке `python3 server.py --import <путь к scored.csv>` и `python3 server.py`.

Признаки с датами в примере посчитаны на 30.11.2026 (колонка `vacancy_days`), поэтому результат одинаков в любой день.
