# Локальный запуск Entropy в Windows

## Самый простой запуск: Docker Compose

Это локальный demo-режим: PostgreSQL, backend и frontend запускаются одной командой. Compose не передаёт в контейнеры обычные параметры приложения из корневого `.env`, но CLI автоматически читает этот файл для подстановки Compose-переменных, если не передан `--env-file`. Поэтому в команде ниже явно выбран безопасный пример `.env.docker.example`; содержимое `.env.docker` и параметры запуска напрямую через Python на неё не влияют. Переменные `ENTROPY_DOCKER_*`, заданные в текущем PowerShell, имеют приоритет над env-файлом. Telegram polling, webhook заказов, RAG и платная модель в этом примере выключены.

1. Запусти Docker Desktop и дождись, пока Docker Engine станет готов.
2. Открой PowerShell и выполни из папки проекта:

   ```powershell
   Set-Location 'D:\Gam3s\Projects\Entropy'
   New-Item -ItemType Directory -Force .\data | Out-Null
   foreach ($name in 'entropy_memory.md', 'career_profile.md') {
       $path = Join-Path .\data $name
       if (-not (Test-Path -LiteralPath $path)) {
           New-Item -ItemType File -Path $path | Out-Null
       }
   }
   docker info
   docker compose --env-file .env.docker.example up --build -d
   ```

   Подготовка создаёт пустые файлы только при их отсутствии и не перезаписывает существующий профиль.

3. Открой <http://127.0.0.1:5185>.
4. Перед демонстрацией можно проверить запуск:

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_demo.ps1 -ComposeEnvFile '.env.docker.example'
   ```

   Для каждого сервиса отдельно скрипт определит опубликованный порт выбранного Compose-проекта; для прямого запуска использует стандартные порты (`8765` и `5174`). Передавай тот же env-файл, что использовал при запуске: `-ComposeEnvFile '.env.docker.example'` для demo или `-ComposeEnvFile '.env.docker'` для своей конфигурации. Если запускал через `-p`, добавь то же имя в `-ComposeProjectName`. Параметры `-BackendBaseUrl` и `-FrontendBaseUrl` позволяют указать адреса явно. При явном Compose-выборе скрипт завершится с ошибкой, если сервисный порт не найден, вместо проверки другого локального процесса.

Если скрипт советует пересобрать Compose-сервисы, используй те же значения `-ComposeEnvFile` и `-ComposeProjectName`, что и при проверке. Скрипт включит их в подсказку сборки, чтобы сохранить режим, порты и настройки.

### Запуск Compose с `.env.docker`

Команда выше запускает demo с безопасными настройками из `.env.docker.example`. Чтобы применить персональные Docker-настройки из локального `.env.docker`, передавай этот файл явно:

```powershell
docker compose --env-file .env.docker up --build -d
docker compose --env-file .env.docker port frontend 8080
docker compose --env-file .env.docker port backend 8765
```

Первая команда покажет фактические адреса контейнеров; проверка `check_demo.ps1` найдёт их автоматически. Если в `.env.docker` установлен `ENTROPY_DOCKER_MODE=live`, запросы к модели могут расходовать OpenAI API. Для demo без платной модели оставь `ENTROPY_DOCKER_MODE=demo`.

В live-режиме backend записывает в stdout отдельную JSON-строку `model_request` для каждого вызова модели: тип операции, модель, длительность и доступные счётчики токенов из ответа API. Промпт, ответ, текст API-ошибки и ключ в метрики не попадают. Для Compose смотри логи с тем же env-файлом, что использовался при запуске, например `docker compose --env-file .env.docker.example logs -f backend`; при прямом запуске записи видны в окне PowerShell с backend. Это счётчики токенов, не оценка стоимости: для неё нужны актуальные тарифы модели.

Остановить контейнеры:

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
docker compose --env-file .env.docker.example down
```

