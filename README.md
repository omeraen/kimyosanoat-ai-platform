# Kimyosanoat AI

`Kimyosanoat AI` - это backend-сервис на `FastAPI`, который объединяет несколько AI-сценариев в одном API:

- ответы на вопросы по данным из PostgreSQL через генерацию SQL
- обычный диалоговый режим с учетом истории переписки
- проксирование speech-to-text во внешний STT-сервис
- генерация финансовых сценариев для организаций
- анализ договоров и связанных документов в `PDF` и `DOCX`

Проект ориентирован на внутреннее использование как AI-помощник для аналитики, финансовых расчетов, работы с договорами и ответов на вопросы по данным организаций.

## Возможности

### AI-вопросы к базе данных

Эндпоинт: `POST /ask`

Сервис принимает вопрос на естественном языке, определяет, относится ли он к данным в базе, и дальше запускает пайплайн на базе `LangGraph`.

Основной сценарий:

- `is_db_question`
- `generate_sql`
- `execute_sql`
- `format_table_raw`
- `ai_table_meta`
- `generate_answer`

Если вопрос не связан с базой данных, используется узел `chit_chat_answer`.

Для пользователей с ролью `ROLE_FARMER` запрос может быть направлен в `farmer_suggestion`.

### Память диалога

История сообщений сохраняется в PostgreSQL в таблицу `chat_history1`. При новом запросе сервис поднимает последние сообщения по `session_id` и `organization_id`, чтобы сохранять контекст разговора между запросами.

### Speech-to-text proxy

Эндпоинт: `POST /stt`

API принимает аудиофайл и пересылает его во внешний STT-сервис через `multipart/form-data`. За счет этого фронтенду не нужно отдельно интегрироваться со сторонним STT API.

### Генерация финансовых сценариев

Эндпоинт: `POST /generate-scenario`

Модуль формирует структурированный финансовый сценарий на основе описания и `organizationId`. Для генерации используются Gemini и web search tool, а итоговый ответ проходит валидацию через `Pydantic`.

В результате возвращаются:

- метаданные сценария
- параметры для инвестиций и долговой нагрузки
- список assumptions с обоснованием и источниками
- список примененных ограничений

### Анализ договоров

Эндпоинт: `POST /analyze-contract`

Сервис умеет анализировать загруженные договоры и связанные документы в форматах `PDF` и `DOCX`. Из документа извлекаются:

- карточка договора
- краткое и развернутое резюме
- риски
- ценовые аномалии и price intelligence
- оценка условий поставки и оплаты
- общий уровень риска

## Технологии

- `Python`
- `FastAPI`
- `LangGraph`
- `LangChain`
- `Google Gemini`
- `PostgreSQL`
- `psycopg2`
- `httpx`
- `pydantic`
- `pypdf`
- `python-docx`

## Структура проекта

```text
.
├── main.py                      # Основное FastAPI-приложение
├── embedding.py                 # Поиск релевантных DDL/table schema через embeddings
├── requirements.txt             # Python-зависимости
├── Dockerfile                   # Сборка контейнера
├── ddl_embeddings.pkl           # Кэш эмбеддингов по DDL
├── db/
│   ├── connect_db_for_server.py # Подключение к БД для API и chat memory
│   ├── connect_db_for_local.py  # Локальные хелперы для БД
│   ├── ddl.sql                  # SQL-схема / DDL
│   └── metadata_schema.py
├── core/
│   ├── graph.py                 # LangGraph workflow
│   ├── state.py                 # Общее состояние графа
│   ├── extract_sql.py           # Извлечение SQL из ответа модели
│   ├── chat_memory.py           # Сохранение и чтение истории диалога
│   └── gemini_client.py         # Клиент Gemini
├── nodes/
│   ├── is_db_question.py
│   ├── generate_sql.py
│   ├── execute_sql.py
│   ├── generate_answer.py
│   ├── chit_chat_answer.py
│   └── farmer_suggestion.py
├── finmodel/
│   ├── finmodel.py              # Pydantic-схемы и системный prompt для сценариев
│   ├── finmodel_db.py           # SSH tunnel и доступ к БД для finmodel
│   └── finmodel_url_sanitize.py # Очистка и проверка source URL
└── bank_analysis/
    └── main.py                  # Анализ договоров
```

