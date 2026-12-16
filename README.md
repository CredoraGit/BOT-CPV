# Credora automated CPV platform

The approved plan is in [docs/PLAN.md](docs/PLAN.md). The design it follows is in `design/`.

**Progress:** step 2 of 16 (skeleton, sidebar, audit log, masking, encryption). There is no sign-in yet, so do not put this online.

## Start it

Needs Docker Desktop and Python.

1. First time, and after every update: `python scripts/create_env.py` creates `.env`, or adds settings that are missing. It never changes existing values.
2. `docker compose up -d --build --wait`
3. Open http://localhost:8090. Add `?view=user` to see a normal user's menu.

Stop it with `docker compose stop`. Your data is kept.

## Test it

- Backend: `docker compose -f docker-compose.test.yml up --build --exit-code-from tests`
- Frontend: `npm test` inside `frontend/` (also runs when the web image is built)

## Containers

| Name | Purpose |
|---|---|
| `web` | Screens; forwards `/api` and `/health` to the API. The only one reachable from outside Docker |
| `api` | FastAPI |
| `worker` | Background jobs |
| `postgres` | Database |
| `migrate` | Updates the database structure at start, then exits. "Exited (0)" is normal |

`/health` returns `ok`, `degraded` (worker stopped) or `down` with status 503 (database unreachable).

## Good to know

- **Keep a safe copy of `ENCRYPTION_KEYS` and `FINGERPRINT_KEY`, apart from the database backups.** Without the first, encrypted customer data is lost for good.
- `audit_log` can only be added to. The application has no permission to change it, and a trigger also refuses the database owner. Someone with full server access could still remove that trigger, so limit who has it.
- `DB_OWNER_PASSWORD` is set when the database is first created. Changing it in `.env` later does not change it in the database. `DB_APP_PASSWORD` can be changed: edit `.env` and start again.
- Colours and sizes come from `design/ds/credora/tokens.json`. After changing that file, run `npm run tokens` in `frontend/`.