При остановке используй тот же env-файл, что и при запуске: для персональной конфигурации — `docker compose --env-file .env.docker down`. Не добавляй `-v`: он удалит локальную demo-базу. Compose по умолчанию использует host-порты `8786` и `5185`, поэтому прямой Python/Vite запуск на `8765` и `5174` может работать параллельно.

Полезные страницы:

- Workspace: <http://127.0.0.1:5185>
- Карьерный трекер: <http://127.0.0.1:5185/#applications>
- Argus: <http://127.0.0.1:5185/argus>
- Mini App preview: <http://127.0.0.1:5185/miniapp?preview=1>
- Angel Paint: <http://127.0.0.1:5185/angel-paint/app/>
- Backend health: <http://127.0.0.1:8786/health>

Перед заметными локальными изменениями Compose-базы можно создать ручной архив PostgreSQL командой из [runbook резервного копирования](BACKUPS.md). Для него нужно использовать тот же `.env.docker` и, если задано, то же имя Compose-проекта, что и при запуске. Там же описана отдельная репетиция восстановления в изолированный временный контейнер.

## Разработка напрямую: Python + Vite

Выбирай этот способ, когда нужно использовать локальный `.env`, Windows PostgreSQL или тестировать интеграции. Не запускай его одновременно с Compose на тех же портах.

Если корневого `.env` ещё нет, создай его из безопасного примера и настрой локальный адрес PostgreSQL. Реальные ключи храни только в `.env` и не отправляй их в Git:

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
if (-not (Test-Path -LiteralPath .\.env)) { Copy-Item .\.env.example .\.env }
notepad .\.env
```

Подробный список настроек интеграций смотри в [SETUP.md](SETUP.md).

### Однократная подготовка

Пропусти шаги, если `.venv` и `frontend\node_modules` уже существуют.

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location .\frontend
npm.cmd install
```

### Запуск

Используй два окна PowerShell.

**Окно 1 — PostgreSQL и backend:**

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
Get-Service *postgres*
```

Убедись, что служба PostgreSQL, указанная в локальном `.env`, запущена. Если она остановлена, запусти её из PowerShell с нужными правами; имя службы зависит от установленной версии. Затем:

```powershell
& .\.venv\Scripts\python.exe -m alembic upgrade head
& .\.venv\Scripts\python.exe app.py
```

Оставь окно открытым. Backend слушает `http://127.0.0.1:8765`. Проверь его из третьего окна:

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health'
```

При успехе ответ содержит `status: ok` и `database: ok`. Ошибка 503 означает, что backend запущен, но не подключился к настроенной базе. Не запускай миграции, пока не убедишься, что `.env` указывает на нужную базу.

**Окно 2 — frontend:**

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy\frontend'
Remove-Item Env:ENTROPY_PUBLIC_TUNNEL_HOST -ErrorAction SilentlyContinue
npm.cmd run dev -- --port 5174 --strictPort
```

По умолчанию Vite направляет `/api` на backend `127.0.0.1:8765`. Если backend слушает другой локальный порт, укажи его перед запуском Vite, например `$env:ENTROPY_BACKEND_PORT = '8782'`. Цель прокси ограничена loopback-адресом, а номер порта проверяется. При первом ответе backend без актуального API-контракта Vite один раз предупредит в своём окне; проверь порт и перезапусти backend из текущего checkout.

После `npm.cmd run dev` Angel Paint доступен по адресу <http://127.0.0.1:5174/angel-paint/app/>. Перед запуском npm автоматически собирает отдельный editor bundle; Vite направляет этот URL на его `index.html`, как Nginx в Docker-режиме.

Открой нужную страницу по адресам выше. Остановить backend и frontend можно через `Ctrl+C` в их окнах.

`.env` читается при запуске backend. После его изменения останови старый Python-процесс через `Ctrl+C` и снова запусти `app.py`. Vite также нужно перезапустить после изменения `ENTROPY_PUBLIC_TUNNEL_HOST`. Если `npm` заблокирован политикой PowerShell, используй `npm.cmd`, как в примерах.

### Проверка локального запуска

