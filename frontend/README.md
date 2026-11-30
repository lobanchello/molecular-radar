# Frontend радара молекул

Vue 3, TypeScript, Vite и Vue Router. Требуются Node.js 24 и pnpm 11.

## Установка и запуск

Из каталога `frontend/`:

```sh
pnpm install --frozen-lockfile
cp .env.example .env
pnpm dev
```

По умолчанию frontend обращается к FastAPI по адресу
`http://127.0.0.1:8000/api/v1` из `.env.example`. Запустите backend с
мигрированной PostgreSQL, например из `backend/`:

```sh
uv run alembic upgrade head
uv run uvicorn radar.main:app --host 127.0.0.1 --port 8000
```

Адрес задаётся через `VITE_API_BASE_URL` перед запуском или сборкой. Для
раздельных доменов укажите HTTPS-адрес API и добавьте origin frontend в
`CORS_ORIGINS` на стороне backend. При размещении на одном домене передайте
`VITE_API_BASE_URL=/api/v1`.

`503 PIPELINE_UNAVAILABLE` при создании запуска означает, что backend ещё
не подключил конвейер. Интерфейс показывает ошибку и оставляет доступ к
сохранённым выпускам.

## Демонстрация

```sh
VITE_API_MODE=demo pnpm dev
```

Демонстрационный режим явно обозначен в интерфейсе. Он использует два
условных выпуска, три кандидата, два досье и три предварительно рассчитанных
на backend экономических сценария. Изменения в деморежиме хранятся в памяти
до перезагрузки страницы. Новый расчёт, версии сценариев и Excel-экспорт
требуют работающего backend. При ошибках реального API режим автоматически
не переключается.

## Сборка и типы API

```sh
pnpm run typecheck
pnpm run build
pnpm run preview
```

Результат сборки находится в `dist/`. На хостинге направьте запросы к
маршрутам Vue Router на `index.html` с сохранением URL. Маршруты API и
статические файлы должны обслуживаться отдельно.

Типы в `src/api/openapi.d.ts` получены из `openapi.json`. Чтобы обновить
снимок схемы, получите `/openapi.json` работающего backend и выполните
`pnpm run generate:api`.
