# Putting the platform on the server with Coolify

Coolify builds and runs the platform from the GitHub repository `CredoraGit/BOT-CPV`. Nothing is built on your own computer for this.

There are two sites, each a separate resource in Coolify with its own database, secrets and web address:

| Site | Compose file | Calls and emails |
|---|---|---|
| **Test site** (step 15) | `docker-compose.test-site.yml` | Practice services only. Nobody is ever called or emailed |
| Real platform (step 16) | `docker-compose.yml` | Real DNC, bot and email vendors |

The test site's practice addresses and keys are written into its compose file, so it cannot reach a real vendor, even by mistake. It also accepts only made-up numbers from `0500000000` to `0500099999`.

Set up the test site first. The real platform follows in step 16, the same way.

## 1. Before you start

- Coolify's GitHub App is installed on `CredoraGit` with access to `BOT-CPV`.
- A web address for the test site, e.g. `cpv-test.example.com`, routed through your Cloudflare Tunnel to Coolify, the same way as your other Coolify sites.
- **The server can only be reached through the tunnel.** Ports 80 and 443 must be closed to the internet in the server's firewall. The platform takes the visitor's address from Cloudflare's `CF-Connecting-IP` header; if the server could be reached directly, anybody could fake that header.
- In Cloudflare, nothing may challenge or block requests to `/api/v1/` (Bot Fight Mode, "I'm under attack", a WAF challenge). Power Automate cannot solve a challenge, so its cases would not arrive.

## 2. Create the resource

1. **Projects** → your project → **+ New** → **Resource** → **Private Repository (with GitHub App)**.
2. Repository `BOT-CPV`, branch `main`.
3. **Build Pack:** Docker Compose. **Base Directory:** `/`. **Docker Compose Location:** `/docker-compose.test-site.yml`.
4. Leave **Connect to Predefined Network** off. With it on, the test site and the real platform could reach each other's parts.
5. Turn off **Auto Deploy**, so an update starts only when you click **Deploy**. A deploy restarts the platform, and you choose when.

## 3. Settings (Environment Variables)

On your computer, in `C:\Projects\cpv-platform`, run:

```
python scripts/create_env.py --print
```

It shows five new random values and changes nothing. Copy them into Coolify's **Environment Variables**:

| Name | Value |
|---|---|
| `DB_OWNER_PASSWORD` | from the command |
| `DB_APP_PASSWORD` | from the command |
| `ENCRYPTION_KEYS` | from the command |
| `FINGERPRINT_KEY` | from the command |
| `BACKUP_PASSPHRASE` | from the command |
| `CLIENT_IP_HEADER` | `CF-Connecting-IP` |

**Save these five values in your password manager now.** Without `ENCRYPTION_KEYS` and `BACKUP_PASSPHRASE`, the data and the backups cannot be read. Each site needs its own values; never reuse the test site's for the real platform.

Optional, for alert emails to IT: `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `ALERT_RECIPIENTS`. Without them, alerts are only shown on the dashboard.

Leave every other setting out. The defaults are right.

## 4. Web address

Under **Access → Add Domain** (or **Domains**): service `web`, port `8080`, and the test address, e.g. `cpv-test.example.com`. The port tells Coolify's proxy which port of the container to use; visitors never see it.

**Protocol `http`** when the Cloudflare Tunnel goes to Coolify's proxy on `http://localhost:80`. Cloudflare gives visitors https. With `https` here, Coolify would try to get its own certificate, which cannot work behind a tunnel.

In the tunnel's published application: the same hostname, **Service URL** `http://localhost:80`, path empty, and the HTTP settings left at their defaults. The original host name must reach Coolify, so do not set an HTTP Host Header.

Give no address to any other service. Only `web` may be reachable.

## 5. Deploy

Click **Deploy**. The first build takes about 5 to 10 minutes. Afterwards:

- `postgres`, `api`, `worker`, `backup`, `web` and `mocks` are running.
- `migrate` has stopped with exit code 0. It only updates the database structure at each start. If Coolify shows the site as "degraded" because of it, that is the reason.
- `https://<test address>/health` shows `{"status":"ok","database":"ok","worker":"ok"}`.

The commands below run in Coolify's **Terminal** tab, in the container that is named.

## 6. First time only

Do these in this order. **The key in step 2 must be in place before any case is sent.** Otherwise the practice calls never get their results, and after 10 open calls nothing else is called for an hour.