Из корня проекта выполни:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_demo.ps1
```

Когда оба Compose-сервиса запущены, проверка получает их порты командой `docker compose port` в режиме чтения; если Compose mapping недоступен, используются прямые адреса Python/Vite `8765/5174`.

Если checker запущен сразу после `docker compose up`, он до 15 секунд ждёт готовности backend и базы, повторяя ошибки соединения и временные `502/503/504`; на экране появится `WAIT`. Остановленный сервис всё равно будет отмечен как недоступный по истечении этого окна; устаревший API-контракт обнаруживается сразу.

`PASS` означает, что проверка прошла. `WARN` о Telegram или Mini App order webhook означает, что соответствующий внешний путь не настроен; при этом локальные страницы и API могут работать. Для RAG обычный smoke-check подтверждает только загрузку URL и токена, а соединение с n8n/Qdrant проверяется отдельно. Скрипт не создаёт заказ, не сохраняет тестовую вакансию и не вызывает модель.

Если включена аутентификация, checker отдельно проверяет `/api/auth/session`, а приватные API пропускает с причиной `login required`: он не использует и не запрашивает пароль. Публичные страницы, health endpoint и защита private API от Cloudflare-запросов остаются частью проверки.

Если checker сообщает, что аутентификация отключена, локальные запросы к API не требуют сессии. Отдельный Cloudflare guard всё ещё блокирует приватные API-запросы, пришедшие через этот edge. Держи backend на loopback; перед другим публичным ingress включи auth и проверь, что reverse proxy сохраняет защитные заголовки, затем запусти `check_auth.ps1` и `check_demo.ps1`.

Checker определяет Vite dev-сервер по `/@vite/client`: для него проверяются доступность ресурсов и API-прокси, но не production Cache-Control. Для production frontend он отдельно требует `no-store` для HTML и годовой immutable-кэш для content-hashed JS/CSS. Это позволяет использовать те же диагностики при прямом локальном Vite-запуске.

Чтобы отдельно проверить именно вход, cookie-сессию и выход, запусти локальный auth smoke-check:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_auth.ps1
```

Без параметров скрипт узнаёт опубликованный Compose frontend через `docker compose port frontend 8080`; например, если Compose выдал `5187`, он проверит именно его. Если Compose не запущен, используется прямой Vite по умолчанию на `5174`. Если стек запускался с другим Compose env-файлом или именем проекта, передай те же параметры, например `-ComposeEnvFile '.env.docker' -ComposeProjectName 'entropy'`. Для другого локального frontend можно явно задать `-BaseUrl 'http://127.0.0.1:5187'`.

Скрипт сначала убеждается, что закрытый API отвечает `401` без сессии, затем запрашивает логин и пароль через защищённое окно/приглашение PowerShell. Redirects отключены, чтобы логин не продолжился на другом адресе. В PowerShell 6+ системный proxy явно обходится; Windows PowerShell 5.1 остановится до запроса пароля, если настроенный proxy не обходит этот loopback. Проверка создаёт и отзывает одну временную auth-сессию, но не создаёт и не меняет рабочие данные Entropy. Пароль не передаётся в аргументах процесса и не выводится. Для HTTPS на локальном loopback можно передать соответствующий URL; удалённый сервер этим скриптом не проверяется.

После запуска Compose временный `502/503/504` или ошибка соединения на auth-session endpoint повторяется до 15 секунд, прежде чем скрипт попросит пароль. Это ожидание можно изменить через `-BackendStartupGraceSec`; значение `0` отключает повторы и удобно для быстрой проверки недоступного сервера. Ошибка контракта, некорректный ответ и другие HTTP-коды не считаются медленным стартом и завершаются сразу.

