# Telegram Private Assistant MVP

MVP-приложение для AI-ассистента личного Telegram-аккаунта. Система читает private incoming messages через Telethon, сохраняет историю, транскрибирует voice, генерирует черновики ответов через OpenAI, показывает их owner в отдельном Telegram bot-panel и отправляет сообщение клиенту только после ручного подтверждения.

## Архитектура MVP

- `FastAPI` — базовый API и utility endpoints
- `Telethon worker` — inbound private messages и outbound send от личного аккаунта
- `aiogram bot-panel` — owner-only управление drafts
- `OpenAI service layer` — speech-to-text и draft generation
- `PostgreSQL` — основное хранилище
- `Redis` — подготовлен под lock/queue сценарии, но текущий MVP в ряде flow работает синхронно и in-process

## Что поддерживается

- private chats only
- inbound text messages
- inbound voice messages
- voice transcription
- automatic draft generation
- owner-only bot-panel
- выбор одного из 3 AI variants
- manual text input
- просмотр истории диалога
- send выбранного/manual текста через Telethon
- duplicate inbound handling
- duplicate-send protection
- system events и audit logs

## Что не поддерживается

- groups и channels
- broadcasts / mass messaging
- auto-replies без подтверждения owner
- rewrite via OpenAI
- web UI / CRM
- фото, видео, документы, stickers, video notes
- distributed queue orchestration и advanced retries beyond current MVP

## Компоненты

### API

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Telethon worker

```bash
python -m app.telethon_client.app
```

### Bot worker

```bash
python -m app.bot.app
```

### Background worker stub

```bash
python -m app.workers.app
```

## Локальный запуск через Docker Compose

### 1. Подготовить `.env`

```bash
cp .env.example .env
```

`docker-compose.yml` содержит безопасные локальные defaults для `postgres` и `redis`, но для полноценного MVP понадобятся реальные Telegram/OpenAI credentials.

### 2. Поднять базовые сервисы

```bash
docker compose up --build
```

