# Database migrations

Alembic migrations are stored in `versions/`. The initial revision creates the
current schema from all registered SQLModel tables. New model changes should be
reviewed and committed as new migrations; do not edit an applied revision.

Generate a migration from the backend directory:

```powershell
alembic revision --autogenerate -m "describe schema change"
```

Apply migrations with:

```powershell
alembic upgrade head
```

Docker Compose applies migrations before starting the backend.
The application does not create database tables at runtime; apply migrations
before starting the backend outside Docker as well.
