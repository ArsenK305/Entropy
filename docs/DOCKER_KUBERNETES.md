# Docker и Kubernetes: локальный учебный контур

Этот контур существует отдельно от обычного запуска Entropy и использует собственную базу `entropy_demo`. По умолчанию это demo-режим. Переменные обычного Python-запуска из корневого `.env` не передаются сервисам Compose. Сам Compose автоматически читает корневой `.env` как источник подстановки `${...}`, если не указан `--env-file`; в этой конфигурации используются только переменные с префиксом `ENTROPY_DOCKER_`. Команды demo явно задают безопасный файл `.env.docker.example`, а live-career запускается с личным `.env.docker`.

## Docker Compose — одна команда

Установи и запусти Docker Desktop для Windows в режиме Linux containers. Из корня проекта подготовь приватные локальные файлы контекста, не перезаписывая существующие, и запусти Compose:

Compose по умолчанию использует host-порты `5185` для frontend и `8786` для backend; прямой запуск Python/Vite на `8765` и `5174` может работать параллельно.

### Как связаны контейнеры и порты

Compose поднимает три сервиса: frontend, backend и PostgreSQL. Это три отдельные роли одного приложения, а не три копии backend. Браузер открывает frontend; Nginx внутри frontend-контейнера передаёт API-запросы backend-сервису по внутреннему имени `backend`. Backend подключается к PostgreSQL по имени `postgres` внутри сети Compose.

```mermaid
flowchart LR
  Browser[Браузер Windows<br/>127.0.0.1:5185] -->|страницы и API через Nginx| Frontend[frontend · Nginx<br/>контейнер: 8080]
  Frontend -->|внутренняя сеть Compose| Backend[backend · Python<br/>контейнер: 8765]
  Backend -->|внутренняя сеть Compose| Postgres[postgres · PostgreSQL<br/>контейнер: 5432]
  Health[Локальная проверка backend<br/>127.0.0.1:8786] -->|опубликованный порт| Backend
```

| Сервис | Порт в контейнере | Порт Windows по умолчанию | Для чего |
| --- | ---: | ---: | --- |
| `frontend` | `8080` | `5185` | Workspace, Argus и Mini App; Nginx проксирует `/api` в backend |
| `backend` | `8765` | `8786` | Python API и health-check; браузер обычно обращается к нему через frontend |
| `postgres` | `5432` | не опубликован | База доступна backend-контейнеру внутри сети Compose |

Порт до двоеточия в публикации Compose — адрес на Windows, после двоеточия — порт внутри контейнера. Поэтому, например, `8786:8765` позволяет открыть health-check на `127.0.0.1:8786`, в то время как backend и frontend внутри Compose продолжают использовать `backend:8765`. Прямой режим разработки запускает отдельные процессы на `5174` и `8765`; он может сосуществовать с Compose, потому что это другие host-порты и отдельный способ запуска. Kubernetes — ещё один изолированный учебный контур с собственными Services и порт-forward.

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
New-Item -ItemType Directory -Force .\data | Out-Null
foreach ($name in 'entropy_memory.md', 'career_profile.md') {
    $path = Join-Path .\data $name
    if (-not (Test-Path -LiteralPath $path)) {
        New-Item -ItemType File -Path $path | Out-Null
    }
}
docker compose --env-file .env.docker.example up --build
```

Если порты `5185` или `8786` уже заняты и нужно оставить запущенный экземпляр, переопредели только host-порты в текущем PowerShell окне, например:

```powershell
$env:ENTROPY_DOCKER_FRONTEND_PORT = '5175'
$env:ENTROPY_DOCKER_BACKEND_PORT = '8766'
docker compose --env-file .env.docker.example up --build
```

Контейнеры и адреса внутри сети Compose останутся прежними; параметры меняют только локальные порты браузера и backend API.
Compose также передаёт выбранный frontend host-порт backend-процессу: тот разрешает браузерные write-запросы только с loopback Origin на настроенном frontend-порту и сохраняет проверку против внешних сайтов.

После сообщений о готовности открой:

- Workspace: <http://127.0.0.1:5185>
- Argus: <http://127.0.0.1:5185/argus>
- Mini App preview: <http://127.0.0.1:5185/miniapp?preview=1>
- Backend health: <http://127.0.0.1:8786/health>

Проверить этот demo-стек с точным env-файлом при определении опубликованных портов:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_demo.ps1 -ComposeEnvFile '.env.docker.example'
```

