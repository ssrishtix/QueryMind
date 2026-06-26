# QueryMind API

AI Business Intelligence platform backend — connect PostgreSQL or MySQL databases, store encrypted credentials, and introspect schemas.

## Stack

- Python 3.11+
- FastAPI
- SQLAlchemy (SQLite app database)
- psycopg2-binary / mysql-connector-python (direct query execution)
- cryptography (Fernet encryption)

## Setup

1. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment**

   ```bash
   cp .env.example .env
   ```

   Generate a Fernet key and set it in `.env`:

   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

3. **Run the server**

   ```bash
   uvicorn main:app --reload
   ```

4. **Health check**

   ```bash
   curl http://localhost:8000/health
   ```

   API docs: http://localhost:8000/docs

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check |
| POST | `/api/v1/connect` | Connect and save a database |
| POST | `/api/v1/connections/{tenant_id}/test` | Test a saved connection |

## Project Structure

```
querymind/
├── main.py              # FastAPI entry point
├── core/                # Config, DB, encryption, exceptions
├── connectors/          # PostgreSQL & MySQL connectors
├── models/              # SQLAlchemy ORM models
├── schemas/             # Pydantic request/response schemas
├── api/routes/          # API route handlers
└── agent/               # LLM agent (Day 3)
```

## Connect a Database

```bash
curl -X POST http://localhost:8000/api/v1/connect \
  -H "Content-Type: application/json" \
  -d '{
    "name": "My Test DB",
    "db_type": "postgresql",
    "host": "localhost",
    "port": 5432,
    "database": "your_db_name",
    "username": "your_username",
    "password": "your_password"
  }'
```
