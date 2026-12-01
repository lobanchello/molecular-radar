# Molecule Radar — контракт REST API v1

**Статус:** проект для согласования frontend/backend · 29.11.2026  
**Стек:** FastAPI + Vue 3 + PostgreSQL; 29 таблиц, JWT-аутентификация, RBAC и ACL отчётов.  
**Основа:** ТЗ «Радар перспективных лекарственных молекул», разделы 3–11; «Проектирование БД — спецификация»; маршруты и сценарий с доски.

## 1. Общие соглашения

- Base URL: `/api/v1`. В таблицах ниже префикс опущен. Ресурсы во множественном числе, snake_case в JSON. UUID передаются строкой, даты — `YYYY-MM-DD`, время — ISO 8601 UTC. Денежные и другие точные decimal-значения — строками (`"1250.00"`), не float. Целые количества — JSON number.
- `GET` — чтение; `POST` — создание/команда; `PATCH` — частичное обновление. Отсутствующее поле не меняется, явный `null` допустим только для nullable-полей. Массив или объект, переданный в PATCH, заменяет соответствующее поле целиком. Неизвестные/серверные поля в запросе отклоняются.
- Списки: `limit` (default 20, 1..100), `offset` (default 0, >=0), ответ `{"items": [...], "total": 0, "limit": 20, "offset": 0}`. `total` — до пагинации, после фильтрации. Стабильная сортировка с ID как последним ключом. Пустая выдача — 200 с пустым массивом.
- Успех: 200 чтение/изменение/расчёт, 201 создание ресурса, 202 принята фоновая операция. Формат и HTTP-статусы ошибок приведены ниже.
- `id`, даты создания, нормализованные алиасы, fingerprint, хеш, статус исполнения, результаты вычислений задаёт сервер. `null` — неизвестно/не применимо согласно статусу claim; `0` — известный ноль. Пустой массив — известный пустой список, не автоматически «сведений нет».
- Автор/проверяющий определяется сервером из аутентифицированного пользователя. Все ресурсные маршруты требуют access JWT. CORS — точный origin Vue (например, `http://localhost:5173`).
- В примерах `<id>` и аналогичные обозначения — подставляемые UUID. Условные данные не являются фактической медицинской или экономической оценкой.

### Ошибки

Предлагаемый формат для согласования с frontend:

```json
{
  "code": "DISEASE_NOT_FOUND",
  "message": "Disease not found",
  "details": {"disease_id": "<id>"}
}
```

- `code` — обязательный стабильный машинный код в верхнем регистре. Клиент использует его для выбора сценария обработки.
- `message` — обязательное человекочитаемое сообщение для клиента.
- `details` — объект с публичными сведениями об ошибке или `null`. Ошибки валидации запроса используют код `VALIDATION_ERROR` и список `details.fields`. Каждый элемент содержит путь `field` (строки и индексы), код причины `code` и сообщение `message`. Путь может заканчиваться на ближайшем поле, объявленном в схеме, если дальше идут ключи из входных данных.
- 404 — отсутствующий ресурс или маршрут, 405 — недопустимый метод, 409 — конфликт состояния, версии или уникальности, 422 — нарушение бизнес-правил или валидации запроса, 503 — недоступность сервиса, 500 — непредвиденная ошибка. HTTP-исключения сохраняют исходный статус и относящиеся к нему заголовки, например `Allow`.
- Тело ответа содержит только публичные сведения. Входные значения, внутренние сообщения и трассировки в ответ не включаются. Для HTTP-статусов без тела сохраняется стандартное поведение протокола.

## 2. Справочник заболеваний — diseases

| Метод | URI | Вход | Выход |
|---|---|---|---|
| GET | `/diseases` | `q?`, пагинация | Page<Disease> |
| POST | `/diseases` | DiseaseCreate | 201 Disease |
| GET | `/diseases/{id}` | UUID | Disease |
| PATCH | `/diseases/{id}` | DiseasePatch | Disease |

**DiseaseCreate:** обязательные `name`, `name_en` (непустые строки); `subtype` (string/null, default null), `aliases` (массив объектов, default []), `related_terms` (массив поисковых терминов, default []), `search_queries` (словарь стабильный ключ адаптера → массив выражений, default {}), `checked_at` (datetime/null, default null). `language` — например `ru`, `en`, `ja`, `zh`; прочие допустимые языковые коды валидируются. Ключи адаптеров согласуются с `/sources` (см. §3).

**Disease:** те же поля + `id`, `version` (int >=1). **DiseasePatch:** любое редактируемое поле из DiseaseCreate, минимум одно; `expected_version` — обязательное целое >=1 для проверки конкурентных обновлений. `name`, `name_en`, `aliases`, `related_terms`, `search_queries` не принимают null. `[]` заменяет массив пустым, отсутствие поля сохраняет его.

Алиасы с `name` и `language` сохраняют совместимость. Новые поля алиаса: `kind` (`synonym`, `abbreviation`, `transliteration`), `verified` (default false), `requires_review` (default true), `source_record_id?` и `source_url?`. Связанный термин содержит также `relation`, его `kind` принимает `gene`, `enzyme`, `organ`, `molecule`, `other`; язык необязателен. `verified=true` требует источника. Подтверждённость и необходимость проверки поисковой однозначности независимы.

Пример PATCH:
```json
{
  "expected_version": 1,
  "aliases": [
    {"name": "ВДКН", "language": "ru"},
    {"name": "CAH", "language": "en"}
  ],
  "search_queries": {
    "clinicaltrials": ["Congenital adrenal hyperplasia"],
    "pubmed": ["Congenital adrenal hyperplasia AND treatment"]
  }
}
```

