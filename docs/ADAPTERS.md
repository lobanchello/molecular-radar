# Источники и сбор медицинских данных

Основа: ветка `backend-task-queue`, SHA `683d139ca38a7017f804ea71bcbf68b0a631b4fd`, и командный справочник «Радар молекул — справочники и биологический блок», редакция 2 от 29.11.2026. Слой добавляется без миграций, без новых зависимостей и без изменений API/ACL/worker. Реальный клинический pipeline и LLM на следующем этапе. Не включайте тестовый executor в рабочей БД.

## Установка

Из корня репозитория (PowerShell), если `backend-task-queue` уже влит в `main`:

```powershell
git switch main
git pull origin main
git switch -c backend-source-adapters
```

Иначе создайте ветку от `backend-task-queue`. Распакуйте архив и найдите установщик:

```powershell
$adapters = (Get-ChildItem "$HOME\Downloads" -Recurse -Filter apply_adapters.py | Select-Object -First 1).DirectoryName
Test-Path "$adapters\apply_adapters.py"
uv run --no-project --python 3.12 python "$adapters\apply_adapters.py" . --check --patch "$adapters\radar_adapters.patch"
git apply --check "$adapters\radar_adapters.patch"
git apply "$adapters\radar_adapters.patch"
git status --short
cd backend
uv sync
uv run ruff check src/radar/adapters src/radar/normalization src/radar/pipeline src/radar/core/http.py scripts tests --fix
uv run ruff format src/radar/adapters src/radar/normalization src/radar/pipeline src/radar/core/http.py scripts tests
uv run alembic current
uv run alembic check
uv run pytest -v -rs
```

Миграция 0004 остаётся последней. Установщик только добавляет новые файлы, проверяет наличие очереди и не перезаписывает существующий код. Если возник конфликт, не используйте `git apply --reject` вслепую. Патч не должен включать `.env`, токены или секреты.

## Справочники

`backend/data/dictionaries` содержит disease queries, термины на 4 языках, классификаторы, reference-алиасы, идентификаторы веществ и коэффициенты биомаркеров. Seed загружает две основные болезни и канонические источники (имя `Source.name` служит ключом Registry). Уже существующие строки НЕ обновляет и НЕ включает отключённые источники. Проверьте прежние имена в БД на семантические дубликаты; при необходимости согласуйте вручную. Подтипы/классификаторы остаются в JSON до этапа клинических когорт; новые ORM-поля для них не создаются. Алиасы имеют `requires_review=true`, `verified=false`: командный справочник не является независимо проверенным первичным источником. Молекулы не вставляются в `candidates`, чтобы не создать фиктивные результаты поиска. `tests/fixtures/golden_dataset/team_reference.json` содержит 27 строк событий и 7 исследований в исходной формулировке, включая спорные сведения. Не включать этот набор в LLM prompts при оценке качества. Это не production evidence.

```powershell
uv run python -m scripts.seed_dictionaries
uv run python -m scripts.seed_dictionaries --apply
uv run python -m scripts.seed_dictionaries --apply
```

Скрипт — локальная административная операция с учётными данными БД, не публичный API. Повторный запуск не перезаписывает данные. Проверить SQL в pgAdmin:

```sql
SELECT id, name, name_en, subtype, version FROM diseases ORDER BY name;
SELECT id, name, country, kind, access_method, enabled FROM sources ORDER BY name;
```

## Live smoke: без БД и Redis

```powershell
uv run python -m scripts.check_adapter clinicaltrials --id NCT04490915
uv run python -m scripts.check_adapter clinicaltrials --query 'congenital adrenal hyperplasia'
$env:RADAR_NCBI_EMAIL = 'your-team-contact@example.com' # заменить реальным рабочим контактным адресом
uv run python -m scripts.check_adapter pubmed --query 'congenital adrenal hyperplasia'
uv run python -m scripts.check_adapter fda --query crinecerfont
uv run python -m scripts.check_adapter pubchem --id 5282340
```

NCBI: используйте реальный контактный адрес и tool согласно правилам сервиса. `RADAR_NCBI_EMAIL` задаётся переменной процесса, не добавляется в основной `.env` (Settings запрещает неизвестные ключи). Ключ NCBI не требуется при небольшом числе запросов. Пример не требует платной подписки. Результат выводит IDs, ссылки, заголовки, точность дат и признак следующей страницы, а не клиническую оценку. Не ожидайте исторический счётчик 203 в текущей выдаче: реестры меняются. Smoke не обращается к БД. Если API недоступен, проверьте сеть и SSL; не отключайте проверку сертификатов.

Ссылки на документацию: https://clinicaltrials.gov/data-api/api ; https://www.ncbi.nlm.nih.gov/books/NBK25499/ ; https://www.ncbi.nlm.nih.gov/home/about/policies/ ; https://open.fda.gov/apis/drug/drugsfda/ ; https://open.fda.gov/apis/query-parameters/ ; https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest .

## Контракты и потоки