Обычная проверка не обращается к n8n или Qdrant. Для отдельной проверки live RAG есть явный флаг `-CheckRagConnectivity`:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_demo.ps1 -CheckRagConnectivity
```

Он отправляет в оба RAG-раздела по одному фиксированному общему вопросу через backend, проверяет API-контракт и соответствие scope, но не печатает найденные документы. Каждый запуск создаёт два безопасных события Argus и расходует две executions n8n. Если запускаешь не Compose и адреса нестандартные, добавь `-BackendBaseUrl` и `-FrontendBaseUrl`. Запускай этот режим только когда действительно нужна проверка облачного поиска; если workflow выдаёт HTTP 500, сначала посмотри первый упавший узел в n8n **Executions**.

Для production-сборки frontend скрипт также сравнивает имя JS-бандла, который отдаёт сервер, с локальным `frontend/dist/index.html`. Если имена отличаются, появится `WARN`: контейнер может быть собран из старой версии. Для demo Compose пересобери только frontend, затем запусти его без зависимостей:

```powershell
docker compose --env-file .env.docker.example build frontend
docker compose --env-file .env.docker.example up -d --no-deps frontend
```

Повтори проверку. Если стек запущен с личным `.env.docker`, укажи его вместо примера в обеих командах. `--no-deps` не перезапускает backend после сборки. Отличие имени — диагностический сигнал, а не доказательство: разные исходники или настройки сборки тоже дадут разные бандлы. Vite dev-сервер этот тест пропускает.

Если `check_demo.ps1` сообщает о несовместимой версии API, backend-процесс запущен из старого состояния проекта. Не запускай второй процесс на том же порту: найди окно PowerShell/PyCharm, которое владеет старым процессом, останови его через `Ctrl+C`, затем снова запусти backend по команде выше. Для диагностики портов используй `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\inspect_local_services.ps1`; инспектор ничего не останавливает, не выводит командные строки и показывает PID родительского shell, чтобы было проще найти нужное окно.

## Telegram Mini App через Cloudflare Quick Tunnel

Для обычного локального preview туннель не нужен. Этот раздел — только для проверки Mini App внутри Telegram. Используй прямой запуск Python + Vite из предыдущего раздела; Compose намеренно не получает локальные Telegram credentials.

1. Убедись, что backend и Vite уже работают. Останови старое окно `cloudflared` через `Ctrl+C`.
2. В отдельном PowerShell запусти Quick Tunnel на Vite:

   ```powershell
   cloudflared tunnel --url http://127.0.0.1:5174
   ```

   Если `cloudflared` не найден, запусти установленный `cloudflared` по его локальному пути.

3. Скопируй выданный адрес `https://<host>.trycloudflare.com`. В окне frontend останови Vite через `Ctrl+C`, затем запусти его с новым host:

   ```powershell
   Set-Location 'D:\Gam3s\Projects\Entropy\frontend'
   $env:ENTROPY_PUBLIC_TUNNEL_HOST = '<host>.trycloudflare.com'
   npm.cmd run dev -- --port 5174 --strictPort
   ```

4. В локальном `.env` установи `ENTROPY_MINIAPP_PREVIEW=0`, укажи `TELEGRAM_MINIAPP_URL=https://<host>.trycloudflare.com/miniapp` и включи `ENTROPY_TELEGRAM_POLLING=1`, если этот backend должен отвечать на `/start`. Обнови URL Mini App в BotFather и перезапусти backend.
5. Если n8n отправляет события обратно в Argus, замени старый Quick Tunnel host в callback-узлах. Секрет callback задаётся отдельно через `ENTROPY_N8N_EVENT_TOKEN` и credential n8n. `ENTROPY_N8N_WEBHOOK_URL` — адрес входящего webhook n8n, он не является адресом туннеля.

Quick Tunnel выдаёт временный публичный адрес, который меняется при новом запуске. При включённом `ENTROPY_PUBLIC_TUNNEL_HOST` Vite открывает через него только необходимые API Mini App и callback; приватные рабочие API не предназначены для доступа через туннель. Не вводи через публичный адрес секреты или реальные пользовательские данные. Не включай polling, если другой процесс или webhook уже получает updates этого Telegram-бота.

Подробности о настройке Telegram и n8n — в [SETUP.md](SETUP.md). Общий Docker/Kubernetes контур описан в [DOCKER_KUBERNETES.md](DOCKER_KUBERNETES.md).