Сервер очищает пробелы, удаляет дубликаты внутри языка, не объединяет разные подтипы заболевания. Уникальность `(name_en, subtype)` с учётом NULL; при изменении словаря увеличивает `version` атомарно, конфликт версии — 409. `checked_at` отражает экспертную проверку, не время любого изменения. Неизменившийся запрос не увеличивает версию. При запуске копируется полный словарь и версия в `runs.parameters`, старые выпуски не меняются. Отдельных endpoints для синонимов нет. Для UI допустимо группировать `aliases` по языку, но на API передавать массив объектов — это форма исходной спецификации БД. Классификаторы пока не имеют отдельного поля: если понадобятся, расширить JSON/схему явно.

Таблицы: diseases, runs.

## 3. Источники и импорт

| Метод | URI | Вход | Выход |
|---|---|---|---|
| GET | `/sources` | `country?`, `kind?`, `enabled?`, пагинация | Page<Source> |
| GET | `/sources/{id}` | UUID | Source |
| POST | `/imports` | ImportRequest | 201 ImportResult |
| GET | `/source-records` | `run_id?`, `snapshot_id?`, `event_id?`, `source_id?`, пагинация | Page<SourceRecordSummary> |
| GET | `/source-records/{id}` | UUID | SourceRecordDetail |

`Source`: id, name, base_url, country (ISO alpha-2/null), kind (`registry`, `regulator`, `publication`, `patent`, `market`, `company`, `other`), access_method (`api`, `import`, `web`, `document`), enabled (bool), `adapter_key` (вычисляется из конфигурации сервера, не новый столбец). Реестры задаются seed/config; CRUD источников не нужен для MVP.

`ImportRequest`: `source_id`, `records` (непустой массив до 1000). Запись: `external_id`, `url`, `content` (обязательные), `title?`, `publisher?`, `published_at?`, `updated_at?`, `date_precision?` (объект), `raw_payload?` (JSON). Для MVP импорт JSON; преобразование CSV/XLSX в единый формат допустимо отдельным локальным инструментом. Для PDF оригинал необходимо сохранить при наличии файла; простой JSON-импорт текста не является архивом оригинала.

`ImportResult`: `source_id`, `inserted`, `duplicates`, `record_ids` (UUID[]). Валидация всей пачки перед записью, транзакция, хеш SHA-256 рассчитывается по согласованному оригиналу; повтор `(source_id,external_id,content_hash)` возвращает существующую запись. Новая версия — новая строка. Импорт сам по себе не публикует событие: нормализация и дедупликация происходят при запуске. Импортированные записи выбираются адаптером источника.

`SourceRecordSummary`: id, source_id, external_id, url, title, publisher, published_at, updated_at, fetched_at, date_precision, content_hash. Detail добавляет content и raw_payload; внутренний artifact_path не выдавать. Если одновременно передан snapshot_id, источники ограничиваются его составом. Для исторического просмотра предпочтительно run_id; доказательства берутся из замороженного выпуска, а не изменяемой связи.

Таблицы: sources, source_records, snapshot_records, event_records, source_runs.

## 4. Запуски и информационные срезы

| Метод | URI | Вход | Выход |
|---|---|---|---|
| POST | `/runs` | RunCreate | 202 RunAccepted |
| GET | `/runs` | `disease_id?`, `status?`, `snapshot_id?`, пагинация | Page<RunSummary> |
| GET | `/runs/{id}` | UUID | RunDetail |
| GET | `/runs/{id}/sources` | UUID | SourceRun[] |
| GET | `/snapshots` | `as_of?`, `kind?`, `disease_id?` (через runs), пагинация | Page<Snapshot> |
| GET | `/snapshots/{id}` | UUID | Snapshot |
| GET | `/snapshots/{id}/records` | UUID, пагинация | Page<SourceRecordSummary> |
| GET | `/snapshots/compare` | `from_run_id`, `to_run_id` | SnapshotComparison |

**RunCreate** (единый POST вместо `/runs/time=...`):

```json
{
  "disease_id": "<id>",
  "period_start": "2025-01-01",
  "period_end": "2026-11-29",
  "as_of": "2026-11-29",
  "source_ids": ["<id>"],
  "countries": ["US", "JP", "CN"],
  "event_kinds": ["protocol_published", "final_results", "approved"],
  "snapshot_id": null
}
```

Первые семь полей обязательны; `snapshot_id` опционален (null — новая загрузка; UUID — повторная обработка фиксированного среза). Массивы непустые, без повторов. `period_start <= period_end <= as_of <= текущая дата UTC`. Все ID существуют, источник enabled для новой загрузки. Страны — alpha-2. Для повторной обработки дата должна совпадать со срезом; источники и выбранное заболевание должны быть покрыты исходной загрузкой, иначе 409. Для строгого воспроизведения исходного выпуска повторно использовать сохранённые версии словаря и правил, а не актуальные значения; отличающаяся версия — отдельный запуск с явной отметкой. LLM-извлечение при воспроизведении берётся из сохранённых данных, не вызывается заново.

**RunAccepted:** `{"id":"<id>","status":"pending"}`; сервер сначала сохраняет запуск и затем передаёт фоновому исполнителю. Фронт polling `GET /runs/{id}` каждые 2–3 сек до конечного статуса.

**RunSummary:** id, disease_id, snapshot_id (nullable), period_start, period_end, as_of, status, created_at, started_at, finished_at. **RunDetail:** + parameters (включая копию словаря), versions, errors (массив объектов с source_id?, code, message), statistics (объект: records_before/after, candidates_count, events_count, manual_corrections, duration_seconds, external_cost при наличии), stage? (вычисляемое значение из statistics, не отдельное поле). Не выдавать полный result в polling; выдача через `/events` и `/candidates`.

