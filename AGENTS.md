# AGENTS.md

## Project overview
This project is an AI assistant for a personal Telegram account.

The assistant reads incoming private messages from clients in Telegram, drafts reply options in the owner’s style, and sends messages to clients only after manual approval by the owner.

This is a private-message assistant, not a broadcast tool and not an autonomous auto-replier.

## Product goals
The MVP should:
- read private incoming Telegram messages
- support both text messages and voice messages
- transcribe voice messages into text
- generate 3 reply options using OpenAI
- show reply options in a separate Telegram bot control panel
- allow the owner to choose, rewrite, or manually edit a reply
- send the approved message through the owner’s personal Telegram account via Telethon
- store clients, history, drafts, settings, templates, and logs

## MVP scope
### In scope
- private Telegram chats only
- text incoming messages
- voice incoming messages with transcription
- client history storage
- AI-generated reply drafts
- Telegram bot control panel for the owner
- manual approval before sending
- rewrite modes for replies
- audit logs and system logs
- retry flows for failed transcription / failed sending

### Out of scope
- groups
- channels
- mass messaging
- broadcasts
- automatic replies without approval
- image understanding
- video processing
- sticker handling
- photo analysis
- team multi-user access
- full web CRM
- advanced sales analytics

## Core architecture
The system should consist of the following modules:

1. **FastAPI backend / orchestrator**
   - central business logic
   - coordinates events, storage, AI calls, and send flow

2. **Telethon worker**
   - connects to the personal Telegram account
   - listens to private incoming messages
   - sends approved replies from the personal account

3. **Telegram bot panel**
   - owner-only control panel
   - shows client cards, reply variants, history, and controls

4. **AI service layer**
   - builds context
   - classifies intent
   - generates 3 reply variants
   - rewrites selected reply in requested tone
   - transcribes voice messages

5. **Media processing layer**
   - handles voice downloads
   - stores temporary media
   - converts audio if needed
   - runs transcription

6. **Data layer**
   - PostgreSQL for persistent data
   - Redis for locks, queue support, anti-duplicate protection, and caching

## Supported message types
### Supported
- text
- voice

### Not yet supported
- video notes
- media albums
- photos with captions
- documents
- video files
- stickers
- calls

## High-level user flow
1. Client sends a private message to the owner in Telegram.
2. Telethon worker receives the event.
3. Backend validates the event and saves message/client data.
4. If the message is voice:
   - download the file
   - transcribe it
   - save transcription
5. Backend builds context from message history, style profile, and templates.
6. OpenAI generates:
   - summary
   - intent
   - emotion
   - 3 reply variants
7. Draft is saved.
8. Bot panel sends a client card to the owner.
9. Owner selects a reply or rewrites it.
10. Owner manually confirms sending.
11. Telethon sends the message from the personal account.
12. Outgoing message and audit event are saved.

## Permanent product rules
- process **only private chats**
- never send a message to a client without **manual owner approval**
- never implement mass messaging or broadcast logic
- do not process groups or channels in MVP
- one incoming message should create or update one active draft
- protect against duplicate processing of the same incoming message
- protect against duplicate sending of the same draft
- only the owner can access the bot panel
- voice messages must be transcribed before AI reply generation when possible
- if transcription fails, the message must still be stored and exposed to the owner with retry/manual reply options

## Safety and security rules
- bot panel access must be restricted to `OWNER_TELEGRAM_ID`
- Telethon session must be stored securely
- secrets must come from environment variables
- temporary media files must be stored safely and cleaned up when appropriate
- every send action must be written to audit logs
- every critical failure must be logged
- do not expose raw secrets in logs
- do not auto-send anything by default

## Required stack
- Python 3.11+
- FastAPI
- Telethon
- aiogram
- PostgreSQL
- Redis
- SQLAlchemy
- Alembic
- Pydantic
- Docker Compose
- background worker library such as Celery, RQ, or Dramatiq
- FFmpeg if audio conversion is needed
- OpenAI API for generation and transcription

## Project structure expectations
Use a modular structure similar to:

```text
app/
  main.py
  config.py
  db/
  models/
  schemas/
  repositories/
  services/
  api/
  workers/
  telethon_client/
  bot/
  ai/
  media/
  utils/
alembic/
tests/
docker-compose.yml
Dockerfile
.env.example
README.md
```