Подготовка создаёт пустые файлы только если их ещё нет; личное содержимое не перезаписывается. Compose завершится с ошибкой, если один из файлов удалили после подготовки, вместо того чтобы незаметно создать вместо него каталог. PostgreSQL, Alembic, backend и frontend запускаются как обычно. Backend-образ содержит только общие проектные файлы `AGENTS.md`, `LEARNING.md`, `docs/CHARTER.md` и `docs/MVP.md`; `.dockerignore` исключает папку `data`. Compose монтирует в backend только два конкретных файла контекста с записью: это нужно экрану **Память**, который сохраняет изменения пользователя только в `entropy_memory.md` и `career_profile.md` через allowlist и проверку версии. В обычном локальном запуске файл обновляется атомарно; отдельный Docker bind mount не поддерживает rename поверх файла, поэтому контейнер использует версионно-проверенную запись на месте и восстанавливает исходное содержимое при ошибке записи. Остальные файлы из `data/` контейнеру не доступны через bind mount. Экран сохраняет выбор каждого файла по рабочей области: карьерный профиль включён в `career` по умолчанию, а в `general` выключен и требует подтверждения. Backend публикуется только на loopback; backend также блокирует приватные API через Cloudflare Tunnel. Telegram и Cloudflare не могут изменять эти файлы через публичные API. В demo-режиме внешняя модель не вызывается, а в live-режиме выбранные контексты отправляются настроенной модели.

Nginx передаёт `CF-Ray` и `CF-Connecting-IP` в backend; backend закрывает запросы через Cloudflare Tunnel к перепискам, памяти, карьерным данным, Argus-журналу и поиску RAG. Публичный каталог Mini App доступен, а создание заказа требует проверки Telegram initData; callback n8n требует event-token. Локальная вкладка браузера продолжает пользоваться рабочими API напрямую. Интеграционный smoke в CI проверяет эти границы и наличие нужных context-файлов. Остановить контейнеры, сохранив demo-базу, можно через `Ctrl+C`, затем:

```powershell
docker compose --env-file .env.docker.example down
```

Не добавляй `-v` к `docker compose down`: этот флаг удалит именованный том с demo-данными.

Для ручного архива Compose-базы используй [runbook PostgreSQL backup](BACKUPS.md) и обязательно передай тот же env-файл и имя Compose-проекта, с которыми запущена база. После архива можно отдельно отрепетировать его полное восстановление во временный сетево-изолированный контейнер. Эти инструменты не архивируют Kubernetes PVC и не заменяют серверную стратегию хранения резервных копий.

## Карьерный режим с OpenAI и RAG

Для работы с вакансиями приложение может использовать live-модель OpenAI и настроенный RAG webhook n8n. Личную Docker-конфигурацию храни отдельно в `.env.docker`:

```powershell
Copy-Item .env.docker.example .env.docker
notepad .env.docker
```

В `.env.docker` задай `ENTROPY_DOCKER_MODE=live` и перенеси из локального `.env` только `OPENAI_API_KEY`, `ENTROPY_RAG_SEARCH_WEBHOOK_URL` и `ENTROPY_RAG_WEBHOOK_TOKEN` в соответствующие переменные `ENTROPY_DOCKER_*`. Для RAG URL и токен обязательны вместе; токен должен совпадать с Header Auth credential webhook trigger в n8n. `check_demo.ps1` покажет только наличие этих значений и не проверит их совпадение или соединение с n8n/Qdrant. Не отправляй значения ключей в чат и не добавляй `.env.docker` в Git. Backend и PostgreSQL используют один `ENTROPY_DOCKER_DB_PASSWORD`. PostgreSQL применяет его только при первом создании тома; изменение переменной после этого само по себе не меняет пароль в уже созданной базе. Резюме подключается к backend контейнеру только для чтения из `data/career_profile.md`.

Если host-порты заняты, измени `ENTROPY_DOCKER_BACKEND_PORT` и `ENTROPY_DOCKER_FRONTEND_PORT` в `.env.docker`. Эти значения сохраняются между терминалами; переменные, заданные только через `$env:` в текущем PowerShell, действуют лишь для этого окна и могут привести к следующему запуску на других портах.

Перезапусти контейнеры с отдельным env-файлом:

```powershell
docker compose --env-file .env.docker up --build -d
```

Это включает внешние вызовы к OpenAI при отправке запросов и к n8n при поиске RAG; они могут тарифицироваться. Telegram polling и заказные callbacks остаются выключены. Чтобы вернуться к локальному demo без этих внешних вызовов, запусти `docker compose --env-file .env.docker.example up --build -d`.

## Kubernetes — следующий практический этап