- `adapters`: `SourceAdapter`, `SearchQuery`, `SearchPage`, `RawSourceRecord`, `AdapterCapabilities`, конкретные реализации и Registry. `fetch` проверяет ID. Только реальные публичные API для CT.gov, PubMed, FDA, PubChem. Остальные — явный ручной импорт. Никаких ORM/LLM-вызовов из адаптеров.
- `core/http.py`: HTTPS, allowlist, запрет redirects, `httpx.AsyncClient`, максимум 16 MB декодированного ответа, 250 HTTP-попыток (включая повторы) на экземпляр клиента, до 3 попыток запроса, backoff и Retry-After. Пулы и ограничения хостов общие между задачами одного event loop при стандартных настройках. При масштабировании на несколько worker-процессов/IP необходим распределённый limiter (например, Redis), иначе суммарная квота может быть превышена. На MVP используйте один процесс. 2 запросa/с NCBI, 1/с FDA — консервативные настройки, не гарантия соблюдения суточных лимитов провайдеров. NCBI ESearch ограничен 10 000 записями. Реальные лимиты можно менять позже. HTTP-ретраи короткие; если все источники временно недоступны, внешний retry передаётся очереди.
- `pipeline/search_planner.py`: использует frozen disease_dictionary из Run.parameters, широкий поиск CT.gov/PubMed, FDA/PubChem только после появления списка молекул. Не фильтрует реестр по дате начала исследования: иначе теряются опубликованные позднее результаты. Фильтры периода, страны, фаз и событий будут применяться на уровне подтверждённых наблюдений в полном pipeline, не по простому совпадению имени заболевания. 30 молекул на enrichment, 500 записей/запрос, до 100 страниц; лимиты отражаются в coverage.
- `pipeline/collector.py`: дедупликация идентификаторов на уровне запроса, обнаружение повторного курсора и неполной выдачи. `collection_stage.collect_run(attempt, registry, molecule_terms=..., manual_record_ids=...)` вызывает ImportService в короткой транзакции `attempt.transaction()`. Только выбранные источники. Существующий SHA256 и уникальный ключ `(source_id,external_id,content_hash)` обеспечивают идемпотентность, время загрузки не включено в хеш. `fetched_at` = реальное время сохранения БД, не фальсифицируется. Сбор сохраняет полные ответы источников (CT JSON, PubMed XML отдельных статей, FDA/PubChem JSON), но не следует отправлять полные raw-данные с контактами исследователей в LLM; на следующем этапе выбираем минимально необходимые текстовые фрагменты. PubMed предоставляет библиографическую запись и аннотацию, не гарантирует полный текст.
- `normalization`: typed StudyObservation, исходные комбинированные фазы, группы, вмешательства, определения конечных точек с ключом от хеша определения, site status отдельно от overall status, даты со структурой и raw precision, результаты в исходной структуре. Не превращаем любое вмешательство experimental arm в investigational препарат: неизвестную роль проверяет агент/эксперт. Placebo не становится молекулой-кандидатом. FDA submissions являются наблюдениями действий, а не автоматически доказанными одобрениями по конкретному показанию. PubMed отмечает упомянутые NCT (связь ещё нужно подтвердить). `identifiers` — точное сравнение известных alias/ID и выдача списка возможных кандидатов, не автоматический merge. `biomarkers` использует Decimal, сохраняйте исходные единицы и значения. Конверсия концентраций не конвертирует дозу мг/сут в мг/м²/сут без дополнительной информации.
- `SourceRun.details` содержит query logs, `complete`, `total`, pages, raw/eligible count, предупреждения и версию адаптера. `found` для частичной выборки означает только фактически полученные записи; неполнота явная. `no_matches` только для успешной пустой выдачи текущего запроса. Для отсутствующего импорта — `not_checked`, источник unavailable. Ручной пакет — partial. Наличие записи в реестре не доказывает клиническое событие.

### Исторические срезы

Текущая версия записи не доказывает, что все её поля были доступны в прошлом. `observed_at` проверяет реальный `fetched_at` и даты публикации/обновления; грубые даты используют конец соответствующего периода для консервативной проверки, raw precision сохраняется. Старый срез при обращении к текущим API всегда имеет явное ограничение по покрытию, даже если API вернул 0. Существующий frozen snapshot повторно используется без сетевых запросов, только с выбранными source IDs; авторизацию и владение проверяет существующий RunService.create. Полноценный поиск архивных версий и доказательный `archive_verifier` для reconstructed snapshot НЕ реализованы: нужен архивный экспорт/документ с проверяемой датой доступности и содержимым. Не импортировать таблицу биологов как якобы fetched в 2024 году. В тестовом pipeline старый срез может быть пустым, что является корректным поведением защиты от temporal leakage, но не полноценной исторической реконструкцией. Сбор точных старых версий из локального хранилища и разрешение нескольких версий на один external_id при построении отчёта — часть следующего этапа pipeline.

### Ручной импорт

