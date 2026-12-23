# Call result API

Version 2.2, 23 December 2026. Replaces version 2.1. Changed: results are needed for answered calls
only, a callback without a usable time is sent as `Verification Failed`, `called_at` is requested
in every result, and a result must arrive within 15 minutes.

After every call the customer answered, the vendor's system sends the result of that call to Credora: the
disposition, the failure reason, the transcript and, when the customer asks for one, the callback
time. This is **one API** for every result, including callbacks.

The vendor **never redials on its own**: not for no answer, not for a callback. Credora decides
every call and sends a new call request through the vendor's call API (BulkSend) when it is time.

## Case number

In every BulkSend request, Credora adds its case number to the customer, next to
`customer_number`:

```json
"data": [{ "case_id": "CPV-10001", "customer_number": "500000010", "customer_name": "…", … }]
```

Keep it with the call and send it back unchanged as `case_id` in the result. Your own `id` is not
needed.

## Address

`POST https://<Credora server>/api/v1/callbacks/bot`

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `X-API-Key` | The key Credora gives you. A separate key for test and live. |

Send one result per request, as soon as the call has ended, and no later than 15 minutes after the
call request.

## Examples

Verified:

```json
{
  "case_id": "CPV-10001",
  "customer_number": "0500000010",
  "disposition": "Verification Success",
  "duration_seconds": 95,
  "transcript": "Bot: ... Customer: ..."
}
```

Verification failed:

```json
{
  "case_id": "CPV-10002",
  "customer_number": "0500000011",
  "disposition": "Verification Failed",
  "failure_reason": "Date of birth did not match",
  "duration_seconds": 120,
  "transcript": "Bot: ... Customer: ..."
}
```

Customer asked to be called later:

```json
{
  "case_id": "CPV-10003",
  "customer_number": "0500000012",
  "disposition": "Call Back",
  "callback_at": "2026-12-22T16:00:00+04:00",
  "callback_note": "Customer is driving",
  "duration_seconds": 40,
  "transcript": "Bot: ... Customer: Can you call me tomorrow at 4 pm?"
}
```

Call not successful (cut off, or verification not possible):

```json
{
  "case_id": "CPV-10004",
  "customer_number": "0500000013",
  "disposition": "Call Not Success"
}
```

## Fields

| Field | Required | Meaning |
|---|---|---|
| `case_id` | Yes | The `case_id` Credora sent in BulkSend for this customer, unchanged |
| `customer_number` | Yes | The number that was called, as we sent it (`05XXXXXXXX`; `+9715XXXXXXXX` also accepted) |
| `disposition` | Yes | One of the four below |
| `failure_reason` | With `Verification Failed` | Why verification failed, in plain words |
| `callback_at` | With `Call Back` | The date and time the customer asked for. ISO 8601, for example `2026-12-22T16:00:00+04:00`. Without a time zone we read it as Dubai time. Must be in the future. |
| `callback_note` | No | Anything the customer said about the callback |
| `duration_seconds` | No | Length of the call in whole seconds |
| `transcript` | No, but please send it whenever the customer spoke | Text of the conversation |
| `called_at` | Please send it in every result | When the call started (ISO 8601). When you send the same result again, keep the same `called_at`: with it we can tell a repeated result from the result of a newer call. |

Field names are lower case, exactly as written. Disposition words are not case sensitive.

## Dispositions

| `disposition` | When | What Credora does |
|---|---|---|
| `Verification Success` | The customer was verified | Case closed as verified |
| `Verification Failed` | The customer answered, but verification failed. Also when the customer asked for a callback without a usable time; then write that in `failure_reason` | Case goes to Credora's QA team for review |
| `Call Back` | The customer asked to be called at a clear date and time in the future | Credora calls again at `callback_at`, through a new BulkSend request |
| `Call Not Success` | The call was answered, but dropped or verification was not possible | Credora retries later, as the process allows, then sends an email instead |

Please send a result for **every call the customer answered**. You do not need to report calls you
never see: no answer, busy or switched off. When no result reaches us within 15 minutes, we treat
the call as not answered and **call the customer again**, so a missing or late result means that a
customer who already spoke to the bot is called twice.

## Our answers

| Answer | Meaning | Send again? |
|---|---|---|
| 200 | Received | No |
| 401, 403 | Key missing or wrong, or your IP address is not allowed | After correcting it |
| 404 | We have no open call for this `case_id` and number | No |
| 409 | The result of this call was already received | No |
| 413 | Request too large (limit 512 KB) | After correcting it |
| 422 | A field is missing or not valid; `detail` names the field | After correcting it |
| 429, 500, 502, 503, or no answer | Temporary problem on our side | Yes, after 1 minute, up to 60 minutes |

A result must reach us **within 15 minutes** of the call request. A later result may come after we
have already called the customer again; it is then kept but not used. Please keep repeating a result
after a temporary problem, also after the 15 minutes.

The transcript may be up to 200,000 characters; longer text is cut.

## Test and live

| | Test | Live |
|---|---|---|
| Address | `https://cpv-test.credorafinance.com/api/v1/callbacks/bot` | Given at go-live |
| Key | Given separately, never by email | Given separately at go-live |

Keys are shared in a secure way agreed with Credora's IT, never by email or chat.

## Please tell us

1. Can you send these fields and these four disposition words, and keep `case_id` from BulkSend?
   If not, please send a real example of what you can send.
2. Do you send a result for every answered call within 15 minutes of the call request, with
   `called_at`?
3. Can you switch off your own redialling and rescheduling?
4. After a call, can the customer's callback time change, or can a callback be cancelled? If
   yes, we will add a second API for that.
5. Which IP addresses do you send results from?
6. Do you retry when we answer 429 or 5xx, and how often?
