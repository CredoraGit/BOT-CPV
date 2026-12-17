# Call result API (draft)

The calling system sends the result of each bot call to this address, once, as soon as the call has ended.

`POST https://<our server>/api/v1/callbacks/bot`

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `X-API-Key` | The key we give you |

```json
{
  "id": "234",
  "customer_number": "0500000010",
  "called_at": "2026-12-17T10:15:30+04:00",
  "call_outcome": "CONNECTED",
  "disposition": "SUCCESS",
  "failure_reason": "",
  "duration_seconds": 95,
  "transcript": "Bot: ... Customer: ..."
}
```

| Field | Required | Meaning |
|---|---|---|
| `id` | Yes | The `id` you returned from BulkSend for this number |
| `customer_number` | Yes | The number that was called |
| `called_at` | Yes | When this call **started**. Without a time zone we read it as Dubai time |
| `call_outcome` | Yes | `CONNECTED`, `NO_ANSWER` or `BUSY` |
| `disposition` | Yes | `SUCCESS`: customer verified. `FAILED`: customer answered, but verification failed. `NOT_SUCCESSFUL`: verification was not possible, for example no answer |
| `failure_reason` | No | Why verification failed |
| `duration_seconds` | No | Whole seconds |
| `transcript` | No | Text of the conversation |

`SUCCESS` and `FAILED` are only accepted together with `CONNECTED`.

`called_at` is required because the same number, with the same `id`, can be called several times. The time tells us which call the result belongs to. Your server's clock must be right to within 2 minutes.

## Our answers

| Answer | Meaning | Send again? |
|---|---|---|
| 200 | Received | No |
| 401, 403 | Key is missing or wrong, or your IP address is not allowed | After correcting it |
| 404 | We did not request a call with this id, number and time | No |
| 409 | The result of this call was already received | No |
| 413, 422 | Too large, or a field is missing or not valid; `detail` names it | After correcting it |
| 429, 500, or no answer | Temporary problem | Yes, after a minute |

A result must arrive within 60 minutes of the call. Later results are kept, but not used.

## Please tell us

1. Can you send all required fields, with these names and words? If not, please send a real example of what you can send.
2. Do you send a result for **every** call, including no answer and busy?
3. Do you send again when we are offline? How often?
4. Which IP addresses do you send from?
5. What does BulkSend answer when something is wrong? Please send an example.
