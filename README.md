# Credora automated CPV platform

The approved plan is in [docs/PLAN.md](docs/PLAN.md). The design it follows is in `design/`.

**Progress:** step 4 of 16 (skeleton, sidebar, audit log, masking, encryption, sign-in, users, processes, Email CPV API setup, CPV Masters). Not ready to put online yet.

## Start it

Needs Docker Desktop and Python.

1. First time, and after every update: `python scripts/create_env.py` creates `.env`, or adds settings that are missing. It never changes existing values.
2. `docker compose up -d --build --wait`
3. First time only: `docker compose exec api python -m app.manage create-admin` creates the first Admin and shows a temporary password.
4. Open http://localhost:8090 and sign in. Create a second Admin on the Users screen, because nobody can reset their own MFA.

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

## Set up an Email CPV API

1. In `.env`, approve the vendor's server and store its key:
   - `EMAIL_API_HOSTS=api.vendor.com` (several: separate with commas)
   - `EMAIL_API_SECRETS='EIB_EMAIL_KEY=the-key'` (several: separate with `;`)
2. Run `docker compose up -d` to load the change.
3. On the Process screen, paste the request and write `{{secret:EIB_EMAIL_KEY}}` where the key belongs. Keys are never shown on screen.
4. Save the process, then click **Test**. This really sends the request, with sample values and your own email address.

## Good to know

- **Locked-out Admin:** `docker compose exec api python -m app.manage recover-admin` gives a new temporary password and resets MFA. It is written to the audit log.
- **Keep a safe copy of `ENCRYPTION_KEYS` and `FINGERPRINT_KEY`, apart from the database backups.** Without the first, encrypted customer data is lost for good.
- `audit_log` can only be added to. The application has no permission to change it, and a trigger also refuses the database owner. Someone with full server access could still remove that trigger, so limit who has it.
- `DB_OWNER_PASSWORD` is set when the database is first created. Changing it in `.env` later does not change it in the database. `DB_APP_PASSWORD` can be changed: edit `.env` and start again.
- Colours and sizes come from `design/ds/credora/tokens.json`. After changing that file, run `npm run tokens` in `frontend/`.