1. Container `api`: `python -m app.manage create-admin` gives the first Admin and a temporary password. Sign in at the test address, set a password and the authenticator. Create a second Admin on the Users screen.
2. Container `api`: `python -m app.manage create-api-key`, name `Practice bot`, choose **2** (sending call results), processes and IP addresses empty. In **Environment Variables**, fill in `MOCK_BOT_RESULT_KEY` with this key (Coolify may already list it, empty), then click **Redeploy**. Wait until the redeploy has finished.

   Check it in container `mocks`:
   ```
   python -c "import os,httpx; r=httpx.post('http://api:8000/api/v1/callbacks/bot', json={}, headers={'X-API-Key': os.environ['BOT_RESULT_KEY']}); print(r.status_code, r.text[:120])"
   ```
   **422** "Missing or not valid: …" means the key is accepted (the empty test result changes nothing). **401** means the key is missing or wrong: copy it again, without spaces or quotes, and redeploy.

   Calls placed before this works never get a result. Without a result a call counts as not answered: it is repeated, and then Email CPV is sent. After 30 in a row the next cases become tech errors, and an Admin restarts them on the Tech errors page.
3. Container `api`: `python -m app.manage create-api-key`, name `Power Automate test`, choose **1** (sending cases). Keep this key for the flow, in section 7, and never paste it into a chat or email. A key that was shown somewhere: create a new one, then `disable-api-key` for the old one.
4. On the screens, as on your own computer:
   - **Process**: calling days and hours, and any number as **Bot process ID**.
   - **Email CPV API** of the process: paste the practice request below.
   - **CPV Master**: the fields of the form, and any numbers and file name under Bot call.

```
POST http://mocks:8000/powerautomate/workflows/test/triggers/manual/paths/invoke?api-version=1&sig={{secret:MOCK_FLOW_SIG}}
Content-Type: application/json
x-api-key: {{secret:MOCK_FLOW_KEY}}

{
  "customerEmail": "{{Customer Email}}",
  "customerName": "{{Customer Name}}"
}
```

The names in `{{ }}` must be the names of your CPV Master's fields.

## 7. Connect Power Automate

Make a copy of the Microsoft Forms flow for the test, so real forms never go to the test site.

1. Trigger: **When a new response is submitted** (Microsoft Forms), then **Get response details**.
2. Add an **HTTP** action. It needs a Premium licence.
   - Method `POST`
   - URI `https://<test address>/api/v1/cases`
   - Headers: `Content-Type` = `application/json`, and `X-API-Key` = the key from section 6, step 3
   - Body: copy the JSON from the CPV Master screen and put the form answers in place of each `…`. Use the response's **Response Id** for `submission_id`.
3. In the HTTP action's **Settings**, turn on **Secure Inputs**, so the key is not shown in the run history.

Fill in the form with a made-up mobile number. The last two digits choose what happens:

| Mobile | Result on the test site |
|---|---|
| `0500000010` | Not on DNC, called, verified |
| `0500000011` | Called, verification failed: manual review |
| `0500000012` | Call Not Success: called again after the retry gap, then Email CPV |
| `0500000015` | No result arrives: after 15 minutes shown as Call Not Success, called again after the retry gap, then Email CPV |
| `0500000023` | Customer asks for a callback in 5 minutes: called again then, verified |
| `0500000025` | Customer asks for a callback at 20:00: called at 20:00, outside calling hours, verified |
| `0500000001` | On DNC: no call, Email CPV sent |
| `0500000002` | Operator has no DNC data: called, verified |
| `12345` | Not a mobile: manual review |

All endings are listed in `backend/mocks/README.md`. Use email addresses ending in `@example.com`.

Within about a minute the case is on the case list with its result, and the HTTP action's answer is `201`. The other answers are explained in the README, under "Connect Power Automate".

## Updating

1. New code is pushed to `main` on GitHub.
2. In Coolify, click **Deploy**. The database structure is updated by itself.

A deploy restarts the platform for a minute or two. A call result that arrives in that minute is lost unless the vendor sends it again. That call then counts as not answered, so a customer who already spoke to the bot can be called again. Deploy outside calling hours.

## Backups on the server

The backups are in the folder `backups` inside the folder Coolify keeps for this site on the server. Coolify shows the exact path under **Persistent Storage**. **Copy that folder to another computer every day.**

| | Container `backup` |
|---|---|
| List the backups | `python -m app.backup list` |
| Make one now | `python -m app.backup now` |

Restoring needs the server's command line (SSH), because the API and the worker must be stopped first:

1. `docker ps --format '{{.Names}}' | grep -E '^(api|worker|backup)-'` shows the names of the containers. Each name ends in the site's ID, which is also in the address of the site's page in Coolify. Make sure you use the right site.
2. `docker stop <api name> <worker name>`
3. `docker exec -it <backup name> python -m app.backup restore <file>`
4. In Coolify, click **Restart**.

What happens to open cases after a restore is described in the README, under "Restoring".