Статусы: pending → running → completed/partial/failed. completed — обработка успешна; partial — есть пригодный выпуск, но часть источников/этапов недоступна; failed — пригодного выпуска нет. У completed/partial есть frozen snapshot и неизменяемый result. Статус failed/partial не скрывать за HTTP 500 при GET. При перезапуске локального процесса незавершённые операции помечать failed с причиной interrupted; повтор — новый POST. `PATCH /runs/{id}` отсутствует.

**SourceRun:** id, run_id, source_id, status (`pending`, `running`, `completed`, `partial`, `failed`, `unavailable`), method, started_at, finished_at, records_count, error, details. Пустой успешный результат отличается от failed/unavailable. Необязательный `details.queries` содержит элементы `{query, country, status, checked_at, records_count, error}`. `found` требует положительного количества, `no_matches` — нуля, `unavailable` и `not_checked` — null. `country=null` означает глобальный охват.

**Snapshot:** id, as_of, created_at, kind (`observed`, `reconstructed`), limitations (обязателен для reconstructed), frozen_at, record_count (вычисляемое), run_ids (вычисляемое). Срез описывает исходные версии, выпуск — результат конкретного запуска; один срез может иметь несколько выпусков.

Исторические правила: брать только доказуемо доступные к as_of версии; сегодняшнее обновлённое содержимое не выдавать за прошлое. Если историческая версия отсутствует — реконструкция с ограничениями, исключение поздних сведений. Даты неполной точности представляют интервалы; совпадение с границей периода помечать неопределённым. Срез фиксируется транзакционно, не меняется после публикации. В `runs.result` сохранять версии представлений кандидатов, событий, связанных исследований/когорт/результатов и списки доказательств, включая значения аналитики, иначе историческое чтение по текущим таблицам нарушит ТЗ.

**SnapshotComparison:** from_run_id, to_run_id, added_events, removed_events, changed_events (before/after), added_candidates, removed_candidates, coverage_changes, limitations. Сравнение по стабильным каноническим ID и содержимому; удалённое из выдачи не обязательно означает отмену события. Сопоставлять выпуски по одному заболеванию; различия периода/фильтров/версии и покрытия сообщать явно. Route `/snapshots/compare` объявить раньше `/{id}` в FastAPI.

Таблицы: runs, source_runs, snapshots, snapshot_records, source_records, diseases; нормализованные таблицы при обработке.

## 5. Выпуск радара и кандидаты

| Метод | URI | Вход | Выход |
|---|---|---|---|
| GET | `/events` | `run_id` обязателен, фильтры, пагинация | Page<Event> |
| GET | `/events/{id}` | UUID, `run_id` обязателен | Event |
| GET | `/candidates` | `run_id` обязателен, фильтры, пагинация | Page<CandidateSummary> |
| GET | `/candidates/{id}` | UUID, `run_id` обязателен | CandidateDetail |

`run_id` обязателен для всех исторических представлений (не только snapshot_id: на одном срезе возможны разные запуски). 409 если выпуск ещё не готов; 404 если ID не принадлежит выпуску. Выбор из `runs.result`, не из актуальных изменяемых строк.

Фильтры событий: candidate_id, disease_id, country, source_id, kind, signal, phase (по phase_tags), study_status, date_from, date_to, date_precision. Фильтры кандидатов: q (по имени/алиасам), product_type, phase, study_status, has_results, age_min/age_max (пересечение известных возрастных интервалов), verification_status, action, patent_status (found/needs_review/restriction_found — производная проверенных данных). Фильтры через связи должны применяться к выбранному выпуску, а не глобально. Для фильтров по досье использовать зафиксированную версию, если она существует; отсутствующие сведения не считать отрицательными. Фильтр массивов через повторяемый query param.

**Event:** id, candidate_id, study_id?, disease_id?, kind, country?, event_date?, date_precision (`day`, `month`, `year`, `unknown`), publication_date?, summary?, signal (`positive`, `negative`, `neutral`, `unknown`), evidence[] (SourceRecordSummary), `boundary_uncertain` (вычисляемый bool). Публичные регистрационные события требуют country+disease_id; клинические — study_id; минимум одно подтверждение из среза.

`kind`: protocol_published, recruitment_started, first_human_data, target_study_started, interim_results, final_results, suspended, terminated, application_submitted, application_accepted, approved, indication_added, rejected, withdrawn, administrative_update. Последнее включается только при значимом изменении. I/II и II/III сохраняются в исходном виде; II/III может попадать в выпуск как совмещённая фаза, чистая III — в досье, не обычный выпуск. Неуспех первичной точки — negative, если подтверждён источником.

**CandidateSummary:** id, name, product_type, aliases[] (alias, kind, language), event_count, latest_event_date?, phases[] (по связанным исследованиям, не глобальная фаза кандидата). **CandidateDetail:** + targets (string[]/null), mechanism_of_action (string/null), developers (string[]/null), technology (object/null), products[], classification_codes[], disease_ids[], study_ids[], evidence[] (по имеющимся claims/записям), events[] (Event, события конкретного выпуска). При большом числе событий использовать `/events?run_id=...&candidate_id=...` как основной список.

Тип продукта: small_molecule, biologic, cell, gene, other, unknown. Тип алиаса: inn, code, trade, synonym, other, local_name, transliteration. Кандидат в выпуске один раз, событий может быть несколько; совпадение алиаса не означает автоматическое слияние. Рекомендации и проверка отображаются только с основанием и версией; не придумывать сведения при отсутствии доказательств.