## Подготовка к записи видео

Два режима запускают backend на отдельных портах; обоим нужна `.venv`. Demo preview создаёт собственную синтетическую SQLite-базу, а режим с live-моделью использует отдельную подготовленную rehearsal-базу.

**Без внешних вызовов — demo preview на `8810` и Vite на `5210`:**

```powershell
# Окно 1 — отдельный backend и синтетическая база
Set-Location 'D:\Gam3s\Projects\Entropy'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_video_preview.ps1 -Port 8810 -FrontendPort 5210

# Окно 2 — интерфейс, направленный на этот backend
Set-Location 'D:\Gam3s\Projects\Entropy\frontend'
$env:ENTROPY_BACKEND_PORT = '8810'
npm.cmd run dev -- --host 127.0.0.1 --port 5210 --strictPort
```

Preview создаёт новую пустую SQLite-базу, применяет миграции и добавляет три вымышленные вакансии, одно запланированное действие и завершённую синтетическую задачу. Действие заполняет карьерный виджет «Следующий шаг». Preview не копирует репетиционную или основную базу. Telegram polling, n8n, RAG webhook и live-модель отключены; заказы записываются только в эту синтетическую базу. Для повторного запуска backend с той же базой можно добавить `-ReuseLatest`; скрипт выберет только базу с именем `video_preview_synthetic_*.db`. Открой <http://127.0.0.1:5210/?focus=task#tasks>. Оба процесса останови через `Ctrl+C` в соответствующих окнах.

Если Vite использует нестандартный порт, укажи его в backend-команде через `-FrontendPort` и запусти Vite с тем же `--port`. При отдельном backend-порту укажи его Vite через `$env:ENTROPY_BACKEND_PORT`; пример с портами `8810` и `5210` — в [VIDEO_REHEARSAL.md](VIDEO_REHEARSAL.md).

**Изолированная репетиция с live-моделью на `8766`:**

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_video_rehearsal.ps1
```

Просмотр уже сохранённого примера не вызывает модель. Новые запросы используют OpenAI и могут тарифицироваться. Telegram polling выключен. Открой <http://127.0.0.1:8766/?focus=task#tasks> и останови сервер через `Ctrl+C`.

Подробный сценарий записи: [VIDEO_REHEARSAL.md](VIDEO_REHEARSAL.md). Перед репетицией проверь, что порт выбранного режима свободен; не останавливай незнакомый процесс по PID.

## Частые ошибки

### Windows: Vite завершился с `EBUSY` при пересборке Angel Paint

Сгенерированная папка `frontend/public/angel-paint/app/` исключена из
наблюдения Vite: во время сборки Windows может заблокировать файл, на который
dev-сервер пытается поставить watcher. Исходники основного интерфейса
продолжают обновляться через HMR. После пересборки Angel Paint перезагрузи
страницу редактора вручную; новые файлы по-прежнему раздаются как static assets.
Изменение `server.watch` требует перезапуска Vite.

- **Docker Engine недоступен:** запусти Docker Desktop, дождись готовности и повтори `docker info`.
- **Порт уже занят:** Compose по умолчанию использует `8786/5185`, а прямой запуск — `8765/5174`. Если занят порт Compose, выбери другие значения `ENTROPY_DOCKER_BACKEND_PORT` и `ENTROPY_DOCKER_FRONTEND_PORT`; если занят порт прямого сервера, останови только тот процесс, который запускал сам, через `Ctrl+C` в его окне.
- **Vite пишет `host is not allowed`:** для Telegram-туннеля задай актуальный `ENTROPY_PUBLIC_TUNNEL_HOST` до запуска Vite; для локального просмотра удали переменную и перезапусти Vite.
- **После изменения `.env` результат прежний:** перезапусти backend. Переменные уже работающего процесса автоматически не обновляются.

Если нужна практика Kubernetes или отдельный Compose live-профиль, начни с [DOCKER_KUBERNETES.md](DOCKER_KUBERNETES.md).