## Architecture rules
- keep code modular and production-minded
- separate repositories, services, workers, and API handlers
- do not place business logic directly inside Telegram handlers or FastAPI routes
- all external integrations must have service abstractions
- keep data models explicit and typed
- use migrations for all schema changes
- add retry/error handling around external integrations
- use JSON-friendly structured logging
- make every task incremental and easy to review
- optimize for readability and maintainability, not cleverness

## Database entities expected
The project should include at least these entities:
- clients
- dialogs
- messages
- drafts
- style_profiles
- templates
- audit_logs
- system_events

### Messages table requirements
Fields should support:
- id
- client_id
- dialog_id
- telegram_message_id
- direction
- sender_type
- content_type (`text`, `voice`)
- source
- text
- raw_payload
- transcription_status (`not_needed`, `pending`, `done`, `failed`)
- transcription_text
- media_path
- media_duration_seconds
- sent_at
- received_at
- created_at

### Drafts table requirements
Fields should support:
- summary
- intent
- emotion
- variant_1
- variant_2
- variant_3
- selected_variant_number
- selected_variant_text
- last_rewrite_mode
- manual_override_text
- status (`new`, `selected`, `rewritten`, `sent`, `cancelled`, `failed`, `obsolete`, `send_failed`)

## AI behavior requirements
### Input context should include
- latest incoming message
- message type
- transcription text if the message is voice
- recent message history
- client card/context
- active style profile
- relevant templates

### Output should include
- summary
- intent
- emotion
- 3 meaningfully different reply variants

### Rewrite modes
- warmer
- shorter
- stronger
- softer
- sales
- neutral

### Intent categories
- price_request
- availability_request
- booking_request
- follow_up
- objection
- general_question
- unclear
- other

## Telegram bot panel requirements
### Commands
- `/start`
- `/clients`
- `/active`
- `/drafts`
- `/history`
- `/settings`
- `/help`

### Inline buttons
- `Вариант 1`
- `Вариант 2`
- `Вариант 3`
- `Сделать теплее`
- `Сделать короче`
- `Сделать увереннее`
- `Сделать мягче`
- `Сделать продающим`
- `Написать вручную`
- `История`
- `Отправить клиенту`
- `Отмена`
- `Повторить транскрибацию`

## Required API surface
### System
- `GET /health`
- `GET /ready`

### Clients
- `GET /clients`
- `GET /clients/{id}`
- `PATCH /clients/{id}`
- `GET /clients/{id}/messages`

### Drafts
- `GET /drafts`
- `GET /drafts/{id}`
- `POST /drafts/{id}/select-variant`
- `POST /drafts/{id}/rewrite`
- `POST /drafts/{id}/manual-text`
- `POST /drafts/{id}/send`
- `POST /drafts/{id}/cancel`

### Voice / transcription
- `POST /messages/{id}/transcribe`
- `POST /messages/{id}/retry-transcription`

### Settings
- `GET /settings/style`
- `PUT /settings/style`
- `GET /templates`
- `POST /templates`
- `PATCH /templates/{id}`
- `DELETE /templates/{id}`

### Logs
- `GET /audit-logs`
- `GET /system-logs`

## Environment variables expected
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

## Implementation sequencing rules
When working on this project, do **not** try to build everything at once.
Always work in small, isolated stages.

Recommended implementation order:
1. project skeleton
2. config / env / Docker Compose
3. database models and migrations
4. repository layer
5. Telethon worker for text messages
6. voice handling and transcription
7. AI generation service
8. bot panel
9. send flow via Telethon
10. retries / failure states / locks
11. tests
12. README polish

## Task execution rules for the coding agent
For every task:
1. first explain the plan briefly
2. implement only the requested stage
3. do not expand scope unless required for the stage to work
4. list files changed
5. mention risks or follow-up work

## Definition of done
A task is done only if:
- code is structured and readable
- new schema changes have migrations
- relevant tests are added or updated
- no forbidden MVP scope was introduced
- logs/error handling are present where appropriate
- the change is incremental and reviewable

## Things to avoid
- giant monolithic files
- hidden business logic inside handlers
- auto-sending messages without approval
- premature support for groups/channels
- unnecessary abstractions with no use
- adding frontend/web CRM before backend flows are stable
- changing unrelated files during a focused task
