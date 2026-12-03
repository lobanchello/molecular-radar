# Radar backend

## Миграции базы данных

Миграции требуют PostgreSQL 15 или новее. Запускайте команды из каталога
`backend/`. Переменная `DATABASE_URL` должна содержать URL подключения к
базе с правами на создание таблиц. Пример для отдельной пустой тестовой базы:

```sh
export DATABASE_URL='postgresql+psycopg://radar:password@localhost:5432/radar_migration_test'
uv run alembic upgrade head
uv run alembic check
uv run alembic downgrade base
uv run alembic upgrade head
```

Первый запуск создаёт 26 таблиц приложения и служебную таблицу
`alembic_version`. Команда `check` должна вывести
`No new upgrade operations detected.` Откат удаляет таблицы приложения
вместе с их данными. Повторное применение заново создаёт схему.

Чтобы получить SQL начальной миграции без подключения к серверу, задайте
`DATABASE_URL` с диалектом PostgreSQL и выполните `uv run alembic upgrade
head --sql`. После изменения моделей новую ревизию можно создать командой
`uv run alembic revision --autogenerate -m "describe schema change"` на
базе с актуальной схемой. Проверьте сгенерированные операции перед применением.

## Демонстрация без ключей провайдеров

Выпуск по ВДКН на сохранённых ответах источников запускается по инструкции `deploy/DEMO.md`: манифест `data/demo/manifest.vdkn.json`, сборка манифеста — `scripts/build_demo_manifest.py`, запуск выпуска из командной строки — `scripts/demo_release.py`.