Элемент `products` содержит стабильный `key`, имя, необязательные форму, путь введения и тип высвобождения, алиасы и подтверждение. Элемент `classification_codes` содержит систему, код, необязательные юрисдикцию и ключ продукта, а также подтверждение. Оба массива по умолчанию пусты. Разные формы одного вещества сохраняют отдельные ключи и результаты.

Таблицы: candidates, candidate_aliases, candidate_diseases, events, event_records, studies, study_candidates, runs.

## 6. Клиническая часть

| Метод | URI | Вход | Выход |
|---|---|---|---|
| GET | `/studies` | run_id, candidate_id?, disease_id?, phase?, status?, пагинация | Page<Study> |
| GET | `/studies/{id}` | run_id | Study |
| POST | `/studies` | StudyCreate (ручной ввод) | 201 Study |
| GET | `/cohorts` | run_id, study_id?, disease_id?, kind?, пагинация | Page<Cohort> |
| GET | `/study-results` | run_id, study_id?, cohort_id?, endpoint_type?, пагинация | Page<StudyResult> |

Для всех GET исторический `run_id` обязателен; исследование чистой III фазы может быть доступно в клинической части, если было сохранено в срезе, даже если его события не попали в выпуск.

**Study:** id, protocol_number?, sponsor?, phase?, phase_tags?, design? (object), status?, countries? (string[]), start_date?, completion_date?, enrollment? (int), identifiers[] ({source_id, external_id, source_record_id?}), candidates[] ({candidate_id, role}), disease_ids[]. Исходное обозначение фазы сохраняется; phase_tags: I, II, III, IV, early_I, NA. Роли: investigational, comparator, background, unknown.

`design` сохраняет прежние поля и добавляет `arms`, `interventions`, `endpoints`, `status_observations`, параметры дизайна, типы набора и дат, флаг конфликта статусов. Группы и определения точек имеют стабильные ключи. Вмешательство хранит тип терапии и роль отдельно от исследования, включая необязательный ключ продукта и ключи известных групп. Наблюдения статусов различают сведения об исследовании, площадке и публикации результатов. Исторический выпуск хранит копии дизайна, продукта, подтверждений и результатов, поэтому текущие обновления не меняют прежние ответы.

**StudyCreate:** те же редактируемые поля без id, `identifiers` (>=1), `candidates` (>=1), `disease_ids` (>=1). Для ручного ввода каждый идентификатор сопровождается source_record_id; запись не публикуется в историческом выпуске немедленно. Проверить существование FK, принадлежность записи источнику, согласованность дат и неотрицательную численность. При совпадении идентификатора с существующим исследованием — 409 с обработкой повтора, не создавать второй объект. Прямые ссылки и протокол+спонсор — основания связывания, неоднозначное совпадение передать на проверку. Сохранить исходные доказательства. POST создаёт нормализованную запись; включение в новый выпуск — после обработки данных по общим правилам. Альтернатива ручному POST — `/imports`, предпочтительна для пакетного ввода.

**Cohort:** id, disease_id, study_id?, kind (`study`, `russian_target`), name, age_min?, age_max? (decimal, лет), disease_form?, prior_therapy?, biomarkers?, criteria?. Возраст >=0 и min<=max; kind=study требует study_id, russian_target — null. Целевая когорта РФ относится к досье, её экспертная редакция через досье/claims, не меняет старые выпуски.

**StudyResult:** id, study_id, cohort_id?, source_record_id, endpoint, endpoint_type (`primary`, `secondary`, `safety`, `other`, `exploratory`), endpoint_key?, published_at?, followup?, arm, sample_size?, value? (decimal), unit?, statistics? (object с CI/p-value/effect/текстовым результатом). Если value задан, unit обязателен; sample_size >=0; когорта принадлежит исследованию. Для клинического сравнения нужны исход, срок, группа, численность; пропуски отражаются в досье. `endpoint_key` ссылается на точку того же исследования; `published_at` — подтверждённое время публикации результата. Определение точки без результата остаётся в дизайне. Старые ответы без новых полей допустимы.

Таблицы: studies, study_identifiers, study_candidates, study_diseases, cohorts, study_results, source_records, runs.

## 7. Досье и экспертная проверка

| Метод | URI | Вход | Выход |
|---|---|---|---|
| GET | `/dossiers` | candidate_id?, disease_id?, snapshot_id?, status?, пагинация | Page<DossierSummary> |
| POST | `/dossiers` | DossierCreate | 201 DossierDetail (draft) |
| GET | `/dossiers/{id}` | UUID | DossierDetail |
| PATCH | `/dossiers/{id}` | DossierPatch | DossierDetail |
| POST | `/dossiers/{id}/revisions` | reason | 201 DossierDetail (новая версия) |
| GET | `/dossiers/{id}/claims` | status?, пагинация | Page<Claim> |
| POST | `/dossiers/{id}/claims` | ClaimCreate | 201 Claim |
| PATCH | `/claims/{id}` | ClaimPatch | Claim |
| GET | `/claims/{id}/history` | пагинация | Page<ReviewEntry> |
| GET | `/patents` | candidate_id, run_id, пагинация | Page<Patent> |
| GET | `/alternatives` | dossier_id, пагинация | Page<Alternative> |

**DossierCreate:** run_id, candidate_id, disease_id (обязательные), cohort_id? (russian_target). `snapshot_id` вычисляется по завершённому запуску, не вводится независимо. Проверить принадлежность кандидата и заболевания выпуску. Версию назначает сервер транзакционно по `(candidate_id,disease_id,snapshot_id)`. Для MVP POST синхронно создаёт черновик из уже полученных данных; LLM используется в ходе обработки или подготовке данных, без отдельной фоновой инфраструктуры. Неизвестные блоки остаются явно незаполненными. В `content` сохраняется run_id, чтобы связать досье с конкретным выпуском. Если требуется дополнительный документ, не добавлять его задним числом в frozen snapshot: создать новый срез и новую версию досье.

