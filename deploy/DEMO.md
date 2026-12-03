# Демонстрация без ключей провайдеров

Выпуск по ВДКН собирается из сохранённых ответов источников. Ключи Groq и Tavily не нужны, запросов к медицинским источникам нет, модель не вызывается. В выпуск попадают только записи из `backend/data/demo/manifest.vdkn.json`: 21 запись ClinicalTrials.gov, 7 заявок Drugs@FDA и одна страница реестра jRCT с двумя событиями, внесёнными вручную. Поиск не исчерпывающий, поэтому статус выпуска — «частичный», а ограничения перечислены в самом выпуске.

## Запуск в Docker

Нужны Docker с Compose 2.24.4 или новее. Команды выполняются из корня репозитория.

1. Секреты приложения (пять случайных строк, ключи провайдеров не запрашиваются).

   Windows:

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\init-secrets.ps1 -Replay
   ```

   Linux и macOS:

   ```bash
   mkdir -m 700 secrets
   for name in postgres_admin_password postgres_password jwt_secret_key redis_password ai_service_token; do
     openssl rand -hex 32 > "secrets/$name" && chmod 444 "secrets/$name"
   done
   ```

2. Сборка и запуск. Манифест и контрольный набор подключает `compose.demo.yaml`.

   ```bash
   docker compose -f compose.yaml -f compose.demo.yaml up -d --build
   docker compose -f compose.yaml -f compose.demo.yaml ps -a
   ```

   Служба `migrate` должна завершиться с кодом 0, остальные — перейти в состояние healthy.

3. Учётная запись. Пароль вводится скрыто и нигде не сохраняется.

   ```bash
   docker compose -f compose.yaml -f compose.demo.yaml exec backend python -m scripts.create_admin --username admin
   ```

4. Выпуск с сегодняшней датой среза. Команда входит под созданной учётной записью, запускает выпуск, ждёт завершения и печатает число кандидатов, событий и показатели контрольного набора.

   ```bash
   docker compose -f compose.yaml -f compose.demo.yaml exec backend python -m scripts.demo_release --username admin
   ```

5. Интерфейс: http://127.0.0.1:8080/admin/login. Готовый выпуск виден в списке запусков. Тот же выпуск можно создать и из интерфейса: заболевание «Врождённая дисфункция коры надпочечников», период с 01.01.2024, дата среза — сегодня.

Чтобы сохранить выпуск в файл, добавьте к команде шага 4 `--export /tmp/release-vdkn.json` и заберите файл командой `docker compose -f compose.yaml -f compose.demo.yaml cp backend:/tmp/release-vdkn.json .`.

## Запуск без Docker

Нужны PostgreSQL с расширением `vector`, Redis, Python 3.12 и `uv`. В каталоге `backend` задайте в каждом терминале одни и те же переменные и выполните команды.

```bash
export DATABASE_URL='postgresql+psycopg://<пользователь>:<пароль>@127.0.0.1:5432/<база>'
export REDIS_URL='redis://127.0.0.1:6379/0'
export JWT_SECRET_KEY="$(openssl rand -hex 32)"   # одно значение на все терминалы
export PIPELINE_FACTORY=radar.pipeline.executor:factory
export PIPELINE_OFFLINE=true PIPELINE_BROWSER_SEARCH=false
export PIPELINE_MANIFEST="$PWD/data/demo/manifest.vdkn.json"
export PIPELINE_BENCHMARK="$PWD/data/pipeline/benchmark.draft.json"
export PGTZ=UTC   # даты в выпуске пишутся в UTC, как в Docker

uv sync --locked
uv run alembic upgrade head
uv run python -m scripts.seed_dictionaries --apply
uv run python -m scripts.create_admin --username admin
uv run uvicorn radar.main:app --host 127.0.0.1 --port 8000 --no-access-log   # терминал 1
uv run python -m scripts.run_worker                                          # терминал 2
uv run python -m radar.worker.reconciler                                     # терминал 3
uv run python -m scripts.demo_release --username admin --export pipeline-output/demo/release-vdkn.json
```

## Что должно получиться

Контрольный прогон 03.12.2026 сохранён в `backend/pipeline-output/demo/release-vdkn.json` (каталог `pipeline-output` не входит в git и передаётся вместе с архивом проекта). В нём четыре кандидата (atumelnant, crinecerfont, tildacerfont, NBIP-01435) и 18 событий, включая два одобрения FDA от 13.12.2024 по заявкам NDA218808 и NDA218820. Подкожный гидрокортизон кандидатом не выведен и указан в ограничениях. В `statistics.quality` записано сравнение с черновым контрольным набором: он не подписан экспертом, поэтому цифры пригодны только для диагностики.

При запуске в другой день число событий может измениться только из-за границ периода: записи источников в манифесте зафиксированы.

## Как пересобрать манифест

Манифест собирается из каталога сохранённых ответов, сеть не используется.

```bash
cd backend
uv run python -m scripts.build_demo_manifest <каталог> --output data/demo/manifest.vdkn.json
```

В каталоге ожидаются `ctgov/NCT*.json` (записи API v2 ClinicalTrials.gov), `fda/*.json` (ответы openFDA), `fetched_at.txt` (время выгрузки, UTC) и страницы реестров, перечисленные в `data/demo/manual.vdkn.json`. Для каждой записи в манифест пишутся дата выгрузки, способ получения и хеш содержимого. Из записей ClinicalTrials.gov перед включением удаляются имена и контакты исследователей (страна, город, учреждение и статус площадки остаются); хеш считается от сохранённого содержимого, а способ получения это прямо называет. Флаг `--keep-contacts` оставляет записи без изменений. Ручные события проверяются теми же правилами, что и при выпуске: цитата должна дословно встречаться в сохранённом тексте страницы. Отметка проверяющего в манифесте прямо говорит, что экспертной сверки не было.
