# Первый RAG-срез через Qdrant и n8n

## Последняя проверка — 24 ноября 2026

Локальная конфигурация RAG загружена, однако два общих запроса к cloud Search workflow (career и entropy_product) ответили HTTP 500 с общим `Error in workflow`. Данные и credentials не менялись; запросы не записывают точки в Qdrant. Исторические успешные проверки ниже не подтверждают текущее состояние опубликованного workflow.

Локальные тесты `tests/test_n8n_workflow_templates.py` исполняют Code nodes из экспортированного Search-шаблона на обеих областях, проверяют фильтр scope, ограничения вопроса и форму цитат. Это проверяет файл в репозитории; опубликованный workflow и его credentials тест не читает.

Чтобы локально повторить проверку после диагностики n8n, запусти `scripts/check_demo.ps1` с параметром `-CheckRagConnectivity`. Этот opt-in тест отправляет два общих вопроса через backend, проверяет API-контракт и scope каждого источника, не печатает текст документов и создаёт два безопасных события в Argus. Он расходует две n8n executions. При HTTP-ошибке сначала открой в n8n **Executions**, выбери последний упавший `entropy-rag-search` и проверь первый узел с ошибкой. До этого не меняй credentials, не импортируй шаблон поверх текущего workflow и не публикуй изменения.

Экспорты создают отдельные тестовые workflow:

- entropy-rag-seed-mock.json создаёт коллекцию entropy_knowledge, keyword-индексы для `scope` и `source_id`, затем загружает четыре mock-документа. Тот же защищённый seed webhook принимает карьерный профиль массивом секций `career_profile_chunks` и upsert-ит его отдельными стабильными ID.
- entropy-rag-search.json ищет до пяти фрагментов по областям career или entropy_product и возвращает текст, source_id и ссылку Google Drive, если она есть в payload. Backend пропускает только HTTPS-ссылки на drive.google.com и docs.google.com.

## Исторические успешные проверки — 11 ноября 2026

- Оба workflow импортированы и опубликованы в n8n; Qdrant и отдельные webhook credentials настроены в самом n8n.
- Mock seed и поиск по `career` / `entropy_product` проверены. Career-профиль проиндексирован отдельно от mock-кандидата.
- Живой mock-поиск по `entropy_product` вернул 4 результата; 2 Drive-документа были без `source_url`. Обновлённый backend сформировал для них безопасные ссылки по file ID и вернул читаемые цитаты. Модель и запись событий для этой проверки не запускались.
- Вручную собранный Google Drive index workflow успешно выполнен: две папки, четыре найденных документа, четыре подготовленных фрагмента, очистка предыдущих фрагментов и upsert в Qdrant завершились успешно. Повторный запуск прошёл без обнаруженных повторов по `source_id` + заголовку.
- 14 ноября локальный seed export дополнен созданием keyword-индекса `source_id`: Drive-index удаляет прежние фрагменты по этому полю. Это обновляет только файл в репозитории, опубликованный workflow в n8n остаётся без изменений.
- Telegram product RAG проверен реальным вопросом Kars о цене Entropy Box; ответ сохранил границы знаний и вывел названия источников без внутренних ID.
- `entropy-rag-drive-index.template.json` — экспорт Drive index workflow для восстановления. Из него удалены credentials, execution/pinned data, внутренний workflow ID и пользовательские Google Drive folder IDs. Заменители `REPLACE_WITH_CAREER_FOLDER_ID` и `REPLACE_WITH_ENTROPY_PRODUCT_FOLDER_ID` нужно заменить на ID своих папок и вручную назначить Google Drive и Qdrant credentials после импорта.
- Опубликованный Search workflow может не возвращать `source_url` из Qdrant. Обновлённый backend безопасно строит ссылку `drive.google.com/open?id=…` для результатов `kind=drive` с валидным Drive file ID. Опциональная правка ниже сохраняет исходный `webViewLink`; импортировать второй активный workflow с тем же webhook path нельзя.
- Шаблон помечен неактивным. Не включай его и не запускай на живом корпусе до проверки credentials, folder IDs и выбранной Qdrant collection.

Пункты ниже описывают первоначальную настройку нового n8n workspace. В существующей конфигурации Kars workflow уже подключены; повторно создавать credentials или импортировать поверх них без необходимости не нужно.

Embeddings создаёт Qdrant Cloud Inference моделью intfloat/multilingual-e5-small; отдельный ключ провайдера модели не нужен. Бесплатная модель размещена в США, даже если кластер находится в EU. Production workflow опубликован: оба webhook используют Header Auth. Поиск по карьерной области и продуктовой области проверен после индексации mock-набора и профиля.

## Подготовка credentials в n8n

Здесь участвуют **три разных направления авторизации**. Не используй один credential как общий ключ для всех соединений.

| Направление | Где настраивается | Что должно совпадать |
| --- | --- | --- |
| Entropy backend → n8n RAG webhook | Authentication у `Search trigger` / `Seed trigger` | Header name `X-Entropy-RAG-Token`; значение — `ENTROPY_RAG_WEBHOOK_TOKEN` в backend `.env` и в credential n8n |
| n8n → Qdrant | Authentication в Qdrant HTTP Request nodes | Qdrant API key. Для Header Auth поле **Name** должно быть `api-key`, **Value** — Database API key из Qdrant Cloud |
| n8n → Entropy Argus callback | Заголовок в callback HTTP Request nodes | Header name `X-Entropy-Event-Token`; значение должно совпадать с `ENTROPY_N8N_EVENT_TOKEN` в backend `.env` |