**DossierSummary:** id, candidate_id, disease_id, cohort_id?, snapshot_id, version, status (`draft`, `reviewed`, `published`), created_at, reviewed_by?, reviewed_at?. **DossierDetail:** + content (объект), claims[] (Claim), recommendations[] (RecommendationSummary). Не передавать все raw_payload в досье; использовать ссылки по record_id.

Фиксированные верхнеуровневые ключи `content`: `run_id`, `passport`, `target_cohort`, `clinical_evidence`, `comparability`, `russian_alternatives`, `patent_assessment`, `technology`, `world_context`, `limitations`. Блоки, о которых нет сведений, — null; `limitations` — массив строк. Passport включает показания, исследования/фазы, регистрационные события, мишени и механизм; клинический блок — исходы обеих групп, безопасность, ограничения и ссылки; comparability — популяция, контроль, фон, исход, срок; патентный блок — RU/EA, статус и вопросы; альтернативы — регистрация, рекомендации, доступ и цена; мировой контекст — география, конкуренты и ограничения. В MVP это структурированные JSON-объекты с проверкой ключей и схемой каждого блока, а не произвольная строка. Детальные вложенные медицинские поля согласовать с медиком/биологом до фиксации frontend types; используемые записи определены в §5–6 и ниже.

**DossierPatch:** `content?` (целиком заменяет объект, run_id неизменяем), `cohort_id?`, `status?`, `reason` (непустая строка). Для смены на reviewed/published сервер задаёт reviewed_by=логин текущего пользователя, reviewed_at=now. Draft → reviewed → published; изменение содержимого reviewed возвращает draft и сбрасывает проверку. Опубликованная версия неизменяема: только POST revisions с копированием содержания и claims, новый UUID, version+1, статус draft. Доказательства в копии сохраняются; изменение значения сбрасывает соответствующую верификацию. История append-only. Не разрешать «published» при отсутствии доказательств у существенного утверждения, но явные пробелы допустимы и не маскируются. При конфликте проверенного claim с редактируемым content требовать новую проверку или отклонять изменение.

**ClaimCreate:** field_path (непустой путь к полю content), value (JSON/null), source_record_id? (из среза), excerpt?, status (default unverified), reason. **ClaimPatch:** value?, source_record_id?, excerpt?, status?, reason. **Claim:** id, dossier_id, field_path, value, source_record_id?, excerpt?, status, reviewed_by?, reviewed_at?, extraction_meta? (сервер). Статусы: unverified, verified, not_found, conflicting, not_applicable, assumption. verified требует непустого значения (ноль допустим), источника, фрагмента, проверяющего и даты. `not_found` не равен 0. Изменение проверенного значения/доказательства без новой явной проверки переводит в unverified. Несколько доказательств — несколько claims. При принятии исправления синхронизировать соответствующее поле content и журнал в одной транзакции; несовместимые утверждения отмечать conflicting и не затирать автоматически. `reviewed_by` берётся из текущего пользователя при явной проверке. Исходные source_records не редактировать. Публичное досье нельзя редактировать через claims.

**ReviewEntry:** id, dossier_id?, entity_type, entity_id, operation (`edit`, `verify`, `merge`, `unmerge`, `reject`), before?, after?, reason, actor, created_at. Журнал читается, но не изменяется клиентом.

**Patent:** id, number, family?, territory, holder?, status?, filed_on?, expires_on?, checked_at?, scope?, source_record_id?, relevance? (из candidate_patents). Не выводить свободу запуска по одному истёкшему патенту. **Alternative:** id, cohort_id, name, regimen?, registration?, guideline_status?, access?, price? (decimal), currency?, package?, price_date?, source_record_id?. При цене необходимы единица, валюта, дата и источник либо явное допущение. GET patents читает данные из выпуска; GET alternatives — из зафиксированного content выбранного досье/его когорты, не подменяет исторические значения актуальными. Для MVP экспертное заполнение технологического, патентного и российского блоков — через PATCH dossier и claims, без CRUD для каждой таблицы; подготовленные структурированные записи можно загрузить при импорте и обработке. При необходимости нормализованного ручного CRUD расширить контракт отдельным этапом.

Таблицы: dossiers, claims, review_history, patents, candidate_patents, alternatives, cohorts, source_records, snapshots, runs.

## 8. Экономическая модель

| Метод | URI | Вход | Выход |
|---|---|---|---|
| POST | `/market/calculate` | CalculateRequest | CalculationResult (200, без сохранения) |
| GET | `/market/scenarios` | dossier_id, kind?, пагинация | Page<Scenario> |
| POST | `/market/scenarios` | CalculateRequest | 201 Scenario |
| GET | `/market/scenarios/{id}` | UUID | Scenario |
| PATCH | `/market/scenarios/{id}` | ScenarioPatch | 201 Scenario (новая версия) |

**CalculateRequest:** `dossier_id` (существующее досье с определённой целевой когортой), `kind` (`low`, `base`, `high`), `inputs` (MarketInputs). PATCH сценария принимает `inputs` (полный новый объект), `reason`, создаёт новую строку с версией+1 и сохраняет старую; при попытке изменить не последнюю версию — 409. PATCH здесь команда создания ревизии для удобства UI; более строгая REST-альтернатива — POST `/market/scenarios/{id}/revisions`, не реализовывать оба без необходимости. Результаты рассчитываются только сервером. Три сценария — три сохранённых записи, сравнение на фронте по одному dossier_id и актуальным версиям.