API будет доступен на [http://localhost:8000](http://localhost:8000).

Проверка:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

Ожидаемые ответы:

```json
{"status":"ok"}
```

```json
{"status":"ready"}
```

### 3. Запуск воркеров в контейнере

```bash
docker compose run --rm app python -m app.telethon_client.app
docker compose run --rm app python -m app.bot.app
docker compose run --rm app python -m app.workers.app
```

## Environment Variables

Поддерживаются следующие env:

- `APP_ENV`
- `APP_HOST`
- `APP_PORT`
- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `REDIS_HOST`
- `REDIS_PORT`
- `TELEGRAM_API_ID`
- `TELEGRAM_API_HASH`
- `TELETHON_SESSION_STRING`
- `BOT_TOKEN`
- `OWNER_TELEGRAM_ID`
- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `OPENAI_TRANSCRIPTION_MODEL`
- `MEDIA_TEMP_DIR`
- `LOG_LEVEL`

### Что обязательно для Telethon worker

- `TELEGRAM_API_ID`
- `TELEGRAM_API_HASH`
- `TELETHON_SESSION_STRING`
- PostgreSQL credentials

### Что обязательно для bot-panel

- `BOT_TOKEN`
- `OWNER_TELEGRAM_ID`

### Что обязательно для transcription

- `OPENAI_API_KEY`
- `OPENAI_TRANSCRIPTION_MODEL`

### Что обязательно для draft generation

- `OPENAI_API_KEY`
- `OPENAI_MODEL`

Если обязательных env для Telethon нет, worker завершится с понятной ошибкой. Если нет transcription env, voice message сохранится, но транскрибация завершится в `failed`. Если нет env для draft generation, входящее сообщение сохранится, а draft будет создан в `failed`.

## Типичный flow

1. Клиент пишет в private chat владельцу.
2. Telethon worker принимает событие и фильтрует только supported incoming private messages.
3. Система делает upsert `clients` и `dialogs`, затем сохраняет `messages`.
4. Для `voice` сообщение скачивается во временное хранилище и запускается транскрибация.
5. После valid text input или successful voice transcription запускается draft generation.
6. Создается новый `draft`, а старый active draft при необходимости переводится в `obsolete`.
7. Owner bot-panel получает карточку draft автоматически и может открыть active/recent drafts вручную.
8. Owner выбирает AI variant или вводит manual text.
9. Owner нажимает `Отправить клиенту`.
10. Telethon отправляет plain text от имени личного аккаунта.
11. Создается outgoing `messages` row, `draft` переходит в `sent`, пишутся `audit_logs` и `system_events`.

## Bot-Panel

Bot-panel доступен только `OWNER_TELEGRAM_ID`.

Поддерживаемые команды:

- `/start`
- `/active`
- `/drafts`
- `/clients`
- `/history`
- `/help`

Поддерживаемые действия на карточке:

- `Вариант 1`
- `Вариант 2`
- `Вариант 3`
- `Написать вручную`
- `История`
- `Обновить карточку`
- `Отмена`
- `Отправить клиенту`

На текущем MVP bot-panel не умеет rewrite via OpenAI и не имеет web UI.

## Draft Statuses

- `new` — draft создан, но еще не выбран
- `selected` — owner выбрал вариант или сохранил manual text
- `failed` — draft generation не удалась
- `obsolete` — у диалога появился более новый active draft
- `send_failed` — попытка отправки не удалась, допускается retry
- `sent` — сообщение успешно отправлено клиенту
- `cancelled` — draft отменен owner

### Важные state rules

- `obsolete`, `sent` и `cancelled` доступны только для чтения
- `failed` можно показать owner и использовать для manual text
- `send_failed` можно повторно отправить, если в draft есть валидный текст
- для одного `based_on_message_id` не должен появляться второй active draft

## Message / Transcription Statuses

- `content_type=text` — обычное текстовое сообщение
- `content_type=voice` — Telegram voice message
- `transcription_status=not_needed` — для text и outgoing messages
- `transcription_status=pending` — voice message сохранено и ждет speech-to-text
- `transcription_status=done` — транскрибация завершена
- `transcription_status=failed` — speech-to-text не удался

Повторная транскрибация сообщения со статусом `done` и заполненным `transcription_text` блокируется gracefully.

## Temp Media Policy

- voice-файлы сохраняются в `MEDIA_TEMP_DIR/voice/<client_id>/`
- файл не удаляется сразу после успешной транскрибации, чтобы не ломать retry и ручную диагностику
- для cleanup есть helper `app.media.cleanup_old_media(...)`
- helper удаляет только файлы старше заданного TTL и чистит пустые каталоги
- отдельный cron/daemon внутри MVP не поднимается; cleanup вызывается отдельно operationally

Это означает, что retry transcription зависит от существования `media_path` и физического файла на диске.

## Duplicate / Idempotency Notes

- duplicate inbound text/voice не создает второй `message`
- повторная транскрибация уже завершенного voice message блокируется
- повторная draft generation для того же `based_on_message_id` не создает второй active draft
- selection/manual save блокируются для `obsolete`, `sent` и `cancelled`
- send flow использует DB lock на draft и повторную state-check перед реальной отправкой
- draft со статусом `sent` не отправляется повторно
- `send_failed` draft может быть отправлен повторно после неудачной попытки

## API / Utility Endpoints

Базовые system endpoints:

- `GET /health`
- `GET /ready`

Utility endpoints для voice retry:

- `POST /messages/{id}/transcribe`
- `POST /messages/{id}/retry-transcription`

Типичные ответы:

- `transcription already completed`
- `media file missing for retry`
- `message is not a voice message`

## Operational Notes

- `TELETHON_SESSION_STRING` чувствителен и не должен попадать в логи, дампы и публичные артефакты.
- Доступ к bot-panel должен быть только у `OWNER_TELEGRAM_ID`.
- Retry voice transcription зависит от существования temp media file.
- Текущий MVP использует частично синхронную, in-process оркестрацию; это проще для MVP, но не заменяет полноценную queue-based production orchestration.
- Duplicate-send protection в MVP основана на DB lock и state guards, а не на отдельной distributed locking системе.
- Bot notification после успешной draft generation работает в режиме best-effort: failure не должен ломать основной flow.

## Alembic

Alembic подключен и содержит начальную миграцию схемы.

Полезные команды:

```bash
alembic history
alembic revision -m "init"
alembic upgrade head
```