## Как работает сервис

### Поток обработки вопроса

1. Клиент отправляет запрос на `POST /ask`.
2. Сервис проверяет Basic Auth.
3. Валидируются входные данные и роль пользователя.
4. Из БД поднимается история предыдущих сообщений.
5. `LangGraph` решает, к какому типу относится вопрос:
   - вопрос к БД
   - обычный чат
   - farmer-related запрос
6. Если вопрос связан с БД:
   - подбирается релевантный schema context
   - генерируется SQL
   - SQL выполняется в PostgreSQL
   - формируется человекочитаемый ответ
7. Ответ сохраняется в историю диалога и возвращается клиенту.

### Работа с DDL и embeddings

Файл `embedding.py`:

- разбирает `CREATE TABLE` блоки из DDL
- строит embeddings по таблицам
- сохраняет кэш в `ddl_embeddings.pkl`
- возвращает top-k наиболее релевантных SQL-схем под конкретный вопрос

Это нужно, чтобы SQL-генерация использовала только близкий по смыслу кусок схемы, а не всю структуру базы целиком.

## Аутентификация

Основные API-эндпоинты защищены через HTTP Basic Auth.

Используются переменные окружения:

- `BASIC_AUTH_USERNAME`
- `BASIC_AUTH_PASSWORD`

Если они не заданы, приложение использует значения по умолчанию из кода. Для production-среды это нужно обязательно переопределять через env variables или secrets manager.

## API

### `POST /ask`

Основной эндпоинт для AI-ассистента.

Пример тела запроса:

```json
{
  "session_id": "session-123",
  "question": "Какая выручка у организации за последний месяц?",
  "usercreds": {
    "role": "ROLE_ORGANIZATION",
    "organization_id": 12,
    "inn": "123456789",
    "name": "Kimyo Invest"
  }
}
```

Поддерживаемые роли:

- `ROLE_USER`
- `ROLE_ORGANIZATION`
- `ROLE_FARMER`

Пример ответа:

```json
{
  "query": "SELECT ...",
  "answer": "Выручка за последний месяц составила ...",
  "organization": "Kimyo Invest",
  "query_result": [],
  "table": {},
  "time": 2.41
}
```

### `POST /stt`

Принимает аудиофайл и отправляет его во внешний STT-сервис.

Формат запроса:

- `multipart/form-data`
- поле файла: `file`

Пример ответа:

```json
{
  "transkript": "Assalomu alaykum ...",
  "time": 4.8
}
```

### `POST /generate-scenario`

Генерирует финансовый сценарий для организации.

Пример тела запроса:

```json
{
  "organizationId": 12,
  "description": "Нужен консервативный производственный и валютный сценарий на 2026 год"
}
```

Ответ:

- соответствует Pydantic-модели `ScenarioOutput`
- содержит assumptions, meta, toggles и constraints

### `POST /analyze-contract`

Анализирует договор или связанный документ.

Формат запроса:

- `multipart/form-data`
- `org_name`: название организации
- `org_inn`: ИНН организации
- `file`: загружаемый файл
- `output_lang`: опционально, по умолчанию `uz`

В ответе возвращаются:

- `doc_type`
- `contract_card`
- `summary`
- `risks`
- `price_intelligence`
- `delivery_rating`
- `overall_risk`

## Установка и запуск

### 1. Клонирование репозитория

```bash
git clone <your-repo-url>
cd kimyosanoat-ai
```

### 2. Создание виртуального окружения

```bash
python -m venv .venv
source .venv/bin/activate
```

Для Windows:

```bash
.venv\Scripts\activate
```

### 3. Установка зависимостей

```bash
pip install -r requirements.txt
```