**MarketInputs:**

| Поле | Тип и ограничения |
|---|---|
| population | int >=0 |
| eligibility_share, access_share, uptake_share | decimal 0..1 |
| monthly_dropout_share | decimal 0..1 |
| launch_year | int, допустимый календарный год |
| launch_month | int 1..12 |
| daily_dose, package_amount | decimal >0 |
| dose_unit | непустая строка; единица дозы и содержания упаковки общая |
| net_price | decimal >=0, цена упаковки |
| currency | RUB |
| monthly_new_patients | массив из 12 целых >=0, план новых пациентов по календарным месяцам |
| parameter_evidence | объект: параметр → {source_record_id или assumption, date, range, responsible, unit, denominator?} |

Все поля обязательны в расчёте для ежедневной схемы. Допущения — непустой текст, не фиктивная ссылка; source_record_id при историческом расчёте принадлежит срезу. Доли имеют явный знаменатель. Если исходная популяция уже отфильтрована, не умножать на ту же долю повторно (пояснить через evidence). Режимы курсов/инъекций потребуют расширить схему `regimen`; нельзя применять ежедневную формулу к произвольной схеме введения. Для MVP модель одного выбранного ежедневного режима.

**CalculationResult:** `formula_version`, `results`: eligible, accessible, unique_patients, months (12 объектов с month, opening, new, discontinued, closing, patient_days, packs, revenue), annual_packs, annual_revenue, assumptions (массив строк). **Scenario:** id, dossier_id, kind, version, inputs, formula_version, results, created_at. Числа денег/дробные упаковки — decimal-строки; количества пациентов целые. `month` — 1..12.

Согласуемая формула v1 (предложение, не утверждённая методика): eligible=floor(population×eligibility_share); accessible=floor(eligible×access_share); годовой лимит уникальных назначений=floor(accessible×uptake_share). Старт года с нулевой лечащейся когортой, повторный вход исключён. До месяца запуска все месячные показатели продаж нулевые. После запуска новые пациенты ограничены оставшимся годовым лимитом; если план превышает лимит, обрезать и показывать предупреждение. Допущение: новые начинают в первый день месяца, прекращение на конец месяца; discontinued=floor((opening+new)×monthly_dropout_share), closing=opening+new−discontinued, patient_days=(opening+new)×число календарных дней месяца. Packs=patient_days×daily_dose/package_amount; для MVP эквиваленты упаковок без округления до целых и без остатков, это явно отображается; revenue=packs×net_price, год — сумма месяцев. Округление денежных результатов до копеек фиксируется в версии формул. Не использовать LLM для расчёта. Если управленец выбирает другой темп/удержание/округление, обновить formula_version и зафиксировать методику; одинаковый вход и версия дают одинаковый результат. Изменение цены не меняет потребление, сдвиг запуска меняет число месяцев и пациентов. Выручка ≠ прибыль. Чувствительность — повторные calculate с изменёнными входами, сравнение трёх сценариев в Vue.

Таблицы: market_scenarios, dossiers, cohorts, claims, review_history.

## 9. Рекомендации и проверка качества

| Метод | URI | Вход | Выход |
|---|---|---|---|
| GET | `/recommendations` | dossier_id, action?, пагинация | Page<Recommendation> |
| POST | `/recommendations` | RecommendationCreate | 201 Recommendation |
| GET | `/reviews` | dossier_id?, entity_type?, entity_id?, пагинация | Page<ReviewEntry> |
| GET | `/reviews/duplicates` | run_id, пагинация | Page<DuplicateProposal> |
| POST | `/reviews/duplicates/resolve` | DuplicateResolution | 200 ReviewEntry |

**RecommendationCreate:** dossier_id, market_scenario_id? (того же досье), action (`develop`, `license`, `manufacture`, `monitor`, `deprioritize`), rationale (объект с clinical, russian_demand, legal, technology, evidence_refs), main_risk, reconsider_if, conditional (bool, default true), checked_at? (datetime). **Recommendation:** + id, author (логин текущего пользователя), created_at. Неизвестный правовой статус требует conditional=true. Отрицательный сигнал инициирует пересмотр, а не автоматическое исключение. Новые условия/расчёт — новая рекомендация с привязкой к новой версии сценария; старые не перезаписывать. UI показывает риск, дату проверки и основания, а не только действие.

**DuplicateProposal:** proposal_id (стабильный вычисляемый ID), run_id, entity_type (`candidate`, `study`), left_id, right_id, reasons[], status (`pending`, `merged`, `rejected`, `unmerged`). Предложения хранить в замороженном runs.result; актуальный статус решения вычислять по review_history. **DuplicateResolution:** run_id, proposal_id, decision (`merge`, `reject`, `unmerge`), canonical_id? (обязателен для merge и один из пары), reason. Сервер проверяет принадлежность пары, совместимость и предыдущие решения. Объединение транзакционное, фиксирует before/after со всеми затронутыми связями; unmerge восстанавливает связи только при отсутствии конфликтующих последующих изменений. Исторический выпуск не изменяется: эффект отражается при новом запуске. Для MVP, если автоматическое обратимое объединение не готово, endpoint возвращает явное ограничение, а решение проводится контролируемым ручным импортом/исправлением с журналом; не имитировать успешное объединение. Хранение канонического соответствия без дополнительной таблицы — через решения в review_history, это отдельная сложная часть сервиса.

Таблицы: recommendations, market_scenarios, review_history, runs, candidates, studies, таблицы связей.

## 10. Экспорт и служебные маршруты

| Метод | URI | Вход | Выход |
|---|---|---|---|
| POST | `/exports` | ExportRequest | 200 файл |
| GET | `/health` | — | 200 Health либо 503 |

