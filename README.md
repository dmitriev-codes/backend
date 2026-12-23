# Бэкенд сайта-визитки

Этап 1: пустое FastAPI-приложение, `/health`, OpenAPI, тесты и CI. Моделей, данных резюме, админки и деплоя пока нет.

## Запуск одной командой

Из соседнего репозитория [`infra`](https://github.com/dmitriev-codes/infra):

```sh
make up
```

Подробности и адреса сервисов — в README `infra`. Репозитории `backend`, `frontend`, `infra` располагаются рядом.

## Разработка и тесты

Нужны Python 3.12, [uv](https://docs.astral.sh/uv/), PostgreSQL и Redis (например, из локального Compose в `infra`).

```sh
uv sync --frozen
export DATABASE_URL=postgresql+asyncpg://postgres@localhost:5432/site_test
export REDIS_URL=redis://localhost:6379/0
export SITE_URL=http://localhost:8080
uv run uvicorn app.main:app --reload
```

Переменные можно хранить в локальном `.env` (не коммитить). `DATABASE_URL` должен использовать драйвер `postgresql+asyncpg`; `SITE_URL` — единая настройка адреса сайта, production-домен в код не записывается. Необязательная `ROOT_PATH` (по умолчанию пусто) задаёт префикс для ссылок документации за обратным прокси: локальный Compose `infra` передаёт `ROOT_PATH=/api`, поэтому документация доступна на `/api/docs`, `/api/redoc` и `/api/openapi.json`.

```sh
uv run pytest --cov
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests
```

Тесты запускают настоящий запрос в PostgreSQL и Redis, сервисы должны быть доступны по указанным переменным. При их недоступности integration-тест падает, а не пропускается. Unit-тесты отдельно: `uv run pytest -m 'not integration'`. Порог покрытия — 80%, включая ветви.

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