Примечание: `requirements.txt` выглядит как файл в UTF-16 или другой нестандартной кодировке. Если `pip install -r requirements.txt` отработает с ошибкой, файл стоит пересохранить в UTF-8.

### 4. Настройка переменных окружения

Минимально рекомендуемый набор:

```bash
export GEMINI_API_KEY="your_gemini_api_key"
export BASIC_AUTH_USERNAME="ai-admin"
export BASIC_AUTH_PASSWORD="strong-password"
```

Важно:

- URL STT-сервиса сейчас захардкожен в `main.py`
- часть параметров подключения к БД сейчас определена прямо в исходниках
- для production лучше вынести все секреты и адреса в переменные окружения

### 5. Запуск приложения

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

После запуска:

- API: `http://localhost:8000`
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

## Docker

В проекте есть `Dockerfile`. Базовый сценарий запуска:

```bash
docker build -t kimyosanoat-ai .
docker run -p 8000:8000 --env GEMINI_API_KEY=your_key kimyosanoat-ai
```

Если используются:

- PostgreSQL
- внешний STT-сервис
- SSH tunnel для `finmodel`

то контейнеру нужно обеспечить сетевой доступ ко всем этим сервисам.

## Работа с базой данных

Проект использует PostgreSQL в нескольких местах:

- для бизнес-данных, по которым строятся SQL-ответы
- для хранения истории чатов
- для дополнительных сценариев в `finmodel`

Что важно учесть перед запуском:

- БД должна быть доступна по сети
- нужные таблицы и схемы должны существовать заранее
- таблица `chat_history1` должна быть создана
- если используется `finmodel`, должны быть доступны SSH-ключ и tunnel-доступ

Связанные файлы:

- `core/chat_memory.py`
- `db/connect_db_for_server.py`
- `finmodel/finmodel_db.py`

## Полезные команды

Локальный запуск API:

```bash
uvicorn main:app --reload
```

Если менялась SQL-схема и нужно обновить embeddings:

1. удалить `ddl_embeddings.pkl`
2. заново инициировать построение embeddings через код проекта

## Примеры cURL-запросов

### Вопрос ассистенту

```bash
curl -X POST "http://localhost:8000/ask" \
  -u ai-admin:strong-password \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "session-123",
    "question": "Покажи отчет по задолженности организации",
    "usercreds": {
      "role": "ROLE_ORGANIZATION",
      "organization_id": 12,
      "inn": "123456789",
      "name": "Kimyo Invest"
    }
  }'
```

### Отправка аудио в STT

```bash
curl -X POST "http://localhost:8000/stt" \
  -u ai-admin:strong-password \
  -F "file=@sample.wav"
```

### Генерация финансового сценария

```bash
curl -X POST "http://localhost:8000/generate-scenario" \
  -u ai-admin:strong-password \
  -H "Content-Type: application/json" \
  -d '{
    "organizationId": 12,
    "description": "Сгенерируй базовый сценарий на 2026 год"
  }'
```

### Анализ договора

```bash
curl -X POST "http://localhost:8000/analyze-contract" \
  -u ai-admin:strong-password \
  -F "org_name=Kimyo Invest" \
  -F "org_inn=123456789" \
  -F "output_lang=uz" \
  -F "file=@contract.pdf"
```

## Ограничения и замечания

- Часть секретов и инфраструктурных параметров сейчас захардкожена в коде.
- `requirements.txt` может потребовать пересохранения в UTF-8.
- Работа `STT` зависит от внешнего сервиса и его доступности.
- Качество сценариев `generate-scenario` зависит от ответа Gemini и найденных web-источников.
- Инициализация анализа договоров может завершиться ошибкой, если не хватает внешних зависимостей или конфигурации.

## Что стоит улучшить дальше

- вынести все секреты, пароли, URL и DB-host в env variables
- добавить `.env.example`
- покрыть API и graph-ноды тестами
- добавить health-check эндпоинты
- заменить `print` на нормальный structured logging
- описать схему БД и обязательные таблицы отдельно

## Лицензия

Если проект будет использоваться вне внутренней команды, здесь стоит явно указать лицензию.