См. `backend/data/imports/README.md`. Существующий admin-only `POST /api/v1/imports` остаётся доступен; `scripts.import_source_batch` использует ту же валидацию при локальной административной операции. Только разрешённые документы/выгрузки. Для подключения к collector нужен операторский manifest с конкретными record IDs для заболевания; не сканируем произвольно общую таблицу imports. Нет прямого доступа LLM к БД/URL пользователя. Автоматический PDF/OCR/HTML parser не включён, для MVP текст извлекается заранее в разрешённом порядке. Новый источник можно добавить реализацией протокола и регистрацией в Registry; для других компаний используйте отдельные канонические ключи/источники, не смешивайте издателей под одним Source ID.

## Сквозная проверка Taskiq — только тестовая БД

Остановите другие процессы API/worker/reconciler, чтобы порты метрик и DB не конфликтовали. Не используйте основной `.env` для тестовых override. Подготовьте отдельную `molecule_radar_test` и задайте переменные в одном PowerShell:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://postgres:YOUR_URL_ENCODED_PASSWORD@localhost:5432/molecule_radar_test'
$env:RADAR_CLINICAL_TEST_DATABASE_URL = $env:DATABASE_URL
$env:REDIS_DB = '15'
$env:QUEUE_NAME = 'radar:test:collection'
$env:QUEUE_GROUP = 'radar-test-collection-workers'
$env:QUEUE_SMOKE_ENABLED = 'true'
$env:PIPELINE_FACTORY = 'scripts.collection_smoke_pipeline:factory'
$env:DOCS_ENABLED = 'true'
```

Если `REDIS_URL` задан в `.env`, он переопределяет REDIS_DB; безопасно задайте отдельный test `REDIS_URL` или уберите override после проверки. Используйте изолированный Redis DB/queue. Для ручных записей при необходимости задайте `$env:RADAR_MANUAL_MANIFEST = 'C:\path\manifest.json'` только для доверенного файла. Не коммитьте его.

```powershell
uv run alembic upgrade head
uv run python scripts/create_admin.py --username admin
uv run python -m scripts.seed_dictionaries --apply
uv run pytest -v -rs tests/test_adapter_storage_postgresql.py
Start-Process powershell -ArgumentList '-NoExit','-Command','uv run uvicorn radar.main:app --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop --no-access-log'
Start-Process powershell -ArgumentList '-NoExit','-Command','uv run python -m scripts.run_worker'
Start-Process powershell -ArgumentList '-NoExit','-Command','uv run python -m radar.worker.reconciler'
```

Через Swagger `/docs` авторизуйтесь admin или researcher, получите реальные UUID из `GET /diseases` и `GET /sources`. Создайте `POST /runs`: disease_id ВДКН, source_ids только `clinicaltrials` и `pubmed`, period_start не позже period_end, period_end=as_of=сегодня по UTC, countries `["US","JP","CN"]`, event_kinds `["protocol_published","final_results"]`. `RunService.create` вернёт 202; polling GET `/runs/{id}` и `/runs/{id}/sources`. Test-only executor ограничивает поиск 25 записями на запрос и возвращает `partial`, stage `collection_test_only`, с raw records и пустыми clinical arrays. Это проверка инфраструктуры, не готовый отчёт. При недоступности обоих API возможны повторные попытки/failed. FDA/PubChem проверяйте отдельной командой smoke до интеграции enrichment в pipeline.

```sql
SELECT id, status, attempt_count, statistics, errors FROM runs ORDER BY created_at DESC;
SELECT source_id, status, records_count, details FROM source_runs ORDER BY started_at DESC NULLS LAST;
SELECT source_id, external_id, COUNT(*) AS versions FROM source_records GROUP BY source_id, external_id ORDER BY versions DESC;
```

Повторите запуск и убедитесь, что неизменившиеся записи не размножаются, а реальные изменения порождают новую версию. Проверьте `as_of=2024-11-30` с соответствующим периодом: запись, загруженная сейчас, не должна попасть в доказательную часть старого среза. Исторический отчёт пока не готов. Test-only executor всегда ограничен `*_test` с совпадающим `RADAR_CLINICAL_TEST_DATABASE_URL`. Не используйте его в основной БД. После завершения закройте дочерние тестовые процессы, затем новый PowerShell восстановит исходную конфигурацию. Не сохраняйте test DATABASE_URL в рабочий `.env`.

## Следующий этап

AI Service, затем production PipelineExecutor: normalized observations → проверка доказательств → дедупликация на уровне domain entity → event/date/country filters → ранжирование/досье → frozen RunOutput. Сейчас доменные сущности не создаются и не объединяются автоматически. Для AI передавать только необходимые записи и доказательные фрагменты, использовать контролируемые инструменты, scope текущего run/attempt, лимиты и защиту от prompt injection. Не передавать golden_dataset как подсказку на тесте. После реализации подключить `PIPELINE_FACTORY` к production factory и провести E2E.
