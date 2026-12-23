# Practice DNC, bot and email services

Nobody is ever called or emailed. Only made-up numbers from `0500000000` to `0500099999` are accepted.

Start them next to a **test copy** of the platform, never the real one:
`docker compose -f docker-compose.yml -f docker-compose.override.yml -f docker-compose.mocks.yml up -d --build --wait`

On Coolify they run in the test site: see [docs/DEPLOY.md](../../docs/DEPLOY.md).

- `GET http://localhost:8092/` lists all results below
- `GET http://localhost:8092/log` shows who was "called" or "emailed"
- `POST http://localhost:8092/reset` starts again

## The last two digits of the number choose the result

| Ends in | DNC check | Bot |
|---|---|---|
| any other | Not on DNC | Verified |
| 01 | On DNC | - |
| 02 | No data ("Account Number – Not Found") | Verified |
| 03 | Empty status with another message | - |
| 04 / 05 | Error 500 / no answer | - |
| 06 / 07 | Token refused / check failed | - |
| 08 | Not on DNC first, on DNC afterwards | No answer |
| 10 | Not on DNC | Verified |
| 11 | Not on DNC | Verification failed |
| 12 / 13 | Not on DNC | No answer / busy |
| 14 | Not on DNC | No answer first, verified at the second call |
| 15 | Not on DNC | Result never arrives: counts as Call Not Success after 15 minutes |
| 16 / 17 | Not on DNC | Result arrives twice / late |
| 18 / 22 | Not on DNC | Error 500 / request refused, no call |
| 19 | Not on DNC | No answer to the request, but the customer is called |
| 20 | Not on DNC | Success, but our number is missing from the answer |
| 21 | Not on DNC | Result with an unknown disposition |
| 23 | Not on DNC | Call Back in 5 minutes (`MOCK_CALLBACK_MINUTES`), verified at the callback |
| 24 | Not on DNC | Call Back at every call |
| 25 | Not on DNC | Call Back at 20:00 Dubai time, verified at the callback |

## The word before the @ chooses the email result

`failed`, `bounced`, `noresponse`, `noresult`, `twice`, `late`, `error`, `refused`, `timeout`, for example `bounced@example.com`. Every other address is verified. Only addresses ending in `@example.com` are accepted.

The service looks like a Power Automate flow: `POST /powerautomate/workflows/test/triggers/manual/paths/invoke?sig=...`. The platform receives email results in phase 2 only.

## Let the practice bot send its results

Create a key in the test copy with `create-api-key` (choose 2), then set these before starting:

- `MOCK_BOT_RESULT_URL=http://api:8000/api/v1/callbacks/bot`
- `MOCK_BOT_RESULT_KEY=` the key

## What is real and what is a draft

- From the vendors' samples: the DNC token request and check, its three answers, and the bot's request and success answer.
- The bot result follows `docs/BOT_RESULT_API.md` version 2.1: it returns the `case_id` from BulkSend, the vendor's disposition words, no call outcome and no call time.
- Draft until the vendors send samples: all error answers, and the email results.