Отдельно: **Entropy backend → n8n order webhook** использует URL `ENTROPY_N8N_WEBHOOK_URL` и POST JSON без токена в текущей реализации (`entropy_app/n8n.py`). Это не один из двух RAG webhook credentials.

### Qdrant credentials

В HTTP Request nodes выбери Authentication → Predefined Credential Type → Qdrant API и уже созданный Qdrant credential, если такой вариант доступен. Это подтверждено в текущей конфигурации n8n Kars. Если в твоей версии n8n его нет, создай credential типа Header Auth:

- Внутри credential поле **Name** (это имя HTTP-заголовка) — `api-key`.
- Поле **Value** — Qdrant Database API key.

Имя самого credential в списке n8n может быть, например, `Qdrant RAG HTTP`; это просто подпись credential. Выбери его в обоих HTTP Request nodes каждого workflow.

### RAG webhook credentials

Для обоих Webhook triggers выбери Header Auth credential, у которого **Name** — `X-Entropy-RAG-Token`, а **Value** — тот же секрет, что `ENTROPY_RAG_WEBHOOK_TOKEN` в backend `.env`. Credential можно назвать в списке, например, `Entropy RAG webhook`; это отображаемая подпись, а не имя заголовка. JSON-экспорты не содержат credential ID или секрет: после импорта назначь credential вручную.

### Argus callback credential

Если в n8n workflow настроены обратные callbacks в backend, создай/выбери Header Auth credential с **Name** `X-Entropy-Event-Token` и **Value**, совпадающим с `ENTROPY_N8N_EVENT_TOKEN` в backend `.env`. URL callback должен вести на `POST https://<текущий-туннель>/api/observability/events`. После смены Quick Tunnel обнови URL во всех callback-узлах. Проверка фактического совпадения — только тестовый заказ с успешным callback в Argus; локальный backend может подтвердить, что секрет загружен, но не раскрывает и не сравнивает его с n8n.

## Импорт и тест

1. Для новой настройки импортируйте два основных файла: `entropy-rag-seed-mock.json` и `entropy-rag-search.json`. Третий файл, `entropy-rag-drive-index.template.json`, — необязательный ручной индексатор Google Drive; импортируйте его отдельно только если настраиваете индексацию Drive.
2. После импорта назначьте credentials вручную. У каждого Qdrant HTTP Request node выберите credential с HTTP header `api-key`; Webhook triggers отдельно используют `X-Entropy-RAG-Token`.
3. Сначала откройте workflow mock seed и выполните тестовый webhook. Он создаст коллекцию и индексы `scope` и `source_id`; успешный ответ содержит `indexed_mock_points: 4`.
4. Затем откройте workflow search и отправьте JSON через тестовый webhook:

    {
      "scope": "career",
      "question": "Что делать, если я прислал вакансию без пояснений?"
    }

Code nodes в экспортированном Search workflow рассчитаны на режим Run Once for All Items и читают данные через $input.first().json. Не переключайте их на Run Once for Each Item без изменения формата результата.

Для проверки разделения данных повторите запрос со scope entropy_product и вопросом о том, утверждены ли цены.

`source_id` индекс нужен Drive-index workflow: перед заменой фрагментов он удаляет предыдущие точки по этому полю. Если у тебя уже опубликованы и работают существующие workflows, не импортируй эти файлы поверх них только ради обновления — сначала сравни настройки и проверь состояние индексов в Qdrant. Изменение локального экспорта не обновляет n8n автоматически.

## Опционально: передавать исходный webViewLink из Search workflow

Для Drive-результатов с валидным file ID ссылки уже работают через fallback backend. Этот шаг передаёт исходный `webViewLink` из payload, если он есть; он не требуется для показа ссылки. Папки и credentials уже настроены, поэтому не создавай второй Search workflow и не импортируй шаблон поверх существующего вслепую.

1. Открой опубликованный `Entropy — RAG search` и узел Code `Format cited results`.
2. Внутри `map((point) => ({ ... }))` добавь поле рядом с `kind`:

   ```js
   source_url: point.payload?.source_url ?? null
   ```

   Если это последнее поле объекта, не забудь запятую после предыдущей строки `kind: ...`.
3. Сохрани и опубликуй **этот же workflow**, чтобы сохранить его webhook path и назначенные credentials.
4. Отправь тестовый запрос и проверь, что в `results` пришёл `source_url`. Если поле отсутствует, backend всё равно построит ссылку для `kind=drive` по безопасному Google Drive file ID.
5. Перезапусти локальный Entropy backend, затем проверь карьерный ответ или Telegram product RAG. Backend принимает только HTTPS на точных хостах `drive.google.com` и `docs.google.com`; ссылки не передаются модели.

Google Drive может потребовать вход в аккаунт и разрешение на просмотр. Добавление ссылки не меняет доступ к документу.

Тестовые webhook URL n8n действуют во время ручного прослушивания. Локальный backend читает URL и webhook token из корневого `.env`; значения, заданные в окружении PowerShell или PyCharm, имеют приоритет над `.env`. После изменения настроек перезапусти backend. Не передавай webhook secret или API key в чат.

## Важно про mock corpus

Четыре mock-карточки сохраняются в seed workflow для проверки. Реальный профиль в workflow-файлы не встроен: он отправляется отдельным авторизованным запросом из локального `data/career_profile.md`, остаётся только в Qdrant и не записывается в Git. Повторный импорт профиля переиспользует ID `2001+index`. Drive index workflow запускается вручную; после восстановления тестируй его на разрешённых документах и проверь настройки сохранения execution-данных в n8n.
