# Архитектура Entropy

Документ описывает текущий прототип и помогает понять, где менять код. Это карта существующих границ, а не обещание production-готовности.

## Основной путь запроса

```mermaid
flowchart LR
  Browser[React workspace] -->|HTTP API| Server[app.py · HTTP server и wiring]
  Server --> Routes[domain HTTP handlers]
  Routes --> Services[career · chat · RAG · task services]
  Services --> Store[Store facade]
  Store --> SQL[SQLAlchemy stores]
  SQL --> DB[(PostgreSQL или SQLite)]
  Services --> Providers[OpenAI · n8n · Qdrant adapters]
  Server --> Events[Argus observability]
```

На примере разбора вакансии: React отправляет сообщение через `frontend/src/api.ts`; `app.py` принимает HTTP-запрос и передаёт его в `entropy_app/chat_http.py`; `entropy_app/chat_service.py` собирает контекст и вызывает провайдеры; RAG-контекст загружается через `entropy_app/rag_context.py`; состояние диалога и задачи записывается через `entropy_app/store.py` и специализированные store-модули. UI получает сохранённый результат и при необходимости предлагает вручную добавить вакансию в отдельный карьерный трекер.

## Где искать ответственность

| Область | Основные файлы | Ответственность |
| --- | --- | --- |
| UI и навигация | `frontend/src/App.tsx`, экраны `CareerApplications.tsx`, `TaskWorkspace.tsx`, `ArgusDashboard.tsx` | Маршруты workspace, композиция экранов, состояние интерфейса |
| UI-поведение | `frontend/src/CareerApplication*.tsx`, `frontend/src/career-application-*.ts`, хуки `useCareerApplication*.ts` | Части карьерного сценария, чистые функции и локальная загрузка/сохранение состояния |
| HTTP-сервер и состав системы | `app.py` | `EntropyHandler`, жизненный цикл сервера, подключение БД и store, worker-ы и внешние сервисы, общая маршрутизация и заголовки |
| HTTP-границы доменов | `entropy_app/*_http.py`, `entropy_app/workspace_http.py` | Разбор запросов, вызов доменных операций и формирование ответов для соответствующей области |
| Доменные сценарии | `entropy_app/career.py`, `chat_service.py`, `chat_turn_store.py`, `rag_context.py`, `task_context.py` | Правила карьерного трекера, обработка хода диалога, контекст и решения |
| Хранение | `entropy_app/store.py`, `*_store.py`, `entropy_app/database.py`, `migrations/versions/` | Фасад хранилища, SQL-запросы, соединения и изменения схемы |
| Приватный контекст | `entropy_app/private_context.py` | Разрешённые пользовательские текстовые файлы; проверка версии, атомарная замена и fallback для Docker single-file mount с проверкой hard links |
| Внешние интеграции | `entropy_app/openai_provider.py`, `agents.py`, `rag.py`, `n8n.py`, `telegram_bot.py` | Сетевые вызовы и адаптация внешних ответов |
| Пользовательские аккаунты | `entropy_app/auth.py`, `entropy_app/users.py`, `entropy_app/login_rate_limit.py`, `frontend/src/auth/` и `migrations/versions/0024_user_accounts_and_skills.py` | Локальные аккаунты, scrypt-пароли, ограниченные сессии, ограничитель попыток с атомарным резервированием и жёстким лимитом памяти, начальный администратор, администраторский UI создания аккаунта и назначения доступных модулей, отзыв целевых сессий при изменении разрешений, CLI-сброс и self-service смена пароля с отзывом всех сессий; обычные аккаунты пока ограничены Angel Paint, для аккаунта без него показывается отказ до загрузки редактора. Auth-запросы интерфейса проверяют API-contract header и используют общий 12-секундный таймаут до конца JSON-ответа с поддержкой отмены. API contract v5 маркирует `401` из-за отсутствующей Entropy-сессии отдельным заголовком; общий frontend API запускает проверку cookie, а Paint перезагружается через session bootstrap по тому же сигналу. Telegram Mini App `401` без маркера и `403` по правам не считаются окончанием сессии. |
| Angel Paint | `frontend/modules/angel-paint/`, `frontend/public/angel-paint/` | Отдельная Vite-сборка с MIT-лицензией редактора, локальным IndexedDB-хранилищем и статическими шаблонами |
| Локальный coding agent | `workspace_agent.py`, `workspace_agent_composer.py`, `workspace_agent_errors.py`, `workspace_agent_runtime.py`, `workspace_files.py`, `workspace_agent_audit.py`, `workspace_agent_cli.py`, `workspace_agent_telegram.py` | Workflow владеет proposal/review/apply; composer отдельно работает с локальной моделью; runtime связывает ядро и адаптеры. CLI и отдельный Telegram-адаптер показывают diff и требуют ручной `/apply`; `/history` читает только метаданные аудита. Публичный HTTP API не открывается |
| Локальные события агента | `workspace_agent_events.py`, `workspace_agent_http.py`, `observability_store.py`, Argus UI | Отдельный loopback URL и токен; строгий контракт событий, без prompt/diff/содержимого файла. Cloudflare-запросы отклоняются общей private API границей. События опциональны и best-effort |