**ExportRequest:** `resource_type` (`run`, `dossier`, `market_scenario`), `resource_id` (UUID), `format` (`json`, `xlsx`). Прямой ответ файла, Content-Disposition: attachment; JSON — application/json, XLSX — application/vnd.openxmlformats-officedocument.spreadsheetml.sheet. Не нужны отдельная таблица exports, опрос статуса или URL скачивания для небольших файлов. Для выпуска включить параметры, версии, события, кандидатов, источники и покрытие; для досье — блоки, claims и ссылки; для модели — входы, происхождение, формулы, месяцы и итоги. XLSX модели должен содержать проверяемые формулы, а не только скопированные цифры. Для сравнения трёх сценариев выгрузить версии через отдельные вызовы либо расширить запрос на список ID. Экспорт фиксированной версии, без перерасчёта по актуальным данным.

**Health:** `{"status":"ok","database":"ok"}`; при недоступности БД 503, не выполнять запросы к внешним источникам в health. Swagger FastAPI: `/docs`, OpenAPI: `/openapi.json`.

## 11. Последовательность запросов Vue

1. GET /diseases и GET /sources — начальный экран; GET /diseases/{id} — словарь, PATCH при изменении.
2. POST /runs с периодом, источниками и as_of. Получить id; polling GET /runs/{id} до completed/partial/failed.
3. GET /snapshots/{snapshot_id} и GET /runs/{id}/sources — покрытие, ошибки, тип среза. GET /events?run_id=… и GET /candidates?run_id=… — выпуск. Для второго среза повторить запуск и вызвать compare.
4. GET /candidates/{id}?run_id=…; GET /studies, /cohorts, /study-results с run_id и соответствующими фильтрами; GET /source-records/{id} — подтверждение.
5. GET /dossiers?candidate_id=…&snapshot_id=…; при отсутствии POST /dossiers; GET /dossiers/{id}; PATCH /dossiers/{id}, POST/PATCH claims — экспертное заполнение и проверка. Новые сведения после публикации → revisions.
6. POST /market/calculate при изменении формы; POST /market/scenarios для сохранения low/base/high; PATCH выбранного сценария создаёт новую версию.
7. POST /recommendations — обоснование, GET /recommendations?dossier_id=…; POST /exports — выпуск, досье, модель.

## 12. Приоритет реализации и проверка

**P0 (первый сквозной проход):** diseases (4 маршрута), sources (список), imports, runs (POST/GET id), runs/{id}/sources, snapshots (GET id), events (список), candidates (список/карточка), source-records (GET id), studies/cohorts/study-results (GET списки). Реализовать запуск на одном источнике и на подготовленном импорте, затем остальные адаптеры. Vue может начинать с mock-ответов этих контрактов.

**P1 (обязательная демонстрация кейса):** сохранённые срезы/compare, досье/claims, клинические и российские блоки, три сценария и пересчёт, рекомендации, JSON/XLSX-экспорт, история проверки, дедупликация. Не считать P1 необязательным функционалом: это второй этап разработки в рамках MVP.

**P2 (при наличии времени):** дополнительные фильтры, отдельный CRUD всех вспомогательных сущностей, расширенные схемы курсов и инъекций, автоматические операции с неоднозначными дубликатами. Контрольный набор и ограничения по покрытию обязательны независимо от P2.

Минимальные интеграционные тесты: создание/изменение словаря и конфликт version; повторный импорт без дублей; одинаковый study ID в одном источнике; разные протоколы; два среза без утечки поздней публикации; неполная дата; I/II; negative; partial при недоступном источнике; замороженный выпуск после редактирования текущих записей; verified claim без источника (отклонение); запрет изменения published dossier; пересчёт цены и даты; нулевой доступ; ограничение популяции; экспорт с источниками. Сохранить метрики на проверенном вручную наборе 15–30 записей, не выдавать их за глобальную полноту.

## 13. Решения, требующие согласования перед реализацией

- Канонические имена полей взяты из спецификации БД: `aliases`, `version`, `period_start`, `period_end`, `as_of`, `event_kinds` вместо черновых synonyms/dictionary_version/date_from/date_to/snapshot_date/event_types. `search_queries` — словарь адаптер → массив строк. `expected_version`, `adapter_key`, run_id в DTO — поля API/конфигурации, не новые таблицы.
- Версионирование чтения привязано к run_id, а не только snapshot_id; это исправляет неоднозначность нескольких выпусков одного среза. Досье хранит run_id в content. Все 26 таблиц сохранены.
- С frontend подтвердить формат ответа из раздела «Ошибки». С разработчиком сервисного слоя подтвердить конструктор прикладных исключений: необязательное публичное сообщение, необязательный машинный код и необязательный объект публичных деталей.
- Схемы вложенных клинических/технологических блоков и формула удержания/темпа/упаковок нуждаются в согласовании с экспертами; выше дана явная базовая формула, а не готовая экспертная методика. Расширение словаря классификаторами и детальный импорт оригинальных файлов — отдельные решения.
- Фоновая работа без Redis/Celery для локального MVP имеет ограничения при перезапуске; строгая воспроизводимость требует реально сохранять полные версии результатов и исходных документов. Состав API — проектный контракт, не выполненная реализация и не сгенерированный/проверенный OpenAPI. После Pydantic-схем сверить Swagger с этим документом и передать frontend типы.


## Authentication & authorization (revision 0003)

This section supersedes earlier no-auth assumptions and actor/author input examples.
### Authentication and roles