Образ backend в Kubernetes содержит общие проектные файлы контекста, но локальные личные файлы `data/entropy_memory.md` и `data/career_profile.md` намеренно не копируются и не подключаются к кластеру. Раздел `#memory` отметит их как отсутствующие; live-карьерный запрос без профиля не выполняй. Если понадобится запускать карьерный сценарий в Kubernetes, сначала отдельно спроектируем локальное хранение этих файлов через Secret/volume и решим, какой контекст разрешено подавать модели. После такого подключения профиль останется выключенным для общей области.

1. В Docker Desktop включи **Kubernetes**, выбери provisioner **Kubeadm** и дождись статуса Ready. Текущий launcher собирает образы через `docker build` и не загружает их в узлы kind-кластера; для kind нужен отдельный `kind load docker-image` перед развёртыванием. Docker Desktop поддерживает оба provisioner-а, но этот проектный скрипт сейчас рассчитан на Kubeadm. Перед запуском проверь, что текущий `kubectl`-контекст называется `docker-desktop`: скрипт намеренно останавливается для других кластеров, чтобы случайно не развернуть demo в другом окружении. Подробнее: [типы кластера Docker Desktop](https://docs.docker.com/desktop/use-desktop/kubernetes/) и [загрузка образов в kind](https://kind.sigs.k8s.io/docs/user/quick-start/#loading-an-image-into-your-cluster).
2. Убедись, что локальный Vite не занимает порт `5174`, затем из корня проекта запусти. Скрипт также проверит порт до сборки образов и изменений в кластере:

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\k8s-demo-up.ps1
   ```

Скрипт сначала локально рендерит комплект через `kubectl kustomize k8s/demo`; если список или YAML повреждены, он остановится до сборки образов и изменений в кластере. Рендер можно посмотреть отдельно:

```powershell
kubectl kustomize .\k8s\demo
```

После preflight скрипт соберёт два локальных образа, создаст namespace `entropy-demo`, сгенерирует отдельный случайный пароль в Kubernetes Secret, поднимет PostgreSQL 16 по закреплённому image digest с PVC, выполнит миграцию отдельным Job, перезапустит оба deployment, чтобы они подхватили заново собранные образы с тегом `:local`, и дождётся готовности backend/frontend. Если migration Job завершится ошибкой или превысит тайм-аут, скрипт покажет последние 100 строк его логов. Затем он пробросит frontend на `http://127.0.0.1:5174`. Значения Secret не записываются в репозиторий и не печатаются.

Backend deployment намеренно использует `Recreate` и одну реплику. Сейчас долгие задачи выполняются в `ThreadPoolExecutor` внутри процесса, а при старте backend помечает оставшиеся активные записи как прерванные. Очередь ограничена шестью ходами на процесс: три выполняются одновременно, ещё три ждут; при заполнении API возвращает HTTP 429 до сохранения нового сообщения. Одновременно допускается только один активный или ожидающий ход на диалог; второй запрос в тот же диалог получает HTTP 409 до записи. Это локальная защита от неограниченного накопления запросов и гонки ответов, а не устойчивая или общая для pod очередь. Обычный rolling update может ненадолго запустить два pod одновременно: новый pod принял бы задачи старого за потерянные. `Recreate` сначала останавливает старый pod, затем запускает новый; во время обновления API кратковременно недоступен. Масштабирование и zero-downtime rollout требуют общей устойчивой очереди с владением задачами и безопасным восстановлением; до этого replicas не увеличивать.

GitHub Actions собирает оба образа и отдельно поднимает изолированный demo Compose-стек на чистой базе: применяет миграции, проверяет health/API/SPA-маршруты, приватность API за Cloudflare и непривилегированные UID, после чего удаляет только свои контейнеры и том. Манифесты Kubernetes статически проверяются по схемам версии 1.36.0. Это не заменяет применение в живой кластер: rollout и проверку возможностей самого Docker Desktop Kubernetes нужно выполнить после включения кластера.

**Состояние локальной проверки, 26 ноября 2026:** `kubectl kustomize` отрисовал комплект; 13 профильных Python-проверок, PowerShell-тест launchers и синтаксис прошли. Строгая проверка `kubeconform` по схемам Kubernetes 1.36.0 прошла для всех 9 ресурсов. Сейчас `kubectl` не имеет выбранного контекста, поэтому rollout не проверен. Чтобы выполнить его, включи в Docker Desktop кластер и дождись Ready; затем проверь `kubectl config current-context` и `kubectl get nodes`. Compose использует `5185`; для Kubernetes оставлен `-LocalPort 5175`, чтобы развернуть оба контура параллельно. Это локальная Kubernetes-репетиция; её workloads не используют `.env`, Telegram или облачный RAG.

Если Secret `entropy-demo-db` удалён, а claim `postgres-data-postgres-0` ещё существует, скрипт остановится. Случайный новый пароль не подойдёт к уже инициализированному PostgreSQL; восстанови исходный Secret, чтобы сохранить доступ к demo-данным.

При первом запуске, если Secret и PostgreSQL claim ещё не существуют, `k8s-demo-up.ps1` создаёт случайный локальный пароль и Kubernetes Secret из stdin. Если Secret отсутствует, скрипт сначала проверяет claim и прекращает запуск при ошибке проверки или при найденном томе: так он не создаст новый пароль, который не сможет открыть прежнюю базу.

Если порт занят, останови Vite или задай другой, например:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\k8s-demo-up.ps1 -LocalPort 5175
```

Проброс порта останавливается через `Ctrl+C`, но Kubernetes workloads продолжат работать. Чтобы их остановить и сохранить PVC с данными:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\k8s-demo-down.ps1
```

Состояние можно посмотреть командами:

```powershell
kubectl get pods,services,pvc -n entropy-demo
kubectl logs deployment/entropy-backend -n entropy-demo
```

## Что это демонстрирует

- Docker images разделяют frontend (Nginx) и Python backend.
- Compose связывает сервисы по именам; PostgreSQL остаётся отдельным контейнером с именованным томом.
- Kubernetes использует StatefulSet/PVC для demo-PostgreSQL, Deployments и Services для приложения, ConfigMap для несекретных настроек, Secret для demo-пароля, probes и resource requests/limits. Backend использует `/health/live` для startup/liveness, не зависящие от PostgreSQL, и `/health` для readiness, который подтверждает соединение с базой.
- Pod-ы не монтируют ServiceAccount token, поскольку demo-компоненты не вызывают Kubernetes API. Backend и frontend запускаются от отдельных непривилегированных UID, без повышения привилегий и дополнительных Linux capabilities, с профилем seccomp `RuntimeDefault`. Nginx слушает порт 8080 внутри контейнера; локальный адрес и service port остаются прежними.
- Alembic запускается отдельной Kubernetes Job до обновления backend.

Это учебный локальный стенд, не production deployment. Kubernetes demo не включает авторизацию: `ENTROPY_AUTH_ENABLED` не задан и backend использует значение по умолчанию `0`. Внешней точки входа в манифестах нет — Services имеют тип `ClusterIP`, а launcher открывает frontend через локальный `kubectl port-forward`. Не добавляй к этому demo Ingress, `NodePort` или `LoadBalancer` для доступа из интернета. Перед публичным развёртыванием нужны отдельный deployment-профиль с включённой авторизацией, созданный администратор, `Secure` cookie за HTTPS, проверка reverse proxy, резервного копирования и входа на целевом домене. Kubernetes demo также не подключается к Telegram и облачным workflow. Compose career mode отдельно включает только OpenAI и поиск через RAG webhook.

## Локальная проверка окружения

**25 ноября 2026:** `docker compose --env-file .env.docker.example config --quiet` завершился успешно; `kubectl kustomize .\k8s\demo` собрал 9 Kubernetes-ресурсов. Docker Desktop daemon в этот момент не отвечал, а у `kubectl` не был выбран context. Поэтому сборку образов, запуск Compose и применение манифестов в кластер не проверяли; существующие контейнеры и Kubernetes-данные не меняли. После запуска Docker Desktop можно повторить Compose-проверку и отдельно включить кластер Kubernetes для репетиции.

**Ранняя проверка 26 ноября 2026:** Docker Engine отвечал; `docker compose --env-file .env.docker.example config --quiet` и сборка обоих Compose-образов прошли. Отдельные временные контейнеры проверили Nginx `/healthz` и маршрут Angel Paint, а backend прошёл Alembic-миграции на SQLite в файловой системе самого контейнера и ответил на health/auth-session запросы. Smoke запускался с отключёнными внешними интеграциями; контейнеры остановлены, Compose-стек, локальная база и папка `data/` не затрагивались. `kubectl` и живой Compose-стек в этот раз не проверялись. `pip-audit` не нашёл уязвимостей в runtime и dev Python-зависимостях. `npm audit --audit-level=high` тогда сообщал одну high-уязвимость Fabric.js; в более поздней локальной проверке основной frontend уже мигрирован на Fabric 7.4.0, а аудит сообщил 0 уязвимостей. Docker Engine был недоступен при последней миграционной проверке: контейнеры не запускались и не менялись. Публичный VPS всё ещё требует HTTPS, настройки учётных записей, проверки бэкапов и smoke на настоящем домене.

**Дополнительная проверка, 26 ноября 2026:** `python -m unittest discover -s tests` прошёл: 585 тестов, 3 пропущены. Отдельная проверка PostgreSQL подняла уникальный контейнер с базой в `tmpfs`, применила миграции до `0024_user_accounts` и прошла 6 persistence-интеграционных тестов; контейнер автоматически удалён. Полный локальный Compose smoke прошёл на отдельном проекте и случайных свободных host-портах: PostgreSQL и миграции, health endpoints, API contract, маршруты за Cloudflare-заголовком, preview-заказ, создание отклика и история, доступность областей памяти, каталог и SPA-маршруты; UID backend/frontend равны 10001/101. Его временный volume, сеть и контейнеры удалены; тестовые context-файлы лежали в отдельной временной папке, затем она была удалена. Отдельный read-only запрос к текущему пользовательскому Compose backend на `8787` подтвердил health базы и включённую авторизацию; анонимная session проверена без чтения пользовательских записей. На Windows PowerShell 5.1 синтаксически проверены 9 скриптов; прошли mock-based проверки `test_auth_smoke.ps1`, `test_k8s_demo_launchers.ps1` и `test_local_service_inspector.ps1`, а также проверка offline-диагностики из CI. `actionlint` принял GitHub Actions workflow; строгая схема `kubeconform` для Kubernetes 1.36 признала действительными все 9 ресурсов в 6 файлах. Это статическая проверка: ничего не применялось к кластеру. `git diff --check` завершился с кодом 0; Git показал только предупреждения о будущем преобразовании окончания строк LF/CRLF. Временные QA-порты свободны. При проверке обнаружены уже работающие Docker-контейнеры Entropy и verify/import-check; их состояние и данные не менялись.

**Read-only диагностика работающего Compose, 26 ноября 2026:** `scripts/check_demo.ps1` для frontend `5187` и backend `8787` подтвердил health базы, включённую сессию, требование входа для приватного API, Cloudflare-защиту и загрузку `/`, `/argus`, Mini App и Angel Paint вместе с JS/CSS. Проверки форм приватных ответов пропущены, потому что скрипт не входит под пользовательским аккаунтом и не читает его данные. На момент этого среза checker ещё сообщал предупреждение по Fabric.js; последующая миграция основного frontend на Fabric 7.4.0 сняла этот advisory gate. Публичный VPS всё ещё требует HTTPS, создания и проверки аккаунтов, репетиции backup/restore и smoke на настоящем домене.

**Изолированная проверка авторизации в Compose, 26 ноября 2026:** отдельный чистый PostgreSQL-проект с включённой auth и синтетическим администратором подтвердил анонимный `401`, вход, защищённый HttpOnly/SameSite cookie, доступ к API после входа, logout и отзыв сессии. Временный стек, база и синтетический аккаунт удалены; база текущего Compose и реальные аккаунты не использовались.

**Изолированная запись локальной памяти через Compose, 26 ноября 2026:** authenticated browser-origin POST сохранил синтетическую заметку в отдельный host-файл, смонтированный в backend как одиночный bind mount. Проверены новая длина и точное содержимое host-файла; повтор со старой revision получил HTTP `409` и ничего не перезаписал. Временный стек, PostgreSQL volume и файлы после проверки удалены.

**Проверка Kubernetes context, 26 ноября 2026:** `kubectl kustomize .\k8s\demo` локально собрал 9 ресурсов (361 строка), однако `kubectl config current-context` не нашёл выбранный context, а `kubectl get nodes` не подключился к кластеру. Манифесты не применялись. Для следующей репетиции сначала включи или настрой локальный кластер в Docker Desktop, затем проверь `kubectl config current-context` и `kubectl get nodes`; текущие Compose-контейнеры от этого не зависят. При повторном запуске обоих PowerShell 5.1 launchers с отсутствующим context `up` завершился до сборки образов, а `down` — до масштабирования; понятные ошибки и нулевые побочные вызовы подтверждены regression-тестом.

Эти команды подтверждают разные этапы:

- `docker compose config` проверяет Compose-файл и подстановку переменных; он не собирает образ и не запускает контейнеры.
- `docker info` подтверждает, что Docker CLI может связаться с работающим daemon.
- `kubectl kustomize .\k8s\demo` собирает итоговые манифесты локально, но не обращается к кластеру.
- `kubectl config current-context` и `kubectl get nodes` проверяют выбранный context и доступность узлов. Только после этого `kubectl apply` меняет ресурсы кластера.

