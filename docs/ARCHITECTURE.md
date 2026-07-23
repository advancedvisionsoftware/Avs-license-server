# AVS License Server — Documentation

## Architecture

```
┌──────────┐     ┌──────────────┐     ┌────────────┐
│  Client   │────▶│  FastAPI App  │────▶│ PostgreSQL │
└──────────┘     └──────────────┘     └────────────┘
                        │
                ┌───────┴───────┐
                │  SQLAlchemy   │
                │  + Alembic    │
                └───────────────┘
```

## Configuration

All configuration is driven by environment variables (see `.env.example`).
Settings are loaded via `pydantic-settings` in `app/config/settings.py`.

## API Reference

Interactive docs are available at `/docs` (Swagger) and `/redoc` (ReDoc)
when the server is running.

## Development Phases

| Phase | Scope                                      | Status       |
|-------|--------------------------------------------|--------------|
| 1     | Project foundation, config, health, Docker | ✅ Complete  |
| 2     | License models & migrations                | Planned      |
| 3     | License API endpoints                      | Planned      |
| 4     | Desktop app integration                    | Planned      |