All existing resource routes require `Authorization: Bearer <access_token>`, except public `/health`. Public entry points are registration, login and token refresh (refresh requires a valid refresh JWT). No `/admin` page. Disable Swagger/ReDoc/OpenAPI serving in deployed mode (`DOCS_ENABLED=false`); in trusted local development set `DOCS_ENABLED=true` to test OAuth2 password authorization. APIs cannot be hidden from authenticated clients using the Vue UI: enforce permissions server-side. Only Nginx should be exposed in deployment; DB and AI remain private.

| Method | Path (relative to `/api/v1`) | Input | Success |
|---|---|---|---|
| POST | `/auth/register` | JSON `{username,password,role}`; role `viewer` or `researcher` required | 201 UserRead |
| POST | `/auth/login` | form-urlencoded `username`, `password`; OAuth2 password form | 200 TokenPair |
| POST | `/auth/refresh` | JSON `{refresh_token}` | 200 TokenPair |
| POST | `/auth/logout` | Access Bearer | 204 |
| GET | `/auth/me` | Access Bearer | 200 UserRead |
| GET | `/users` | admin only; q,role,is_active,limit,offset | Page[UserRead] |
| GET | `/users/{user_id}` | admin only | UserRead |
| PATCH | `/users/{user_id}` | admin only; non-null role and/or is_active | UserRead |
| GET | `/runs/{run_id}/permissions` | owner only | PermissionRead[] |
| POST | `/runs/{run_id}/permissions` | owner only; `{username}` | 201 PermissionRead |
| DELETE | `/runs/{run_id}/permissions/{user_id}` | owner only | 204 |

`UserRead`: id, username, role, is_active, created_at. `TokenPair`: access_token, refresh_token, token_type='bearer'. `PermissionRead`: run_id, user_id, username, granted_at. Username: ASCII letters/digits/underscore/dot/hyphen, 3–64 chars, case-insensitive uniqueness. Password: 12–128 chars, no trimming, Argon2id. Registration cannot set activity or admin. This is the agreed explicit deviation from automatic baseline role in the initial assignment. Admin created with `scripts/create_admin.py` or existing admin changes role through the API. No email, MFA, public user directory, password reset or `/admin` UI.

JWT HS256; required `sub`, `sid`, `jti`, `type`, `iat`, `exp`, `aud`. Token types are not interchangeable. Default access lifetime 60 minutes (1–1440); absolute refresh session lifetime 7 days (1–30). Refresh rotates the JTI under a PostgreSQL row lock; replay of a still-valid previously used refresh JWT revokes the whole session and commits before returning 401. Logout revokes only the caller's session. Role/activity read from DB on each authenticated request. Disabled accounts revoke all sessions. A request already authorized before logout may finish; later requests must fail. Concurrent refresh requests for one old token yield at most one pair, and replay revokes even that new pair. Client must serialize refresh operations; keep tokens in memory as agreed; do not retry an uncertain refresh exchange blindly. Token responses are not cacheable. HTTPS required outside local development.

### Object authorization

- Viewer: authenticated read of common disease/source catalogs and accessible reports. Researcher/admin: may create runs and change their own reports. Admin alone may mutate shared disease catalog and perform manual imports/study creation, manage users. No role, including admin, bypasses report ACL. Only a run owner can grant/revoke read-only access. No reshare, ownership transfer or grant to owner.
- `Run.owner_id` and `Dossier.run_id` (FK) are public read fields. Neither is accepted in a creation payload as a client-chosen owner. Run creation derives owner from current user. Dossier creation derives run from authorized `run_id`; revisions stay within one run/candidate. All child resources inherit Run permissions. `POST /market/calculate` requires an owner with write role; `POST /exports` is a read operation and checks access to the exported resource.
- Runs/dossiers/snapshots/source-record/review-history list scopes are applied before count and pagination. Comparisons require access to both runs. Snapshot run IDs are limited to visible runs. Snapshot reuse to create a new report requires ownership of a suitable original run; read-only sharing alone does not permit copying a snapshot into a newly owned report. Snapshot evidence can be viewed through an accessible snapshot; unlinked raw records are not exposed through report read routes. `event_id` filter on `/source-records` requires `run_id`, ensuring frozen, authorized evidence. Dossier target cohort must exist in the selected frozen run; the current live global cohort cannot be used to leak another report.
- `/reviews` lists dossier-backed history only; duplicate review state is available through scoped `/reviews/duplicates` and resolution responses. No independent global review history without a parent scope.
- A known but unauthorized resource returns 403; missing resource 404. Forbidden sharing/revocation is 403 even for admins who do not own the report. List endpoints never expose inaccessible rows or their totals. Missing/invalid credentials return 401 with `WWW-Authenticate: Bearer`. Domain errors continue to use `{code,message,details}`. Incorrect username/password and disabled accounts use the same login failure response.
- Clients no longer send `actor` in DossierPatch, DossierRevision, ClaimCreate, ClaimPatch, ScenarioPatch, DuplicateResolution; no `author` in RecommendationCreate. Server records authenticated username; clients still supply `reason`. Responses retain audit author/reviewer fields. Supplying removed fields gives 422.
- Internal pipeline operations (source import, manual study normalization, run lifecycle) have explicit trusted entry points, not publicly exposed. PostgreSQL is the source of truth for user/session/ACL state. Redis not required in this stage.

### OpenAPI

After dependencies and `.env` are configured, `uv run python scripts/export_openapi.py` in `backend/` generates `backend/openapi.json` directly from FastAPI. Expected 60 documented operations (49 original + 11). The existing frontend's schema and generated TypeScript are deliberately not overwritten until the frontend-auth stage. The generated schema exposes OAuth2 password flow with tokenUrl `/api/v1/auth/login`; all protected operations include security requirements. Review the actual generated file before committing it.
