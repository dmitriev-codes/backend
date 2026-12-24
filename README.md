# Бэкенд сайта Данила Дмитриева

FastAPI-приложение сайта Данила Дмитриева: `/health`, OpenAPI, модели содержимого, миграции, начальные данные из резюме, админка с публикацией и историей, API опубликованного содержимого с кэшем в Redis, резюме в JSON, тексте для curl и PDF (воркер Celery). Созвонов и активности пока нет.

## Запуск одной командой

Из соседнего репозитория [`infra`](https://github.com/dmitriev-codes/infra):

```sh
make up
```

Подробности и адреса сервисов — в README `infra`. Репозитории `backend`, `frontend`, `infra` располагаются рядом.

## Разработка

Нужны Python 3.12, [uv](https://docs.astral.sh/uv/), PostgreSQL и Redis (например, из локального Compose в `infra`).

```sh
uv sync --frozen
export DATABASE_URL=postgresql+asyncpg://postgres@localhost:5432/site_test
export REDIS_URL=redis://localhost:6379/0
export SITE_URL=http://localhost:8080
uv run uvicorn app.main:app --reload
```

Переменные можно хранить в локальном `.env` (не коммитить). `DATABASE_URL` должен использовать драйвер `postgresql+asyncpg`; `SITE_URL` — единая настройка адреса сайта, production-домен в код не записывается. Необязательная `ROOT_PATH` (по умолчанию пусто) задаёт префикс для ссылок документации за обратным прокси: локальный Compose `infra` передаёт `ROOT_PATH=/api`, поэтому документация доступна на `/api/docs`, `/api/redoc` и `/api/openapi.json`.

## База, миграции и начальные данные

Схема меняется только миграциями Alembic (`migrations/`), адрес базы берётся из `DATABASE_URL`.

```sh
uv run alembic upgrade head      # применить миграции
uv run alembic check             # модели и миграции не расходятся
uv run python -m app.seed        # загрузить резюме с переводом и опубликовать
```

`app.seed` загружает резюме только на пустую базу, на заполненной лишь дописывает недостающий английский перевод; повторный запуск ничего не меняет. Новая миграция: `uv run alembic revision --autogenerate -m "<что изменилось>"`. Решения: [`0004`](docs/adr/0004-content-versions.md) (черновик, версии, откат), [`0005`](docs/adr/0005-content-cache.md) (кэш), [`0006`](docs/adr/0006-seed.md) (начальные данные), [`0008`](docs/adr/0008-i18n.md) (английская версия).

## Содержимое и админка

- `GET /content?lang=ru|en` — текущая опубликованная версия на выбранном языке: `{"version", "published_at", "lang", "content"}`. Без `lang` язык берётся из `Accept-Language`, по умолчанию русский; пустой перевод заменяется русским текстом. Кэшируется в Redis на `CONTENT_CACHE_TTL` секунд (по умолчанию 3600), публикация и откат сбрасывают кэш. Пока ничего не опубликовано, ответ 404.
- Админка — отдельное приложение `uvicorn app.admin.main:app` на SQLAdmin, наружу не публикуется, вход через SSH-туннель и пароль. Нужны `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` (`uv run python -m app.admin.hash_password`) и `ADMIN_SECRET_KEY`; без них админка не пускает никого. Подробности: [`docs/adr/0007-admin.md`](docs/adr/0007-admin.md).

## Резюме: JSON, curl, PDF

- `GET /cv.json` и `GET /cv.txt` — опубликованная версия резюме в JSON и чеком в 64 знака для `curl`; язык из `?lang=ru|en` или `Accept-Language`. Лимит 60 запросов в минуту на IP, дальше 429 с `Retry-After`. Подробности: [`docs/adr/0009-resume.md`](docs/adr/0009-resume.md).
- `POST /cv/pdf` ставит сборку PDF в очередь и возвращает шаги, `GET /cv/pdf/{job_id}` отдаёт статус с настоящими шагами, `GET /cv/files/{version}/{lang}.pdf` — готовый файл. Файл лежит в S3-совместимом хранилище под ключом `resume/v{version}/{lang}.pdf`, поэтому новая публикация сразу даёт новый файл.
- `GET /cv.pdf?lang=ru|en` — PDF текущей версии одним ответом (`inline`). Админка собирает его при публикации; если файла ещё нет, запрос ждёт сборку до 20 секунд, затем 503. Лимит 30 запросов в минуту на IP.
- Старые адреса `/resume…` (`/resume.json`, `/resume.pdf`, `/resume/pdf`, `/resume/files/…`) отвечают 308 на такой же адрес с `/cv…`: по-английски пишут CV, не resume. Решение: [`docs/adr/0010-cv-addresses.md`](docs/adr/0010-cv-addresses.md).
- Воркер: `uv run celery -A app.worker worker`. Переменные: `CELERY_BROKER_URL` (RabbitMQ), `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `PDF_JOB_TTL` (секунд, по умолчанию 3600).

## Тесты

```sh
uv run pytest --cov
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests
```

Тесты работают с настоящими PostgreSQL и Redis по указанным переменным: схема тестовой базы пересоздаётся миграциями, таблицы и база Redis очищаются перед каждым тестом, поэтому не указывайте рабочую базу. При их недоступности integration-тест падает, а не пропускается. Unit-тесты отдельно: `uv run pytest -m 'not integration'`. Порог покрытия — 80%, включая ветви.

`GET /health` возвращает 200, только если прошли `SELECT 1` и Redis `PING`; иначе 503. Ответ содержит только статусы, без адресов и ошибок подключения. Документация: `/docs`, схема: `/openapi.json`.

## Образ

```sh
docker build -t business-card-backend .
docker run --rm -p 8000:8000 --env-file .env business-card-backend
```

В контейнере `localhost` указывает на сам контейнер: используйте имена сервисов Compose либо `host.docker.internal` для зависимостей на хосте. Образ работает без root. Решения: [`docs/adr/0001-stack.md`](docs/adr/0001-stack.md).

## Выкладка

Выкладка автоматическая, вручную ничего запускать не нужно. Workflow `.github/workflows/ci.yml`:

1. `checks` — линтеры, типы, тесты и сборка образа без публикации. На PR выполняется только эта часть.
2. `publish` — после зелёных проверок на `main` собирает образ `linux/amd64` и публикует `ghcr.io/dmitriev-codes/backend` с тегами `<sha коммита>` и `latest`. Вход в GHCR — через `GITHUB_TOKEN` с правом `packages: write`.
3. `deploy` — в окружении `production` по SSH вызывает на сервере `/opt/personal-site/bin/deploy backend <sha>`. Скрипт ставит репозиторий `infra`: он скачивает образ, записывает тег и перезапускает сервис с ожиданием healthcheck.

В окружении `production` должны быть заданы секреты `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` и переменные `DEPLOY_HOST`, `DEPLOY_USER`. Если чего-то нет, job падает с названием недостающего значения; сами значения в лог не выводятся. Хост проверяется по `known_hosts`, без доверия при первом подключении.

На сервере backend работает за nginx под префиксом `/api` (`ROOT_PATH=/api`). uvicorn принимает `X-Forwarded-Proto` только от адресов из `FORWARDED_ALLOW_IPS`, поэтому редиректы и ссылки документации используют `https`. Это проверяет `tests/test_proxy.py`.

Как проверить после слияния: в Actions jobs `publish` и `deploy` зелёные, в Packages есть образ с тегом коммита, `https://<домен>/api/health` отвечает 200. Откат — перезапуск `deploy` для нужного коммита. Решение: [`docs/adr/0003-deployment.md`](docs/adr/0003-deployment.md).
