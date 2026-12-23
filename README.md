# Credora automated CPV platform

The approved plan is in [docs/PLAN.md](docs/PLAN.md). The design it follows is in `design/`.

**Progress:** step 15 of 16 (skeleton, sidebar, audit log, masking, encryption, sign-in, users, processes, Email CPV API setup, CPV Masters, inbound case API, practice vendor services, DNC check, bot calls, call results, retries, sending the Email CPV, tech errors and alerts, cases screen for QA, dashboard, CPV report, deletion after 90 days, backups, test site on Coolify, and step 15b: the bot vendor's dispositions and customer callbacks). Not connected to the real vendors yet: that is step 16.

**On the server:** see [docs/DEPLOY.md](docs/DEPLOY.md). The rest of this file describes the platform on this computer.

## Start it

Needs Docker Desktop and Python.

1. First time, and after every update: `python scripts/create_env.py` creates `.env`, or adds settings that are missing. It never changes existing values.
2. `docker compose up -d --build --wait`
3. First time only: `docker compose exec api python -m app.manage create-admin` creates the first Admin and shows a temporary password.
4. Open http://localhost:8090 and sign in. Create a second Admin on the Users screen, because nobody can reset their own MFA.

Stop it with `docker compose stop`. Your data is kept.

## Test it

- Backend: `docker compose -f docker-compose.test.yml up --build --exit-code-from tests`
- Practice DNC, bot and email services: see [backend/mocks/README.md](backend/mocks/README.md)
- Frontend: `npm test` inside `frontend/` (also runs when the web image is built)

## Containers

| Name | Purpose |
|---|---|
| `web` | Screens; forwards `/api` and `/health` to the API. The only one reachable from outside Docker |
| `api` | FastAPI |
| `worker` | Moves cases along: DNC check, then the bot call |
| `postgres` | Database |
| `migrate` | Updates the database structure at start, then exits. "Exited (0)" is normal |
| `backup` | Makes and tests the nightly backup |
| `mocks` | Practice DNC, bot and email services. Only on the test site and in test copies |

`docker-compose.override.yml` opens port 8090 on this computer only. Coolify does not use it. `docker-compose.test-site.yml` is made by `python scripts/test_site.py`: run it after changing `docker-compose.yml` or `docker-compose.mocks.yml`.

`/health` returns `ok`, `degraded` (worker stopped) or `down` with status 503 (database unreachable).

## Set up an Email CPV API

1. In `.env`, approve the vendor's server and store its key:
   - `EMAIL_API_HOSTS=api.vendor.com` (several: separate with commas)
   - `EMAIL_API_SECRETS='EIB_EMAIL_KEY=the-key'` (several: separate with `;`)
2. Run `docker compose up -d` to load the change.
3. On the Process screen, paste the request and write `{{secret:EIB_EMAIL_KEY}}` where the key belongs. Keys are never shown on screen.
4. Save the process, then click **Test**. This really sends the request, with sample values and your own email address.

### With a Power Automate flow

Power Automate's address holds a key: the part after `sig=`. In `.env`, write it with `/`, `+` and `=` instead of `%2F`, `%2B` and `%3D`:

```
EMAIL_API_HOSTS=<server of the flow, without https://>
EMAIL_API_SECRETS='EMAIL_FLOW_SIG=<the part after sig=>;EMAIL_FLOW_KEY=<the x-api-key>'
```

On the Process screen. The names in `{{ }}` must be the same as in every CPV Master of the process:

```
POST https://<server>/<path>/triggers/manual/paths/invoke?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig={{secret:EMAIL_FLOW_SIG}}
Content-Type: application/json
x-api-key: {{secret:EMAIL_FLOW_KEY}}

{
  "customerEmail": "{{Customer Email}}",
  "customerName": "{{Customer Name}}",
  "applicationNumber": "{{Application Number}}",
  "staffName": "{{Sales Agent Name}}",
  "agentCode": "{{Agent Code}}",
  "cardName": "{{Card Name}}"
}
```

**Waiting emails are sent as soon as the request is saved**, at any hour. Each case gets one email, without a reminder.

| Result | What happens |
|---|---|
| The flow accepted it | Email CPV sent. The customer's answer is phase 2, so the case stays there |
| No usable email address | Manual review |
| `EMAIL_REFUSED`, `EMAIL_NOT_REACHED` | Tech error; no email was sent |
| `EMAIL_UNCERTAIN` | Tech error; the email may have been sent, so it is not repeated |

"Accepted" means the flow has started. If the flow fails later, only Power Automate's run history shows it.

## Connect Power Automate

1. Create a key: `docker compose exec api python -m app.manage create-api-key` and choose 1, sending cases. It is shown once.
2. In the flow, add an HTTP action: method `POST`, address `https://<our server>/api/v1/cases`, header `X-API-Key` with the key. Turn on *Secure Inputs* in the action's settings, so the key does not show in the run history.
3. Body: copy the JSON from the CPV Master screen and replace each `…` with the form answer. Process, CPV Master and field names must be exactly the same as on screen. A field of the type **Booking date** must be written `YYYY-MM-DD`, such as `2026-12-21`; any other value is kept but shows "not valid" and gives no aging.

| Answer | Meaning |
|---|---|
| 201 | Case created. `status` is `MANUAL_REVIEW` when the mobile number is missing or not a UAE mobile |
| 200 | This submission was already received; nothing new was created |
| 400, 413, 422 | The request is wrong; `detail` says why. Nothing was saved |
| 401, 403 | Wrong key, or not allowed for this process or IP address |
| 429, 500 | Too many requests, or our error. Power Automate tries again by itself |

Other commands: `list-api-keys` and `disable-api-key`. To replace a key, create a new one, change the flow, then disable the old one.

## Connect the calling system's results

1. Create a key with the `create-api-key` command and choose 2, sending call results.
2. Send the vendor the key and [docs/BOT_RESULT_API.md](docs/BOT_RESULT_API.md) (version 2.2, plan v2.7). Every BulkSend request carries our case number as `case_id`, and the vendor returns it with the result. If the vendor's format still changes, only `backend/app/integrations/bot_result.py` should need it.

| Result (vendor's words) | What happens |
|---|---|
| Verification Success | Success, final |
| Verification Failed (with a reason) | Manual review |
| Call Not Success | Called again after the retry gap, inside calling hours. After the last retry: Email CPV |
| Call Back (with a time) | "Callback scheduled": called again at that time, also outside calling hours. Counts as a retry; on the last allowed call one extra call is made |
| Unknown word or a contradiction | Tech error |
| Nothing within 15 minutes | Taken as not answered, because the vendor only sees answered calls: the same as Call Not Success. A later result is still used while no new call or email has started |

The call outcome (answered, no answer, busy) and the time of the call are optional until phase 2. Without them the screens show "Call Not Success" and the connect rate shows "—".

### Calls without a result

- `BOT_NO_ANSWER_MINUTES` (15): how long to wait before a call counts as not answered. **0** switches this off, for phase 2: then no result is a tech error after `BOT_RESULT_MINUTES` (60).
- `BOT_NO_ANSWER_LIMIT` (30): after this many calls in a row without a result in one process, the results themselves are probably missing. Further ones become tech errors and IT gets the usual alert, until a result arrives. When it is solved, restart the cases on the Tech errors page.
- Only calls the calling system accepted are taken as not answered. An unclear or refused request stays a tech error and is never repeated by itself.

### Callbacks

- At the time the customer asked, the case is queued and every check runs again: DNC, a free line, one call per number, process active. Only calling hours and days do not apply, because the customer chose the time.
- If the call cannot be made within 30 minutes of that time and calling hours are closed by then, it waits for the next opening.
- If the customer asks for another callback on the extra call, the case goes to Email CPV.
- The dashboard shows "Callbacks pending" under Needs attention; the cases screen has a Callback filter.

## Switch on the DNC check and bot calls

**Do not do this yet: the vendor has not confirmed the format of its results, and the remaining steps are not built. Real calls start in step 16.**

Until `DNC_CLIENT_ID`, `DNC_CLIENT_SECRET` and `BOT_API_KEY` are filled in in `.env`, cases wait and nobody is called. After a change run `docker compose up -d`.

1. Fill in the three settings in `.env`, with new keys that were never shared in a chat or email.
2. Process screen: calling days, calling hours and **Bot process ID**.
3. CPV Master screen, under Bot call: **Bot campaign ID**, **Bot file name**, and the fields for card name, sales agent and agent code.

The CPV Master list shows "No calls:" with the reason while something is missing. **Waiting cases start by themselves as soon as everything is filled in**, inside calling hours.

| Tech error | Meaning | Was the customer called? |
|---|---|---|
| `DNC_...` | No clear DNC answer after 4 tries | No |
| `BOT_REFUSED`, `BOT_NOT_REACHED` | The calling system did not take the call | No |
| `BOT_UNCERTAIN` | No clear answer from the calling system | Possibly |
| `BOT_NO_RESULT` | Accepted, but no result, after 30 such calls in a row (or with the assumption switched off) | Possibly |

### Working on cases

Users see the CPV Masters of their own processes. Admins open the same pages with **Cases** in the CPV Master list.

The Admin's CPV Master list counts, per CPV Master, the cases **received** in the chosen dates: **Total cases**, **Verified** (CPV success or Email CPV success, with its share) and **Pending** (not finished yet, also manual review and tech errors). **Today** is always the cases received today.

- A case can only be changed in manual review. **Re-initiate call** saves the corrections and the comment, and starts a new round of calls.
- Each case can be re-initiated `MAX_REINITIATIONS` times (3).
- Masked fields can only be changed by an Admin.
- The search finds case numbers, the beginning of words, and complete values. Hidden values are only found when typed completely; short hidden values (8 characters or fewer) are not found at all.
- Opening a case is written to the audit log. Automatic refreshes are not.
- The case list of a CPV Master shows every field, the CPV status, **Aging**, **Received** and **Last activity**, latest activity first. The table scrolls sideways; a case opens in a panel on the right.
- **Aging** is counted in days from the field of the type **Booking date** (one per CPV Master), and stops on the day a case reached CPV success or Email CPV. 0–3 days grey, 4–7 amber, 8 or more red. Setting or changing that field also fills it in for the CPV Master's existing cases.
- **Date filter:** choose Received, Last activity or Booking date, then a period or your own From and To. Days are Dubai days.

### Dashboard

- Cases count on the day they were **received** (Dubai time), with the status they have now. So the verified rate of today rises while calls finish. The cards on the CPV Master page are different: they count a verified case on the day it was verified.
- The arrows compare with the period of the same length before it. For today, that is yesterday until the same time.
- **Needs attention** shows all open cases, whatever period is chosen.
- **Connections** shows the last hour. "Degraded" means more than 5% of the calls failed, "Failing" at least half.
- `DNC_LIMIT_PERCENT` (5) is only a mark on the screen. It never stops calls.
- **Export** saves the same numbers in Excel and is written to the audit log.
- The worker saves totals per day in `daily_stats` after every midnight and when it starts. They hold no customer data and stay when cases are deleted.

### CPV report

- One line per case, for the cases **received** in the chosen period. The call, the attempts and the email are those of the latest round; the details beside the report show every round.
- **Call status** is the last call. **Disposition** is the result: "Call Not Success" also covers a call that will be repeated, and a call without a result. Until phase 2 the call status is "Call Not Success" or "Call back" instead of no answer or busy.
- **DNC status:** "No data" means the operator does not know the number, so the customer is called. "Check off" means the DNC check is off for the process.
- **Email:** "Sent" or "Failed" is about sending. Whether the customer confirmed is phase 2.
- **Excel and CSV** contain every filtered case with every field, also fields that were removed later. Values hidden on screen are hidden in the file. One file holds at most 50,000 cases.
- Each export is written to the audit log with the person, the number of rows and which filters were used, never what was typed.
- In a CSV file, a text that could be read as a formula starts with an apostrophe.

### Tech errors

Stopped cases never continue by themselves. When the problem is solved, an Admin opens CPV Master, clicks **Tech errors** and re-initiates one case, or all cases of a process that failed at the same step.

- They continue from the step that failed, with all calling rules. If the call limit is reached, the customer gets the email instead.
- If the call result arrived late, it is used and the customer is not called again.
- The confirm window says how many customers may already have been contacted.

## Alert emails to IT

Fill in the `SMTP_...` settings and `ALERT_RECIPIENTS` in `.env`, run `docker compose up -d`, then test with `docker compose exec api python -m app.manage test-alert`.

IT gets one email per outage, about 2 minutes after the first stopped case, and a reminder after 24 hours if it continues. An outage is over when nothing went wrong for an hour. The emails hold case numbers, never customer data.

## Deletion after 90 days

Every night after midnight (Dubai), the worker deletes all cases received more than 90 days ago, also open ones, with everything that belongs to them: calls, transcripts, emails, comments and history. The daily totals and the audit log stay. The number of deleted cases is written to the audit log.

The dashboard shows open cases from day 80 as **Deleted soon**. Cases that only wait for the customer's email answer are not shown there, because nobody can do anything about them until phase 2.

## Backups

The `backup` container makes an encrypted backup every night at 02:00 (Dubai), or as soon as the server is on again. **Each one is tested by restoring it into a temporary database.** Backups are kept for 30 days in the folder `backups`.

**You have to do two things yourself:**

1. Copy the folder to another computer every day. If the server breaks, backups on the same server are lost too.
2. Keep a copy of `.env` in a safe place, apart from the backups. Without `BACKUP_PASSPHRASE` a backup cannot be opened, and without `ENCRYPTION_KEYS` the customer data in it cannot be read.

If there was no good backup for 26 hours, Admins see it on the dashboard and IT gets an email.

| | |
|---|---|
| List the backups | `docker compose exec backup python -m app.backup list` |
| Make one now | `docker compose exec backup python -m app.backup now` |
| See what went wrong | `docker compose logs backup` |

### Restoring

1. `docker compose stop api worker`
2. `docker compose exec backup python -m app.backup restore FILE`, with a name from the list
3. `docker compose up -d`

On a new server: put back `.env`, copy the file into the folder `backups`, run `docker compose up -d --build --wait`, then the three steps.

- Everything after the backup is lost. Cases that arrived later must be sent again from Power Automate.
- Open cases are stopped and shown as tech errors, because their customers may have been called after the backup was made. An Admin lets them continue.
- The replaced database is kept for 7 days.

## Good to know

- **Locked-out Admin:** `docker compose exec api python -m app.manage recover-admin` gives a new temporary password and resets MFA. It is written to the audit log.
- **Keep a safe copy of `ENCRYPTION_KEYS`, `FINGERPRINT_KEY` and `BACKUP_PASSPHRASE`, apart from the database backups.** Without the first, encrypted customer data is lost for good.
- `audit_log` can only be added to. The application has no permission to change it, and a trigger also refuses the database owner. Someone with full server access could still remove that trigger, so limit who has it.
- `DB_OWNER_PASSWORD` is set when the database is first created. Changing it in `.env` later does not change it in the database. `DB_APP_PASSWORD` can be changed: edit `.env` and start again.
- Colours and sizes come from `design/ds/credora/tokens.json`. After changing that file, run `npm run tokens` in `frontend/`.
