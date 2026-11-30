# Molecule Radar — модель базы данных

> Статус: проектная спецификация MVP. PostgreSQL, SQLAlchemy, Alembic. 26 таблиц, без пользователей и авторизации.

Документ описывает логическую и физическую модель БД для радара перспективных лекарственных молекул. Основание — ТЗ проекта и документ «Проектирование БД — спецификация». Контракт HTTP API вынесен в [api.md](api.md).

## Содержание

- [Общие соглашения](#conventions)
- [Список таблиц](#tables)
- [Спецификация таблиц](#schema)
- [Словарь событий](#event-kinds)
- [Экономическая модель](#market)
- [Правила целостности и воспроизводимости](#integrity)
- [Открытые вопросы реализации](#open-questions)

<a id="conventions"></a>
## Общие соглашения

PK — первичный ключ; FK — внешний ключ; NN — NOT NULL; UQ — UNIQUE. Поля без NN допускают NULL. Все id: UUID PK DEFAULT gen_random_uuid(). FK имеют тип UUID; удаление RESTRICT, кроме чистых таблиц связей (CASCADE при разрешённом удалении черновика). Исторические записи не удаляются и не перезаписываются. JSONB: проверка формы в Pydantic и CHECK jsonb_typeof для массивов/объектов. Даты событий — DATE, технические отметки — TIMESTAMPTZ (UTC). ENUM ниже реализуется TEXT + CHECK. Все FK индексируются, если не покрыты первым столбцом существующего индекса. Строки обязательных названий не пустые. NULL означает неизвестное значение, не ноль; причина пропуска фиксируется в claims. Денежные величины NUMERIC, не float.

- `users` и таблиц авторизации нет. `reviewed_by`, `author` и `actor` — текстовые поля, а не внешние ключи. Идентичность автора не подтверждается; MVP предназначен для доверенной среды.
- Типы и ограничения описывают целевую схему; миграции и тесты ещё не выполнены.

<a id="tables"></a>
## Список таблиц

| № | Таблица | Назначение |
|---:|---|---|
| 1 | [`diseases`](#diseases) | Справочник заболеваний |
| 2 | [`candidates`](#candidates) | Молекулы и продукты |
| 3 | [`candidate_aliases`](#candidate_aliases) | Названия и коды |
| 4 | [`studies`](#studies) | Клинические исследования |
| 5 | [`study_identifiers`](#study_identifiers) | Идентификаторы реестров |
| 6 | [`cohorts`](#cohorts) | Когорты пациентов |
| 7 | [`study_results`](#study_results) | Клинические результаты |
| 8 | [`events`](#events) | Значимые события |
| 9 | [`sources`](#sources) | Реестры и источники |
| 10 | [`source_records`](#source_records) | Неизменяемые версии записей |
| 11 | [`runs`](#runs) | Запуски радара |
| 12 | [`source_runs`](#source_runs) | Журнал загрузок |
| 13 | [`snapshots`](#snapshots) | Информационные срезы |
| 14 | [`dossiers`](#dossiers) | Версии досье |
| 15 | [`claims`](#claims) | Утверждения и доказательства |
| 16 | [`patents`](#patents) | Патентные документы |
| 17 | [`alternatives`](#alternatives) | Альтернативы в России |
| 18 | [`market_scenarios`](#market_scenarios) | Расчёт рынка |
| 19 | [`recommendations`](#recommendations) | Рекомендации |
| 20 | [`review_history`](#review_history) | История исправлений |
| 21 | [`study_candidates`](#study_candidates) | Исследования и препараты |
| 22 | [`study_diseases`](#study_diseases) | Исследования и заболевания |
| 23 | [`candidate_diseases`](#candidate_diseases) | Препараты и показания |
| 24 | [`candidate_patents`](#candidate_patents) | Препараты и патенты |
| 25 | [`snapshot_records`](#snapshot_records) | Состав среза |
| 26 | [`event_records`](#event_records) | Доказательства события |

<a id="schema"></a>
## Спецификация таблиц

В таблицах ниже `—` в колонке ограничений означает, что поле допускает NULL. Перечисления в колонке «Назначение» являются допустимыми значениями для `TEXT + CHECK`, если явно задан закрытый список. Межтабличные условия, которые нельзя выразить обычным `CHECK`, проверяются сервисным слоем или триггерами.

### I. Предметная область

<a id="diseases"></a>
#### 1. `diseases` — Справочник заболеваний

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `name` | `TEXT` | NN | Название на русском |
| `name_en` | `TEXT` | NN | Название на английском |
| `aliases` | `JSONB` | NN DEFAULT [] | Синонимы и их доказательства |
| `related_terms` | `JSONB` | NN DEFAULT [] | Связанные поисковые термины |
| `subtype` | `TEXT` | — | Подтип, свободный справочник (не фиксированный enum) |
| `search_queries` | `JSONB` | NN DEFAULT {} | Объект источник → выражение |
| `version` | `INTEGER` | NN DEFAULT 1; >0 | Версия словаря |
| `checked_at` | `TIMESTAMPTZ` | — | Дата проверки |

**Правила:** UQ(name_en, subtype) NULLS NOT DISTINCT (PG15+); при старой версии — уникальный индекс COALESCE. Версию словаря и его содержимое копировать в runs.

Пример структуры JSONB (форма согласована с API-контрактом):

```json
{
  "aliases": [{"name": "ВДКН", "language": "ru"}],
  "search_queries": {"clinicaltrials": ["Congenital adrenal hyperplasia"]}
}
```

Алиас содержит `name`, `language`, `kind` (`synonym`, `abbreviation`, `transliteration`), `verified`, `requires_review` и необязательные `source_record_id`, `source_url`. Старый объект из двух полей допустим. У связанного термина есть `name`, `kind` (`gene`, `enzyme`, `organ`, `molecule`, `other`), непустой `relation`, необязательный `language` и те же признаки проверки и доказательства. Для подтверждения нужен источник. Связанный термин помогает поиску и сам по себе не подтверждает релевантность.

Словарь с `related_terms` сохраняется в `runs.parameters` вместе с версией. При изменении словаря `version` увеличивается атомарно; PATCH проверяет `expected_version`. Переданные массивы и объекты заменяются целиком (см. API-контракт).

<a id="candidates"></a>
#### 2. `candidates` — Молекулы и продукты

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `name` | `TEXT` | NN | Каноническое название |
| `product_type` | `TEXT` | NN | small_molecule, biologic, cell, gene, other, unknown |
| `targets` | `JSONB` | — | Массив строк мишеней |
| `products` | `JSONB` | NN DEFAULT [] | Варианты препарата одного вещества |
| `classification_codes` | `JSONB` | NN DEFAULT [] | Коды вещества или конкретного варианта |
| `mechanism_of_action` | `TEXT` | — | Механизм действия |
| `developers` | `TEXT[]` | — | Организации-разработчики |
| `technology` | `JSONB` | — | Форма, получение, оборудование, контроль, хранение, перенос, ограничения |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Создание |

**Правила:** Название не уникально глобально. Индекс lower(name). Вариант продукта содержит уникальный стабильный `key`, `name`, необязательные `dosage_form`, `release_type`, `route`, массив `aliases`, признак `verified` и подтверждающие `source_record_id` или `source_url`. Код содержит `system`, `code`, необязательные `jurisdiction`, `product_key` и те же поля подтверждения. Уникальна комбинация этих четырёх полей. Подтверждённые торговые названия также индексируются в `candidate_aliases`. Совпадение кода или алиаса требует проверки перед объединением.

<a id="candidate_aliases"></a>
#### 3. `candidate_aliases` — Названия и коды

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `candidate_id` | `UUID` | NN FK candidates | Кандидат |
| `alias` | `TEXT` | NN | Исходное обозначение |
| `normalized_alias` | `TEXT` | NN | Нормализованное обозначение |
| `kind` | `TEXT` | NN | inn, code, trade, synonym, other, local_name, transliteration |
| `language` | `TEXT` | — | Язык |
| `source_record_id` | `UUID` | FK source_records | Подтверждение |

**Правила:** UQ(candidate_id, normalized_alias, kind); индекс normalized_alias. Совпадение между кандидатами — сигнал проверки, не автоматическое слияние.

<a id="studies"></a>
#### 4. `studies` — Клинические исследования

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `protocol_number` | `TEXT` | — | Номер протокола |
| `sponsor` | `TEXT` | — | Спонсор |
| `phase` | `TEXT` | — | Исходная фаза, включая I/II и II/III |
| `phase_tags` | `TEXT[]` | — | Нормализованные фазы I, II, III, IV, early_I, NA |
| `design` | `JSONB` | — | Тип и детали дизайна, группы, вмешательства, точки и наблюдения статусов |
| `status` | `TEXT` | — | Нормализованный статус |
| `countries` | `TEXT[]` | — | ISO 3166-1 alpha-2 |
| `start_date` | `DATE` | — | Начало |
| `completion_date` | `DATE` | — | Завершение |
| `enrollment` | `INTEGER` | — | >=0; численность |

**Правила:** Индекс (protocol_number, sponsor), не UNIQUE. Внешние ID — в study_identifiers. Даты с неполной точностью хранить также в `design.date_precision`.

- `design` сохраняет старые ключи и поддерживает `study_type`, `randomization`, `masking`, типы дат и набора, флаг `status_conflict` и массивы ниже.
- `arms` содержит группы со стабильными уникальными ключами, именем, типом, описанием и источником.
- `interventions` содержит кандидата, необязательный ключ продукта, имя, тип терапии, роль, тип компаратора, ключи групп, описание и источник. Пустой список групп означает неизвестную привязку.
- `endpoints` содержит стабильный ключ, исходную формулировку, уровень, срок, единицу, теги, критерии ответа и источник. Существенное изменение определения требует нового ключа или версии.
- `status_observations` хранит отдельные наблюдения с доказательством, исходным и нормализованным статусами, уровнем исследования или площадки, сведениями о датах и статусом результатов.
- Сервис проверяет ссылки внутри JSONB, в том числе принадлежность группы, продукта, точки и записи-источника. Проекция ролей в `study_candidates` обновляется в той же транзакции.

<a id="study_identifiers"></a>
#### 5. `study_identifiers` — Идентификаторы реестров

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `study_id` | `UUID` | NN FK studies | Исследование |
| `source_id` | `UUID` | NN FK sources | Реестр |
| `external_id` | `TEXT` | NN | Регистрационный номер |
| `source_record_id` | `UUID` | FK source_records | Доказательство связи |

**Правила:** UQ(source_id, external_id). При конфликте — ручная проверка.

<a id="cohorts"></a>
#### 6. `cohorts` — Когорты пациентов

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `disease_id` | `UUID` | NN FK diseases | Заболевание |
| `study_id` | `UUID` | FK studies | NULL для целевой когорты РФ |
| `kind` | `TEXT` | NN | study, russian_target |
| `name` | `TEXT` | NN | Название |
| `age_min` | `NUMERIC` | — | >=0; лет |
| `age_max` | `NUMERIC` | — | >=0; лет |
| `disease_form` | `TEXT` | — | Форма болезни |
| `prior_therapy` | `TEXT` | — | Предшествующая терапия |
| `biomarkers` | `JSONB` | — | Массив признаков |
| `criteria` | `JSONB` | — | Включение, исключение, клиническое состояние |

**Правила:** CHECK age_min <= age_max при наличии обоих; kind=study требует study_id, russian_target требует NULL study_id.

<a id="study_results"></a>
#### 7. `study_results` — Клинические результаты

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `study_id` | `UUID` | NN FK studies | Исследование |
| `cohort_id` | `UUID` | FK cohorts | Когорта исследования |
| `source_record_id` | `UUID` | NN FK source_records | Источник результата |
| `endpoint` | `TEXT` | NN | Определение исхода |
| `endpoint_type` | `TEXT` | NN | primary, secondary, safety, other, exploratory |
| `endpoint_key` | `TEXT` | — | Стабильный ключ точки в дизайне исследования |
| `published_at` | `TIMESTAMPTZ` | — | Подтверждённое время публикации результата |
| `followup` | `TEXT` | — | Срок наблюдения |
| `arm` | `TEXT` | NN | Группа лечения или контроля |
| `sample_size` | `INTEGER` | — | >=0; анализируемая группа |
| `value` | `NUMERIC` | — | Числовой результат |
| `unit` | `TEXT` | — | Единица |
| `statistics` | `JSONB` | — | CI, p-value, мера эффекта, текстовый результат |

**Правила:** value требует unit; cohort_id должен принадлежать study_id (проверка сервиса). Не объединять результаты разных групп, сроков и исходов. `safety` остаётся допустимым для сохранённых результатов. Для новых точек безопасность передаётся тегом. При неточной дате публикации сохранить исходную дату и точность в `statistics`; время публикации оставить пустым.

<a id="events"></a>
#### 8. `events` — Значимые события

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `candidate_id` | `UUID` | NN FK candidates | Кандидат |
| `study_id` | `UUID` | FK studies | Исследование при наличии |
| `disease_id` | `UUID` | FK diseases | Показание |
| `kind` | `TEXT` | NN | См. словарь событий |
| `country` | `TEXT` | — | ISO alpha-2 |
| `event_date` | `DATE` | — | Дата или начало интервала |
| `date_precision` | `TEXT` | NN | day, month, year, unknown |
| `publication_date` | `DATE` | — | Первая публичная публикация |
| `summary` | `TEXT` | — | Описание |
| `signal` | `TEXT` | NN DEFAULT unknown | positive, negative, neutral, unknown |
| `fingerprint` | `TEXT` | NN UQ | Стабильный ключ дедупликации |

**Правила:** Источники через event_records. Для регистрационных событий требовать country и disease_id; для клинических — study_id. Индекс (event_date, kind), (candidate_id, event_date).

### II. Источники и мониторинг

<a id="sources"></a>
#### 9. `sources` — Реестры и источники

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `name` | `TEXT` | NN UQ | Название |
| `base_url` | `TEXT` | NN | URL |
| `country` | `TEXT` | — | ISO alpha-2; NULL для международного |
| `kind` | `TEXT` | NN | registry, regulator, publication, patent, market, company, other |
| `access_method` | `TEXT` | NN | api, import, web, document |
| `enabled` | `BOOLEAN` | NN DEFAULT true | Доступен для запуска |

`adapter_key` из API вычисляется конфигурацией сервера; отдельный столбец не предусмотрен.

<a id="source_records"></a>
#### 10. `source_records` — Неизменяемые версии записей

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `source_id` | `UUID` | NN FK sources | Источник |
| `external_id` | `TEXT` | NN | ID записи или стабильный ключ документа |
| `url` | `TEXT` | NN | URL документа |
| `title` | `TEXT` | — | Название документа |
| `publisher` | `TEXT` | — | Издатель |
| `published_at` | `TIMESTAMPTZ` | — | Публикация версии |
| `updated_at` | `TIMESTAMPTZ` | — | Обновление источника |
| `fetched_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Получение |
| `content` | `TEXT` | NN | Оригинальный текст / JSON как текст; для PDF — извлечённый текст |
| `raw_payload` | `JSONB` | — | Разобранный JSON при наличии |
| `artifact_path` | `TEXT` | — | Путь к оригинальному файлу |
| `content_hash` | `TEXT` | NN | SHA-256 оригинала |
| `date_precision` | `JSONB` | NN DEFAULT {} | Точность исходных дат |

**Правила:** UQ(source_id, external_id, content_hash); хеш 64 hex; оригинальные файлы сохранять отдельно. Повторный импорт не создаёт версию без изменения.

<a id="runs"></a>
#### 11. `runs` — Запуски радара

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `snapshot_id` | `UUID` | FK snapshots | Использованный/созданный срез |
| `disease_id` | `UUID` | NN FK diseases | Заболевание |
| `period_start` | `DATE` | NN | Начало периода |
| `period_end` | `DATE` | NN | Конец периода |
| `as_of` | `DATE` | NN | Дата информационного среза |
| `parameters` | `JSONB` | NN DEFAULT {} | Страны, источники, категории, фильтры, копия словаря |
| `versions` | `JSONB` | NN DEFAULT {} | Версии правил, модели и промптов |
| `status` | `TEXT` | NN DEFAULT pending | pending, running, completed, partial, failed |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Создание |
| `started_at` | `TIMESTAMPTZ` | — | Начало |
| `finished_at` | `TIMESTAMPTZ` | — | Конец |
| `errors` | `JSONB` | NN DEFAULT [] | Ошибки |
| `statistics` | `JSONB` | NN DEFAULT {} | Количество до/после, стоимость, исправления |
| `result` | `JSONB` | — | Зафиксированный выпуск и значения аналитики |

**Правила:** period_start <= period_end <= as_of; finished_at >= started_at. Завершённый запуск сохраняет неизменяемый result.

Для исторической выдачи используется `runs.result`: один `snapshot_id` может соответствовать нескольким запускам. Старый выпуск не строится заново из текущих изменяемых строк.

<a id="source_runs"></a>
#### 12. `source_runs` — Журнал загрузок

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `run_id` | `UUID` | NN FK runs | Запуск |
| `source_id` | `UUID` | NN FK sources | Источник |
| `status` | `TEXT` | NN | pending, running, completed, partial, failed, unavailable |
| `method` | `TEXT` | NN | api, import, web, document |
| `started_at` | `TIMESTAMPTZ` | — | Начало |
| `finished_at` | `TIMESTAMPTZ` | — | Конец |
| `records_count` | `INTEGER` | NN DEFAULT 0; >=0 | Число записей |
| `error` | `TEXT` | — | Причина ошибки |
| `details` | `JSONB` | NN DEFAULT {} | Запрос, статистика, ограничения |

**Правила:** UQ(run_id, source_id); повторные попытки хранить в details; finished_at >= started_at. Необязательный `details.queries` хранит запрос, охват, статус, дату проверки, число записей и ошибку. Ноль относится только к успешному поиску без совпадений; недоступность и отсутствие проверки дают неизвестное количество.

<a id="snapshots"></a>
#### 13. `snapshots` — Информационные срезы

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `as_of` | `DATE` | NN | Дата состояния |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Дата создания |
| `kind` | `TEXT` | NN | observed, reconstructed |
| `limitations` | `TEXT` | — | Ограничения реконструкции |
| `frozen_at` | `TIMESTAMPTZ` | — | Момент фиксации |

**Правила:** reconstructed требует limitations. После фиксации состав неизменяем; поздние публикации не включать.

### III. Аналитическая подсистема

<a id="dossiers"></a>
#### 14. `dossiers` — Версии досье

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `candidate_id` | `UUID` | NN FK candidates | Кандидат |
| `disease_id` | `UUID` | NN FK diseases | Показание |
| `cohort_id` | `UUID` | FK cohorts | Целевая когорта РФ |
| `snapshot_id` | `UUID` | NN FK snapshots | Срез |
| `version` | `INTEGER` | NN DEFAULT 1; >0 | Версия |
| `status` | `TEXT` | NN DEFAULT draft | draft, reviewed, published |
| `content` | `JSONB` | NN DEFAULT {} | Зафиксированный паспорт, клиника, РФ, мировой контекст, технология, пробелы |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Создание |
| `reviewed_by` | `TEXT` | — | Эксперт |
| `reviewed_at` | `TIMESTAMPTZ` | — | Проверка |

**Правила:** UQ(candidate_id,disease_id,snapshot_id,version); reviewed/published требуют проверяющего и дату. Опубликованная версия неизменяема.

<a id="claims"></a>
#### 15. `claims` — Утверждения и доказательства

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `dossier_id` | `UUID` | NN FK dossiers | Досье |
| `field_path` | `TEXT` | NN | Путь к полю досье |
| `value` | `JSONB` | — | Значение |
| `source_record_id` | `UUID` | FK source_records | Доказательство |
| `excerpt` | `TEXT` | — | Фрагмент или раздел |
| `status` | `TEXT` | NN DEFAULT unverified | unverified, verified, not_found, conflicting, not_applicable, assumption |
| `reviewed_by` | `TEXT` | — | Эксперт |
| `reviewed_at` | `TIMESTAMPTZ` | — | Дата проверки |
| `extraction_meta` | `JSONB` | — | Модель, промпт, способ извлечения |

**Правила:** verified требует value, source_record_id, excerpt, reviewed_by, reviewed_at. Несколько источников — несколько claims. Источник должен входить в срез досье.

<a id="patents"></a>
#### 16. `patents` — Патентные документы

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `number` | `TEXT` | NN | Номер документа |
| `family` | `TEXT` | — | Семейство |
| `territory` | `TEXT` | NN | RU, EA, US и др. |
| `holder` | `TEXT` | — | Правообладатель |
| `status` | `TEXT` | — | Статус |
| `filed_on` | `DATE` | — | Подача |
| `expires_on` | `DATE` | — | Ожидаемое окончание |
| `checked_at` | `TIMESTAMPTZ` | — | Дата проверки |
| `scope` | `TEXT` | — | Предмет охраны |
| `source_record_id` | `UUID` | FK source_records | Источник |

**Правила:** UQ(territory,number); истечение одного патента не означает свободу запуска.

<a id="alternatives"></a>
#### 17. `alternatives` — Альтернативы в России

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `cohort_id` | `UUID` | NN FK cohorts | Целевая когорта |
| `name` | `TEXT` | NN | Препарат или подход |
| `regimen` | `TEXT` | — | Режим |
| `registration` | `JSONB` | — | Показание, статус, номер |
| `guideline_status` | `TEXT` | — | Место в рекомендациях |
| `access` | `TEXT` | — | Доступ и финансирование |
| `price` | `NUMERIC(18,2)` | — | >=0; цена |
| `currency` | `TEXT` | — | ISO 4217 |
| `package` | `TEXT` | — | Упаковка/единица |
| `price_date` | `DATE` | — | Дата цены |
| `source_record_id` | `UUID` | FK source_records | Источник |

**Правила:** При price требовать currency, package, price_date и источник либо явное допущение в claims. Когорта должна быть russian_target.

<a id="market_scenarios"></a>
#### 18. `market_scenarios` — Расчёт рынка

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `dossier_id` | `UUID` | NN FK dossiers | Досье |
| `kind` | `TEXT` | NN | low, base, high |
| `version` | `INTEGER` | NN DEFAULT 1; >0 | Версия |
| `inputs` | `JSONB` | NN | Параметры и происхождение |
| `formula_version` | `TEXT` | NN | Версия формул |
| `results` | `JSONB` | NN | Помесячные и годовые результаты |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Создание |

**Правила:** UQ(dossier_id,kind,version); результаты вычисляет сервер, не клиент. Схема JSON описана ниже.

<a id="recommendations"></a>
#### 19. `recommendations` — Рекомендации

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `dossier_id` | `UUID` | NN FK dossiers | Досье |
| `market_scenario_id` | `UUID` | FK market_scenarios | Сценарий при наличии |
| `action` | `TEXT` | NN | develop, license, manufacture, monitor, deprioritize |
| `rationale` | `JSONB` | NN | Клиника, потребность РФ, права, технология |
| `main_risk` | `TEXT` | NN | Главный риск |
| `reconsider_if` | `TEXT` | NN | Условие пересмотра |
| `conditional` | `BOOLEAN` | NN DEFAULT true | Условная рекомендация |
| `author` | `TEXT` | NN | Автор |
| `checked_at` | `TIMESTAMPTZ` | — | Проверка |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Создание |

**Правила:** Сценарий принадлежит тому же досье. Неизвестные права => conditional=true; отрицательный сигнал требует пересмотра, не автоматического отказа.

<a id="review_history"></a>
#### 20. `review_history` — История исправлений

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `id` | `UUID` | PK, DEFAULT `gen_random_uuid()` | Внутренний идентификатор |
| `dossier_id` | `UUID` | FK dossiers | Досье при наличии |
| `entity_type` | `TEXT` | NN | Тип объекта из разрешённого списка |
| `entity_id` | `UUID` | NN | ID объекта |
| `operation` | `TEXT` | NN | edit, verify, merge, unmerge, reject |
| `before` | `JSONB` | — | Предыдущее состояние |
| `after` | `JSONB` | — | Новое состояние |
| `reason` | `TEXT` | NN | Основание |
| `actor` | `TEXT` | NN | Эксперт |
| `created_at` | `TIMESTAMPTZ` | NN DEFAULT now() | Дата |

**Правила:** Полиморфная ссылка проверяется сервисом; журнал append-only. Для merge сохранять исходные ID и связи, обеспечивать обратимость.

### IV. Промежуточные таблицы

<a id="study_candidates"></a>
#### 21. `study_candidates` — Исследования и препараты

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `study_id` | `UUID` | PK FK studies | Исследование |
| `candidate_id` | `UUID` | PK FK candidates | Препарат |
| `role` | `TEXT` | PK | investigational, comparator, background, unknown |

**Правила:** Составной первичный ключ из всех полей, отмеченных PK; отдельный id не нужен.

<a id="study_diseases"></a>
#### 22. `study_diseases` — Исследования и заболевания

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `study_id` | `UUID` | PK FK studies | Исследование |
| `disease_id` | `UUID` | PK FK diseases | Заболевание |

**Правила:** Составной первичный ключ из всех полей, отмеченных PK; отдельный id не нужен.

<a id="candidate_diseases"></a>
#### 23. `candidate_diseases` — Препараты и показания

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `candidate_id` | `UUID` | PK FK candidates | Препарат |
| `disease_id` | `UUID` | PK FK diseases | Показание |
| `source_record_id` | `UUID` | FK source_records | Основание связи |

**Правила:** Составной первичный ключ из всех полей, отмеченных PK; отдельный id не нужен.

<a id="candidate_patents"></a>
#### 24. `candidate_patents` — Препараты и патенты

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `candidate_id` | `UUID` | PK FK candidates | Препарат |
| `patent_id` | `UUID` | PK FK patents | Патент |
| `relevance` | `TEXT` | — | Обоснование связи |

**Правила:** Составной первичный ключ из всех полей, отмеченных PK; отдельный id не нужен.

<a id="snapshot_records"></a>
#### 25. `snapshot_records` — Состав среза

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `snapshot_id` | `UUID` | PK FK snapshots | Срез |
| `source_record_id` | `UUID` | PK FK source_records | Версия записи |

**Правила:** Составной первичный ключ из всех полей, отмеченных PK; отдельный id не нужен.

**Правила:** Не более одной версии (source_id,external_id) на срез; проверка сервиса. Неизвестная дата публикации — исключить из исторического вывода или явно отметить неопределённость.

<a id="event_records"></a>
#### 26. `event_records` — Доказательства события

| Поле | Тип PostgreSQL | Ограничения | Назначение |
|---|---|---|---|
| `event_id` | `UUID` | PK FK events | Событие |
| `source_record_id` | `UUID` | PK FK source_records | Версия записи |

**Правила:** Составной первичный ключ из всех полей, отмеченных PK; отдельный id не нужен.

**Правила:** Каждое опубликованное событие имеет минимум одну запись; для исторического выпуска использовать только записи выбранного среза.

<a id="event-kinds"></a>
## Словарь событий

Словарь events.kind: protocol_published, recruitment_started, first_human_data, target_study_started, interim_results, final_results, suspended, terminated, application_submitted, application_accepted, approved, indication_added, rejected, withdrawn, administrative_update. Последний тип не включать в выпуск без значимого изменения. Фазы I/II включать, II/III сохранять как есть; III учитывать в досье.

<a id="market"></a>
## Экономическая модель

market_scenarios.inputs: population (int >=0), eligibility_share, access_share, uptake_share, monthly_dropout_share (decimal 0..1), launch_year (int), launch_month (1..12), daily_dose (>0), package_amount (>0), dose_unit, net_price (>=0), currency=RUB, monthly_new_patients (12 неотрицательных чисел либо правило темпа), parameter_evidence (объект параметр → источник/допущение, дата, диапазон, ответственный). Для курсов и инъекций добавить regimen и явную схему введения. results: eligible, accessible, unique_patients, months[12] с opening, new, discontinued, closing, patient_days, packs, revenue; annual_packs, annual_revenue. Сервер проверяет согласованность единиц, ограничения популяции, отсутствие продаж до запуска, правила округления и повторного входа. Методика темпа, удержания и округления согласуется с управленцем до реализации.

<a id="integrity"></a>
## Правила целостности и воспроизводимости

Критичные межтабличные условия реализовать транзакционно в сервисном слое или триггерами: принадлежность когорты исследованию, согласованность показания, принадлежность доказательств срезу, обратимость объединения, неизменяемость опубликованных версий. Для исторического повторного запуска сохранять result, content и версии правил/извлечения; не пересчитывать по текущим изменённым полям. Это проектная спецификация, не выполненная миграция и не проверенный OpenAPI-контракт.

Ключевые связи:

- `studies` ↔ `candidates`, `studies` ↔ `diseases`, `candidates` ↔ `diseases` и `candidates` ↔ `patents` — M:N через таблицы связей.
- `sources` → `source_records`, `runs` → `source_runs`, `studies` → `study_identifiers` — 1:N.
- `snapshots` ↔ `source_records`, `events` ↔ `source_records` — M:N.
- `dossiers` → `claims`, `market_scenarios`, `recommendations` — 1:N; досье привязано к кандидату, показанию и срезу.

Для API действуют отдельные соглашения в [api.md](api.md): сериализация UUID, дат и точных decimal-значений, пагинация и структуры запросов. Старые примеры URI из DOCX не дублируются здесь, чтобы контракт оставался в одном файле.

<a id="open-questions"></a>
## Открытые вопросы реализации

- Для `UNIQUE (name_en, subtype) NULLS NOT DISTINCT` нужна PostgreSQL 15+; вариант для более старой версии указан в спецификации `diseases`.
- Списки статусов исследований и патентов, структура отдельных медицинских JSONB-полей, методика темпа набора пациентов, удержания и округления требуют согласования до реализации.
- Форматы неполных дат, нормализация алиасов, канонический fingerprint и схема зафиксированного `runs.result` должны быть реализованы и протестированы; эта спецификация не является готовым DDL.
- При реализации миграций необходимо проверить все ограничения, индексы, правила удаления и межтабличную согласованность.
