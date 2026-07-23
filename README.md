# AVS License Server

A FastAPI-based backend service for issuing and validating AVS licenses.

## Tech Stack

| Component       | Choice              |
|-----------------|---------------------|
| Language        | Python 3.12+        |
| Web framework   | FastAPI             |
| ORM             | SQLAlchemy 2.0      |
| Migrations      | Alembic             |
| Validation      | Pydantic v2         |
| Database        | PostgreSQL          |
| Server          | Uvicorn             |
| Container       | Docker              |

## Project Structure

```
app/
    api/          # Route definitions
    config/       # Settings & logging
    models/       # SQLAlchemy ORM models
    schemas/      # Pydantic request/response schemas
    services/     # Business logic
    database/     # Engine, session, Base
    utils/        # Shared utilities
tests/            # pytest test suite
docs/             # Project documentation
alembic/          # Migration scripts
```

## Quick Start (Local)

### Prerequisites

- Python 3.12+
- PostgreSQL 14+ (or use Docker Compose — see below)

### Steps

1. **Clone the repository**

   ```bash
   git clone https://github.com/vijay0262-alt/Avs-license-server.git
   cd Avs-license-server
   ```

2. **Create a virtual environment**

   ```bash
   python -m venv .venv
   # Windows
   .venv\Scripts\activate
   # Linux / macOS
   source .venv/bin/activate
   ```

3. **Install dependencies**

   ```bash
   pip install -e ".[dev]"
   ```

4. **Configure environment**

   ```bash
   cp .env.example .env
   # Edit .env with your PostgreSQL credentials
   ```

5. **Run the server**

   ```bash
   uvicorn app.main:app --reload
   ```

6. **Verify**

   - Root: <http://localhost:8000/>
   - Health: <http://localhost:8000/health>
   - Swagger UI: <http://localhost:8000/docs>
   - ReDoc: <http://localhost:8000/redoc>
   - OpenAPI JSON: <http://localhost:8000/openapi.json>

## Quick Start (Docker Compose)

```bash
docker compose up --build
```

This starts both PostgreSQL and the API server. The app is available at
<http://localhost:8000>.

## Running Tests

```bash
pytest
```

## Database Migrations

Alembic is configured and ready. To create the first migration once models
are added:

```bash
alembic revision --autogenerate -m "initial"
alembic upgrade head
```

## Endpoints

| Method | Path      | Description                     |
|--------|----------|---------------------------------|
| GET    | `/`      | Service name, version, status   |
| GET    | `/health`| Liveness probe                  |
| GET    | `/docs`  | Swagger UI                      |
| GET    | `/redoc` | ReDoc documentation             |

## License

Proprietary — © AVS. All rights reserved.