`app.py` пока остаётся композиционным корнем и HTTP-адаптером: он содержит больше кода, чем один только запуск сервера, но доменные запросы постепенно вынесены в отдельные обработчики и сервисы. Не выноси строки в новые файлы только ради размера: сначала должна появиться ясная самостоятельная ответственность и тестируемая граница.

## Режимы запуска и порты

Это альтернативные экземпляры приложения, а не копии одного backend. Если запускать несколько режимов одновременно, у каждого могут быть собственные процессы, конфигурация и база.

| Режим | Процессы / контейнеры | Адреса с Windows | База |
| --- | --- | --- | --- |
| Прямая разработка | Vite frontend + Python backend; PostgreSQL — отдельный сервис | Vite `5174`, backend `8765` | Из корневого `.env` |
| Docker Compose | `frontend` (Nginx), `backend` (Python), `postgres` | frontend `5185`, backend health `8786`; порт БД не публикуется | Отдельный Docker volume `entropy-postgres-data` |
| Kubernetes demo | frontend и backend Deployments + PostgreSQL StatefulSet | `kubectl port-forward` обычно открывает frontend на `5174` | PVC в namespace `entropy-demo` |

Например, в Compose `5185:8080` означает: Windows принимает соединение на `5185`, а Nginx внутри frontend-контейнера слушает `8080`. Nginx пересылает API к backend по внутреннему имени сервиса и его порту `8765`. PostgreSQL слушает `5432` внутри сети Compose; хост-порт не нужен браузеру.

Nginx и Vite отдают одинаковые `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options` и `Permissions-Policy`; проверка `/` сверяет их в `scripts/check_demo.ps1`. У Vite есть узкий GET/HEAD rewrite `/angel-paint/app/` → собранный `index.html`: в отличие от Nginx `try_files`, dev-server иначе возвращает основной SPA entrypoint. Production Nginx задаёт отдельные Content Security Policy для Entropy и Angel Paint: редактору нужны WebAssembly, Google Fonts и запросы к model hub. Vite development намеренно не применяет эти CSP, чтобы не ломать HMR. Production demo-check сверяет оба заголовка, а изолированный Docker CI smoke проверяет `nginx -t` и оба фактических HTTP-заголовка.

Compose, прямой запуск и Kubernetes могут обслуживать разные локальные базы. Успешная проверка одного режима не подтверждает состояние другого. При выборе URL сначала проверь, какой frontend открыт и к какому backend он проксирует запросы; для этого есть `scripts/inspect_local_services.ps1` и `scripts/check_demo.ps1`.

## Долгие задачи и локальный агент

Обычные запросы к модели принимаются backend-ом и выполняются ограниченным пулом потоков процесса. Очередь и активные ходы координируются внутри одного backend-процесса; Kubernetes demo оставляет одну реплику. Это не общая очередь для горизонтально масштабируемых экземпляров.

Workspace Agent разделяет обработку локальной модели (`workspace_agent_composer.py`) и управление proposal-ами (`workspace_agent.py`); `workspace_agent_runtime.py` соединяет эти сервисы для CLI и отдельного host-процесса Telegram. Оба режима обращаются к Ollama прямым loopback HTTP без системных прокси и перенаправлений; выбранный файл не отправляется в OpenAI. `/diff` показывает изменённые строки, `/apply ID` подтверждает запись на этом ПК. Агент не имеет shell, не запускает тесты и не получает доступ через Cloudflare tunnel. См. [подробный runbook](WORKSPACE_AGENT.md).

## Как менять систему

Для нового пользовательского действия проследи существующий поток: компонент → `frontend/src/api.ts` → HTTP handler → доменная операция → store или интеграционный адаптер. Держи проверку данных у HTTP/domain boundary, SQL — в store-слое, а UI-состояние — у компонента или hook-а, который его использует. Изменение структуры БД требует новой Alembic migration и теста совместимости.

Подходящие проверки лежат рядом с ответственностью: `tests/` для Python и API, `frontend/scripts/test-*.cjs` для утилит и UI-контрактов, `frontend/scripts/check-interactions.cjs` для интерактивных элементов, PowerShell regression scripts для Windows launchers. Основной локальный набор — команды из [README](../README.md).

Текущие ограничения, которые важно помнить при ревью:

- UI/API карьерного трекера рассчитаны на локальную работу; карьерные API не должны становиться публичными через туннель.
- Часть задач сохраняет статус в БД, но работа уже начатого запроса модели не восстанавливается после аварийного перезапуска.
- n8n, Qdrant, Telegram, модель и Docker Desktop/Kubernetes требуют отдельной конфигурации; локальные unit-тесты не подтверждают доступность этих сервисов.
- Ручной локальный Compose-dump и восстановление архива в отдельный сетево-изолированный контейнер описаны в [runbook резервного копирования](BACKUPS.md); они не заменяют расписание, шифрование, off-site-копию, retention и репетицию восстановления на целевом сервере.
- Локальные аккаунты, сессии, защита приватного API и диагностический smoke-check покрыты тестами; ограничитель входа хранит состояние только в памяти одного процесса и не координирует лимиты между backend-репликами. Перед публичной эксплуатацией ещё нужны вход через целевой HTTPS-домен и прокси, проверка cookie на этом origin и репетиция сброса пароля на развёрнутом окружении. Также остаются расписание, шифрование, off-site-копия и retention бэкапов, устойчивый worker и миграционная стратегия для нескольких backend-экземпляров.
