# CPV Calling Platform: Version 1 Plan

**Status: v2.7, APPROVED on 23 Dec 2026 and built as step 15e: calls that nobody answers (section 0.6, D32, D33, A27 to A30). v2.6 was APPROVED on 22 Dec 2026 and built as step 15d: CPV Master list with date filter and totals (section 0.5, D29 to D31). v2.5 was APPROVED on 22 Dec 2026 and built as step 15c: richer cases list (section 0.4, D24 to D28). v2.4 was APPROVED on 21 Dec 2026 and built as step 15b. v2.3 was approved on 16 Dec 2026 (vendor decisions of 17 Dec added as D11 to D15). v2.4 adds the bot vendor's dispositions and customer callbacks, decided on 21 Dec 2026 (section 0.3, D16 to D22), built as step 15b before step 16. 21 Dec: results carry our `case_id` instead of the vendor's `id` (D23).**

**Source of truth: the Claude Design canvas "CPV platform screens" and the Credora design system** (imported into `design/` on 16 Dec 2026, version `1797403758-e4b2`). If this plan and the design disagree, the design wins, except where section 0.2 says otherwise and you approve it.

- **[D#]** = your decision where the design is silent (section 13)
- **[A#]** = assumption (section 13)
- **[R#]** = correction made after checking your v2 plan against the imported design (section 0.2)

---

## 0. What changed

### 0.1 v1 to v2 (your changes)

| Area | v1 plan | v2 (follows the design) |
|---|---|---|
| Structure | Process only | Process → several **CPV Masters** (e.g. ENBD → Cards, Personal Loans, Auto Loans) |
| Case fields | Fixed columns + extra_data | Admin builds the text fields per CPV Master |
| Masking | Audit log only | Per-field **Mask** flag + per-user, per-process **View masked data** right |
| Roles | IT / QA / Management | **Admin / User** |
| QA actions | Edit, re-initiate, close, release, comment | **Edit, mandatory "What did you fix?" comment, Re-initiate call** |
| Calling hours | Per weekday + calendar | **One time range on selected days** (GST) |
| Reports | None | **CPV report** with filters, drawer and Excel/CSV export |
| Dashboard | Today's totals | As designed |
| Look and feel | Navy + one accent | Credora purple design system |
| Login | Username | **Email** + password, then MFA |

### 0.2 v2 to v2.1 (corrections from the design check)

**Errors that would have caused wrong behaviour**

| # | Problem found in v2 | Correction |
|---|---|---|
| R1 | Verified rate = successes / final cases. With D1, the only final statuses *are* successes, so it would always show 100% | Verified rate = verified / **received**, as the design calculates it |
| R2 | Submission ID unique across the whole platform. Microsoft Forms numbers responses 1, 2, 3... separately for each form, so two banks' forms would clash and leads would be lost | Unique per **process + CPV Master + submission ID** |
| R3 | Masked fields encrypted, but the mobile and email were also kept in plain columns | All copies of mobile and email are encrypted. Search uses a protected fingerprint of the number |
| R4 | Searching encrypted fields is not possible with the planned index | Protected fingerprints per field, so no readable text is stored. Values the person may see: beginning of words. Hidden values: full exact value only, and not at all when 8 characters or shorter, because those could be guessed by trying |
| R5 | The call transcript can contain masked values spoken aloud | Masked-field values and long digit sequences are hidden in transcripts and failure reasons for users without View masked data. Values spoken in words cannot be caught reliably |
| R6 | "Last 4 characters" shows most of a short value (a salary of 18,500) | Values of 8 characters or fewer are hidden completely. Emails show the first letter and the domain, as in the design |

**Shown in the design but missing from v2**

| # | Design | Added to the plan |
|---|---|---|
| R7 | Cases screen has a required **"What did you fix?"** box (v2 had removed comments) | Comment restored, kept 90 days, shown in History |
| R8 | The cases screen has no Save button, only Re-initiate call | Edits, comment and re-initiation are saved **together**, or not at all |
| R9 | Call status: Connected, No answer, Busy, Not called, Queued, Bot calling | Bot callback must also send the **call outcome**, not just the disposition |
| R10 | Email status separates **Sent** from **Pending reply** | Sent = vendor accepted it. Pending reply = vendor confirmed delivery. If the vendor cannot confirm delivery, it stays Sent |
| R11 | The process screen lists several email APIs, with a "reminder" as the second | **One Email CPV API per process and no reminder email [D8].** The Create button is hidden once an API exists |
| R12 | Placeholders are written `{{Customer Email}}` and `{{case_id}}`, not `{{field:...}}` | Design format used. Saving is refused if a CPV Master of that process lacks the field |
| R13 | Case list and report show Customer and App ref, but v2 cannot tell which field is which | Field types extended: Text, Mobile, Email, **Customer name**, **Reference** |
| R14 | Dashboard has an **Export** button | Exports the figures on screen to Excel. Counts only, logged |
| R15 | Health panel shows "Inbound (Power Automate): last case 12 s ago" | Inbound calls also recorded in `api_call_log` |
| R16 | CPV Master user view has a live activity ticker and cases-per-hour chart | Added to the screen APIs, limited to assigned processes |
| R17 | Process list shows "Last call failed" / "Not configured" / "Not set" | Setup status shown. No calls are placed until calling hours are set |

**Where the plan overrides the design**

| # | Design shows | Plan keeps | Why |
|---|---|---|---|
| R18 | Keys pasted into the raw request, "encrypted when saved" | `{{secret:NAME}}` filled from `.env` (your D5) | Confirmed by you **[D7]**. The helper text on the screen changes to match |
| R19 | Retry count up to 5 | Up to 2 | Your limit, and the report has only 3 attempt columns |

### 0.3 v2.3 to v2.4 (bot vendor dispositions and customer callbacks, 21 Dec 2026)

The bot vendor sends four dispositions, a failure reason, the transcript and, when the customer asks, a callback time. It cannot send the call outcome (connected / no answer / busy) yet, because the dialer has no API. The call score follows in phase 2. The approved design changes are in `design/CpvCases.dc.html` and `design/Dashboard.dc.html` (draft canvas "CPV screens – callback changes (draft)", approved 21 Dec 2026). The vendor's document is `docs/BOT_RESULT_API.md` version 2.

| Area | v2.3 | v2.4 |
|---|---|---|
| Disposition words | `SUCCESS`, `FAILED`, `NOT_SUCCESSFUL` | The vendor's words: Verification Success, Verification Failed, **Call Back**, Call Not Success (our older words are still accepted) **[D16]** |
| Call Not Success | - | Retry like no answer; after the last retry, Email CPV. Not a tech error **[D17]** |
| `call_outcome` | Required | **Optional until phase 2** **[D18]**. Screens show "Not successful"; connect rate shows "—" |
| `called_at` | Required | **Optional until phase 2** **[D18]**. A result without it belongs to this number's latest call |
| `failure_reason` | Optional | Required with Verification Failed |
| Customer callback | Not planned | New status **Callback scheduled**; we call again at the time the customer asked **[D19 to D22]** |
| Dashboard | - | "Callbacks pending" in Needs attention; connect rate "—" until outcomes arrive |
| Cases screen | Status, history | Callback status and filter chip, callback box, **Calls** list per case |

### 0.4 v2.4 to v2.5 (richer cases list, 22 Dec 2026)

The cases list of a CPV Master shows every field, the dates that matter and the aging of each case. The design was approved on 22 Dec 2026 (draft canvas, "Cases").

| Area | v2.4 | v2.5 |
|---|---|---|
| Columns | Case, Customer, Mobile, Status, Updated | **Case** (stays on screen), **CPV status**, **every field** in the field builder's order (masked as before), **Aging**, **Received**, **Last activity**. The table scrolls sideways |
| Case details | Panel beside the list | Panel that slides in from the right, with a close button, so the wide table keeps its room |
| Date filter | None | Choose the date: **Received**, **Last activity** or **Booking date**; then All dates, Today, Last 7 days, This month, or From–To. Dubai dates. Works together with the status chips and the search **[D26]** |
| Field types | Text, Mobile, Email, Customer name, Reference | Adds **Booking date**, at most one per CPV Master, not required **[D24]** |
| Booking date | - | Read only as `YYYY-MM-DD`. Any other value is kept as received and shown "not valid", with no aging. The case is never refused for it **[D25]** |
| Aging | - | Whole days (Dubai) from the booking date to today. For a finished case, to the day it finished: CPV success, Email CPV sent or Email CPV success. Manual review, tech errors and the rest keep counting. 0–3 days grey, 4–7 amber, 8 or more red **[D27]** |
| Last activity | "Updated" (last status change) | The time of the case's latest history line |
| Database | - | `cases` gains `booking_date` (a date, not encrypted, so it can be filtered and counted; the field itself stays encrypted with the others), `last_activity_at` and `finished_at`, with indexes for the date filter. The migration fills them for existing cases **[D28]** |

- **A masked Booking date field** stays hidden for people who may not see masked values; its aging (a number of days) is still shown **[A25]**.
- **Setting or changing the Booking date field** on a CPV Master fills the booking date of that master's existing cases from their stored values. A QA correction of the field in manual review updates it as well **[A26]**.
- The CPV report and the dashboard do not change in this step.

### 0.5 v2.5 to v2.6 (CPV Master list, 22 Dec 2026)

The Admin's CPV Master list shows how many cases each CPV Master has and how far they are. The design was approved on 22 Dec 2026 (draft canvas, "CPV Master").

| Area | v2.5 | v2.6 |
|---|---|---|
| Columns | CPV Master (with "Last case … ago"), Process, Fields, Masked, Today, Review, Actions | CPV Master, Process, **Total cases**, **Verified** (with its share of the total), **Pending**, Today, Actions |
| Date filter | None | By **received date** only: All dates, Today, Last 7 days, This month, or From–To. Dubai days. Shows the total received over all CPV Masters **[D29]** |
| Verified | - | CPV success or Email CPV success **[D30]** |
| Pending | Review: cases in manual review | Every case not finished yet: queued, calling, retrying, callback, Email CPV queued, manual review and tech errors. Finished are CPV success, Email CPV sent and Email CPV success **[D31]** |
| Today | Received today | Unchanged: received today, whatever the date filter |

- Total, Verified and Pending count the cases **received** in the chosen dates. So "Last 7 days" with Pending 140 means 140 of that week's cases are still open.
- The counts are made in the database from the case status and received time, without reading any customer data. The User's CPV Master cards and the dashboard do not change.

### 0.6 v2.6 to v2.7 (calls nobody answers, approved 23 Dec 2026)

The bot vendor only sees calls the customer answered, and the calling system cannot report the others until phase 2. Until then, a call without a result is assumed to be unanswered **[D32]**.

| Area | v2.6 | v2.7 |
|---|---|---|
| Call accepted by the calling system, no result | `TECH_ERROR` after 60 minutes | After **15 minutes**, handled like Call Not Success: retry after the gap, or Email CPV after the last call **[A27]** |
| Call request unclear or refused | `TECH_ERROR` | Unchanged |
| Shown as | "No result" | **"Call Not Success"** in the case, its history and the CPV report, the same words as when the vendor reports it; "Not successful" and "Call not successful" on those screens change to it too **[D33]**. The database still records that no result arrived |
| Result arrives after the 15 minutes | Kept in the history, or used by an Admin on re-initiating | **Used**, as long as no new call or email has started for the case; otherwise kept in the history **[A28]** |
| No results at all | Each case is a tech error | After **30 calls in a row** without a result in one process, further ones become `TECH_ERROR` again, with the usual IT alert, until a result arrives **[A29]** |

- The 15 minutes and the 30 calls are `.env` settings. The first set to 0 switches the assumption off, for phase 2 **[A30]**.
- An unanswered call keeps one of the process's call slots until its time is over. With 60 minutes, a few unanswered calls would block new ones; 15 minutes frees the slots four times as fast.
- **Known risk:** when a result is lost, a customer who already spoke to the bot can be called again or get the email. The vendor's repeats and the late-result rule make this rare, but not impossible.
- No screen changes other than the words above. `docs/BOT_RESULT_API.md` becomes version 2.2: results for answered calls only, Verification Failed for a callback without a usable time, and `called_at` requested in every result.

---

## 1. Status flow

### 1.1 Status list (12)

| # | Status | Badge on screen | Who or what moves it on |
|---|---|---|---|
| 1 | `RECEIVED` | Received | System |
| 2 | `DNC_CHECK` | Checking DNC | System |
| 3 | `BOT_CALL_QUEUED` | Queued | System (calling hours, free call slot) |
| 4 | `BOT_CALL_IN_PROGRESS` | Bot calling | Bot callback or timeout |
| 5 | `CPV_CALL_FAILED` | Call failed — retry 1/2 | System, when the retry is due |
| 6 | `EMAIL_CPV_QUEUED` | Email CPV queued | System |
| 7 | `EMAIL_CPV_SENT` | Email CPV sent | Email callback or timeout |
| 8 | `MANUAL_REVIEW` | e.g. CPV failed — review (see 1.2) | Person with access to the process |
| 9 | `TECH_ERROR` | Tech error | Admin |
| 10 | `CPV_SUCCESS` | CPV success. **Final** | - |
| 11 | `EMAIL_CPV_SUCCESS` | Email CPV success. **Final** | - |
| 12 | `CALLBACK_SCHEDULED` | Callback · 22 Dec 16:00 | System, at the time the customer asked **[D19]** |

**[D1]** The design has no "close as failed" or "close as duplicate" action. A case that is never fixed stays in `MANUAL_REVIEW` until the 90-day deletion. *Effect: the "Manual review" count on the dashboard includes cases nobody can fix, so it will not return to zero.*

**How statuses map to the design**

| Design element | Statuses |
|---|---|
| Dashboard: Verified | 10, 11 |
| Dashboard: Bot in progress | 1, 2, 3, 4, 5, 12 |
| Dashboard: Manual review | 8 |
| Dashboard: Email CPV | 6, 7 |
| Dashboard: Tech error | 9 |
| Cases filter: In progress | 1 to 7, 12 |
| Cases filter: Success / Manual review / Retrying / Callback / Email CPV / Tech error | 10+11 / 8 / 5 / 12 / 6+7 / 9 |
| Dashboard: Needs attention, Callbacks pending | 12 |

### 1.2 Manual review reasons

| Reason | Badge | Fix |
|---|---|---|
| CPV failed (with the bot's failure reason) | CPV failed — review | Edit, comment, Re-initiate call |
| Email CPV failed | Email failed — review | Edit, comment, Re-initiate call |
| Email: no response / bounced | No email reply / Email bounced — review | Correct the email if needed, comment, Re-initiate call |
| No email address | No email — review | Add the email, comment, Re-initiate call |
| Invalid data (e.g. bad mobile number) | Invalid data — review | Correct, comment, Re-initiate call |

QA cannot mark a case as successful by hand. **[A3]**

### 1.3 Flow

```
Power Automate (process + cpv_master + submission_id + fields)
      |
  RECEIVED ---- invalid data ----> MANUAL_REVIEW
      |
      |-- DNC check OFF -------------------+
      |                                    |
  DNC_CHECK -- DNC = false --------> BOT_CALL_QUEUED <-------------+
      |                                    |                       |
      | DNC = true            in hours + slot free + DNC fresh     |
      |                                    |                       |
      |                          BOT_CALL_IN_PROGRESS              |
      |                            |       |       |               |
      |                        success   failed   not successful   |
      |                            |       |       (call back: see below)
      |                            |       |       |               |
      |                            |       |       |-- retries left: CPV_CALL_FAILED
      |                            |       |       |
      |                            |  MANUAL_REVIEW|
      |                       CPV_SUCCESS          |-- no retries left
      v                                            v
  EMAIL_CPV_QUEUED <-------------------------------+
      |
  EMAIL_CPV_SENT --> success: EMAIL_CPV_SUCCESS
                 --> failed / bounced / no response: MANUAL_REVIEW

  CPV_CALL_FAILED -- retry is due ---> BOT_CALL_QUEUED
  BOT_CALL_IN_PROGRESS -- call back --> CALLBACK_SCHEDULED
  CALLBACK_SCHEDULED -- the time asked ---> BOT_CALL_QUEUED (DNC checked again)
  BOT_CALL_QUEUED -- DNC recheck = true --> EMAIL_CPV_QUEUED
  EMAIL_CPV_QUEUED -- no email address --> MANUAL_REVIEW
  MANUAL_REVIEW -- Re-initiate call --> DNC_CHECK (or BOT_CALL_QUEUED if DNC is OFF)
                   (a DNC = true number therefore goes to Email CPV again)
  TECH_ERROR -- Admin Re-initiate --> the failed step, or EMAIL_CPV_QUEUED
                   if the call limit is reached
  Any external API failure ---------> TECH_ERROR
```

Any move not shown here is blocked by the system. All status changes go through one function, which also writes the history entry, so a change can never go unlogged.

---

## 2. Rules the system enforces

### 2.1 Before every bot call
All of these are checked immediately before dialling, every time. If one fails, no call is placed. A customer callback has two exceptions to points 2 and 4, in section 2.11.

1. The case is in `BOT_CALL_QUEUED`.
2. The process is active, its calling hours are set, and the current GST time is inside them.
3. If Check DNC is ON, the latest result for **this exact number** allows a call (`FALSE`, or "No data" **[D11]**) and is less than 15 minutes old. Otherwise it is checked again. **[A2]**
4. The case is within its call limit.
5. A simultaneous-call slot is free.
6. No other call to **this number** is waiting for its result, in any case. **[D13]**
7. The bot process ID, campaign ID and file name are filled in. **[D12]**

A DNC failure never counts as "not on DNC". The case goes to `TECH_ERROR`.

**DNC answers (Etisalat DNCR API) [D11]**

| `dncrStatus` | Meaning | Effect |
|---|---|---|
| `"TRUE"` | On the DNC list | No call; Email CPV |
| `"FALSE"` | Not on the list | Call |
| `null` with "Account Number – Not Found" | The operator has no data for the number | Call; recorded as **"No data"** |
| Anything else, error, no answer | Unclear | `TECH_ERROR`; no call |

### 2.2 Retries
- Retry count (0 to 2 **[R19]**) and retry gap (at least 5 minutes) are set per process. 1 call + up to 2 retries = **3 calls per round**. **[A5]**
- Next call = time of failure + retry gap. If that falls outside calling hours, it moves to the next opening time.
- **Re-initiate call** starts a new round. Maximum re-initiations per case: **3** (`.env` setting, not on screen). **[A6]** One customer could therefore receive up to 12 calls in total.
- The case screen shows the round number and re-initiations used. The button is disabled with a message when the limit is reached.

### 2.3 No accidental double contact
- The attempt is saved **before** we contact the bot or email vendor.
- If the request times out or our server restarts mid-request, we cannot know whether the customer was contacted. The case goes to `TECH_ERROR` and is **not** repeated automatically. **[A9]**
- When an Admin re-initiates a `TECH_ERROR` case, the confirm step warns: "The customer may already have been contacted."
- An uncertain call counts towards the limit and blocks the number for 60 minutes. A clear refusal by the vendor, or a server we could not reach, does not.
- If the call limit has been reached, re-initiating a `TECH_ERROR` case goes to Email CPV instead of another call.

### 2.4 Results sent to us (bot and email)

| Situation | Response | Effect |
|---|---|---|
| Valid, first result | 200 | Case moves on |
| Email "delivered" notice | 200 | Email status becomes Pending reply; case does not move |
| Unknown attempt ID (email), or no open call for this `case_id` and number (bot) **[D13, D23]** | 404 | None; logged |
| Result already received | 409 | None; logged |
| Wrong or missing key/signature | 401 | None; logged |
| Invalid format | 422 | None; logged |
| Call Back without a future `callback_at`, or Verification Failed without `failure_reason` **[D16]** | 422 | None; logged |
| Unrecognised disposition or outcome, or a contradiction such as busy and verified | 200 | Saved; case goes to `TECH_ERROR` |
| Late, no new call or email has started for the case | 200 | Result is used **[A28]** |
| Late, a new call or email has started, or the case is closed or a tech error | 200 | Saved to the history only |

### 2.5 Timeouts and alerts
- Bot: no result after 15 minutes -> as Call Not Success; `TECH_ERROR` after 30 such calls in a row **[A27, A29]**. With the assumption switched off: `TECH_ERROR` after 60 minutes. Email: no result after 72 hours -> manual review. Both are `.env` settings. **[A8]**
- DNC requests are retried automatically 3 times (after 30 seconds, 2 minutes and 5 minutes), because repeating them is harmless.
- IT alerts go by email, grouped so one outage sends one message. They contain case numbers only, never customer data. An outage is one failing step (DNC, bot or email), over all processes. It ends when nothing went wrong for an hour; a reminder follows after 24 hours.
- When an Admin re-initiates a tech error whose call result arrived late, that result is used instead of calling the customer again.

### 2.6 Incoming cases
- Body, as designed: `process`, `cpv_master` and the master's field names at the top level, plus **`submission_id`**, which the design's sample and Copy JSON do not show yet. Those three names are reserved and cannot be used as field names.
- Field names must match exactly. Unknown fields are rejected; missing fields are accepted and flagged.
- The same form submission sent twice by Power Automate returns the existing case. "The same" means same process + CPV Master + submission ID. **[R2]** If two forms feed one CPV Master, the flow must add a form prefix to the ID.
- **[D2]** There is no "possible duplicate" hold. A repeat customer is processed normally.
- A bad mobile number is accepted and sent to manual review, so the lead is not lost. Requests with no valid process, CPV Master or submission ID are refused.
- UAE mobiles are normalised: `050 123 4567`, `971501234567` and `00971501234567` all become `+971501234567`.

### 2.7 Fields and masking
- **Field types [D3, R13]:** every CPV Master has exactly one **Mobile** and one **Customer name**, and at most one **Email**, one **Reference** and one **Booking date** (v2.5). Everything else is Text. The case list, report and search use these types.
- A field with **Mask** ticked shows only the last 4 characters, e.g. `•••••• 4821`. Values of 8 characters or fewer are fully hidden, and emails show as `c••••••@example.com`. **[R6]**
- Admins always see full values. A User sees them only for processes where **View masked data** is ON.
- Masking is applied in the API layer to every response: cases, history, transcripts, failure reasons, report drawer and **exports**. **[R5]**
- The full value is still sent to the DNC, bot and Email CPV APIs.
- **Only an Admin can change a masked field [D9].** For every User it is read-only, including Users with View masked data, who can see the full value but not edit it. *Effect: if Mobile is masked, a wrong number must be corrected and re-initiated by an Admin. The case shows "Ask an Admin to correct masked fields".*
- Masked values, mobile and email are encrypted at rest. Changing a Mask tick takes effect on screen at once, and stored values are updated in the background.
- Removing a field affects new cases only. Existing cases keep their values.

### 2.8 Editing and re-initiating
- Available only in `MANUAL_REVIEW`. Fields are read-only in every other status. Masked fields can be edited by an Admin only. **[D9]**
- The "What did you fix?" comment is mandatory. Edits, comment and re-initiation are saved in one step **[R8]**; leaving the page without re-initiating discards the edits.
- History shows who, when, which field, and old → new value (masked according to rights).

### 2.9 Email CPV API (Process screen)
- Each process has exactly one Email CPV API. It sends one email per round, with no reminder. **[D8]** If a case is re-initiated and reaches the email step again, that new round sends one new email. The only other exception is an Admin re-initiating an email step that ended in `TECH_ERROR`, after the "may already have been contacted" warning.
- Placeholders: `{{Customer Email}}` (any CPV Master field), `{{case_id}}`, `{{attempt_id}}` and `{{secret:NAME}}`. **[R12]**
- Because one request serves every CPV Master in the process, the field names used must exist in all of them. This is checked when saving the process *and* when changing a master.
- Values are safely escaped, so a customer's name can never break or alter the request.
- The host must be on the approved list in `.env`. A request that appears to contain a literal key is refused. **[D5, D7]**
- **Test** uses sample values and the signed-in Admin's own email address, never a real customer.

- The emails are sent by your Power Automate flow. Its address holds a key (`sig`), so `{{secret:NAME}}` is also allowed in the address; our logs keep the address without the part after "?".
- **[D15]** In phase 1 a sent email is the last step: the case stays at `EMAIL_CPV_SENT`. Everything in this plan about email results, "Pending reply", `EMAIL_CPV_SUCCESS` and the 72-hour limit is phase 2.

### 2.10 Bot call API (your calling system) [D12, D13]
- One request per call: `POST .../crm/Commonapi/BulkSend`, with the key from `.env`.
- **Process screen:** bot process ID. **CPV Master screen:** bot campaign ID, bot file name (sent exactly as typed), and which fields fill `card_name`, `sales_agent_name` and `agent_code`. If an ID or the file name is empty, no calls are placed and the screen says why.
- `case_id` is our case number (`CPV-10001`), sent with each customer so the vendor can return it with the result **[D23]**.
- `customer_number` (9 digits) and `customer_name` come from the Mobile and Customer name fields. `agency_name`, `dialed` and `retain_previous_agnt_mapping` are the same on every call.
- The call has started when the answer has `success: true` and our number is under "Inserted Record" or "Update Record"; we save its `id`. A clear success without our number, an error, or no answer means `TECH_ERROR`, never an automatic repeat.
- The calling system cannot return our attempt ID, but it returns our `case_id` **[D23]**. Results are matched by `case_id`, the phone number and, when sent, the time of the call (see `docs/BOT_RESULT_API.md`). The vendor's own `id` is ignored. There is still only **one open call per phone number**. A second case for the same number waits. Without `called_at`, the result belongs to this case's latest call of the last 60 minutes. **[D18]**
- Confirmed by you: it dials immediately and does not redial by itself.

**Dispositions [D16, D17]**

| Vendor sends | Saved as | Case moves to |
|---|---|---|
| Verification Success | `SUCCESS` | `CPV_SUCCESS` |
| Verification Failed (+ reason) | `FAILED` | `MANUAL_REVIEW`, CPV failed |
| Call Back (+ time) | `CALLBACK` | `CALLBACK_SCHEDULED` (section 2.11) |
| Call Not Success | `NOT_SUCCESSFUL` | Retry (`CPV_CALL_FAILED`), or `EMAIL_CPV_QUEUED` after the last retry |

Words are not case sensitive; `SUCCESS`, `FAILED`, `CALLBACK` and `NOT_SUCCESSFUL` are also accepted. A `call_outcome`, when sent, must agree: Verification Success, Verification Failed and Call Back need `CONNECTED`. Without it, the call status on screen is "Not successful", "Call back" or the verification result.

### 2.11 Customer callbacks [D19 to D22]
- The vendor never calls back by itself. At the time asked, we send a new BulkSend request, as for any call.
- The case waits in `CALLBACK_SCHEDULED`, showing the date and time. History: "Callback scheduled for 22 Dec, 16:00 at the customer's request (retry 2 of 2)".
- **Counts as a retry [D20].** The callback is the next call of the round, so it uses one of the process's retries. The retry gap does not apply.
- **Last allowed call [D21].** If the customer asks for a callback on the last allowed call, it is honoured anyway: one call over the limit. If the customer asks again on that extra call, the case goes to Email CPV. At most one extra call per round.
- **Outside calling hours and days [D19].** The customer's request counts as consent, so the call is placed at the time asked, even outside the process's hours or on an unselected day. History records that it was at the customer's request. If the call cannot be placed within **30 minutes** of the time asked (no free slot, number busy with another case, process paused), and calling hours are closed by then, it waits for the next opening time. **[A23]**
- **Everything else in 2.1 still applies** before a callback: DNC checked again (on DNC → Email CPV), process active, a free slot, one open call per number, IDs filled in.
- **No limit on how far ahead [D22].** `callback_at` must be in the future (2 minutes of clock difference allowed). A callback after the case's 90-day deletion never happens: the case appears in "Needs attention" at 80 days like any open case.
- Re-initiating, editing and timeouts are unchanged: a callback call that gets no result is handled as any other call without one (section 0.6).

---

## 3. Technology

| Part | Choice | Why |
|---|---|---|
| Backend | Python, FastAPI, SQLAlchemy, Alembic | Your preference, with standard tools for the database |
| Database | PostgreSQL (JSONB for case field values; text search on unmasked values) | Reliable, strong locking, flexible fields |
| Queue/scheduler | A jobs table in PostgreSQL + one worker container | No Redis to run. The status change and its next job are saved together |
| Frontend | React + TypeScript (Vite), Tailwind, Motion | Styled to the design. Charts are custom SVG to match it |
| Fonts | Jost, Inter, JetBrains Mono, **served from our own server** | The design loads them from Google; hosting them ourselves avoids outside requests |
| Hosting | Docker Compose on Coolify, Cloudflare Tunnel | As requested |

The volume assumed is 2,000 cases/day and 10 simultaneous calls per process **[A16]**. Confirmed in step 14: 2,000 cases in 4 minutes, with 180,000 older cases and 10 people working. Senders get "429, try again" above 600 requests a minute.

**Containers:** `web` (screens, and forwards API traffic), `api`, `worker`, `postgres`, and `mocks` (test environment only).

---

## 4. Database design

Times are stored in UTC and shown in GST (Dubai).

### Users and configuration
| Table | Main fields |
|---|---|
| `users` | full_name, email (login), description, role (ADMIN / USER), password_hash, must_change_password, mfa_secret (encrypted), mfa_enabled, failed_logins, locked_until, is_active |
| `user_process_access` | user_id, process_id, can_view_masked |
| `user_sessions` | user_id, token_hash, created_at, last_seen_at, expires_at, ip |
| `processes` | name, description, is_active, dnc_enabled, retry_count (0–2), retry_gap_minutes, calling_days, calling_from, calling_to, **bot_process_id** |
| `process_apis` | process_id, name, description, raw_request (encrypted), last_test_at, last_test_status |
| `cpv_masters` | process_id, name, description, is_active, **bot_campaign_id, bot_file_name, fields used for card name, sales agent and agent code** |
| `cpv_master_fields` | cpv_master_id, field_name, field_type (TEXT / MOBILE / EMAIL / **CUSTOMER_NAME / REFERENCE**), is_masked, sort_order, **is_removed** |
| `api_clients` | name, key_prefix, key_hash, scope (cases / bot callback / email callback), allowed processes, allowed IPs, is_active, last_used_at |

Settings not shown on screen live in `.env` with safe defaults: max concurrent calls per process, max re-initiations, bot and email timeouts, DNC freshness, DNC limit percentage. **[D4]**

### Cases (deleted after 90 days)
| Table | Main fields |
|---|---|
| `cases` | case_no, process_id, cpv_master_id, submission_id, field_values (JSONB; masked values encrypted), **mobile and email (encrypted) + fingerprints for search, search_tokens (fingerprints)**, status, review_reason, failure_reason, failed_step, dnc_status, call_status, disposition, email_status, round_no, calls_in_round, reinitiation_count, next_action_at, version, inserted_at, call_initiated_at, closed_at |
| `case_events` | case_id, time, from_status, to_status, event_type, reason, triggered_by, details. Drives **History**, the report timeline and the activity ticker |
| `case_edits` | event_id, field, old_value, new_value (encrypted). The event holds who and when |
| **`case_comments`** | event_id, comment (encrypted) |
| `dnc_checks` | case_id, mobile fingerprint, result, checked_at |
| `bot_call_attempts` | case_id, round_no, attempt_no, vendor_call_id, state, call_outcome (optional, D18), disposition, failure_reason, requested_at, connected_at, completed_at, duration_sec, **callback_at, callback_note, customer_requested** (v2.4) |
| `transcripts` | bot_call_attempt_id, content (encrypted) |
| `email_attempts` | case_id, round_no, email (encrypted), vendor_ref, state, result, reason, requested_at, **delivered_at**, completed_at |
| `api_call_log` | case_id, api (DNC / bot / email / **inbound**), endpoint, http_status, duration_ms, request and response (customer data masked, secrets removed) |

### System
| Table | Main fields |
|---|---|
| `jobs` | type, case_id, run_at, state, tries, locked_until, last_error |
| `alerts` | api, first_seen, last_seen, tried_at, sent_at, resolved_at |
| `daily_stats` | day, process_id, cpv_master_id, status, reason, cases, dnc_hits, called_cases, calls, answered_calls, connected_calls, timed_calls, call_seconds (sums instead of averages, so days can be added up; no customer data; kept forever) |
| `audit_log` | time, user or API client, action, entity, entity_id, process_id, field, old_masked, new_masked, ip (kept forever) |

**Protections in the database itself**
- Unique: process + CPV Master + submission ID; case + round + attempt number; one *accepted* email per case + round; field name per CPV Master; one Email CPV API per process.
- The round number works as the version of a case: if two people act on the same case, the second is told to reload.
- The application's database user can only add to and read `audit_log`. Updates and deletes are refused.
- *Limit:* someone with full administrator access to the database server could still alter it. Restrict that access, and keep off-server backups.
- The encryption key lives in `.env`. **If it is lost, encrypted data cannot be recovered**, so keep a secure copy apart from the backups.

---

## 5. Audit log and 90-day deletion

| | Case history | Audit log |
|---|---|---|
| Edit values | Full old -> new (masked on screen per 2.7) | **Always masked, whether or not the field has Mask ticked** |
| Comments | Full text | Only that a comment was made (it may contain customer data) |
| Case views | - | Who, when, case ID |
| API calls | Masked request and response | Time, endpoint, status, case ID |
| Exports | - | Who, when, filters used, row count |
| Logins, config changes, users and rights | - | Who, what, old -> new |
| Kept | 90 days | Forever |

- Deletion runs nightly and counts from case creation, even if the case is still open. **[A17]** Cases still open at 80 days appear in "Needs attention", except those that only wait for the email answer (D15).
- Cases are deleted per whole day (Dubai time), in the same step that saves their daily totals (`daily_stats.save`). A day is counted from its cases or from its totals, never both.
- Daily totals are saved before deletion, so dashboard ranges older than 90 days use `daily_stats`. The CPV report covers the last 90 days only.
- Backups run nightly, are encrypted, and are kept for 30 days, so deleted data can remain in a backup for up to 30 more days. Each backup is tested by restoring it.
- After a restore, open cases become tech errors, so nobody is called or emailed twice. An Admin lets them continue.
- Server logs never contain customer data or secrets.

---

## 6. Roles

| Action | Admin | User |
|---|---|---|
| Dashboard | All processes | Assigned only |
| CPV Master user view, cases, history | All | Assigned only |
| See masked fields in full | Always | Only where View masked data is ON |
| Edit and Re-initiate cases in `MANUAL_REVIEW` | Yes | Assigned only |
| Change masked fields | Yes | No, even with View masked data |
| Re-initiate `TECH_ERROR` cases (one or all) | Yes | No |
| CPV report and export | All | Assigned only, masking applied |
| Processes, Email API, CPV Masters, fields | Yes | No (menu items hidden) |
| Users, rights, temporary passwords, MFA reset | Yes | No |

Permissions are checked on the server for every request. A User opening another process's case gets "not found".

---

## 7. Security
- Login with email + password, then a 6-digit authenticator code.
- Passwords: at least 12 characters, hashed with Argon2id.
- Admin creates users with a **temporary password**, generated securely on the server and shown once. It must be changed at first login and expires after 7 days.
- Authenticator-app MFA is mandatory, set up at first login. Each code works once.
- Account locks for 15 minutes after 5 failed logins.
- Sessions end after 15 minutes idle or 10 hours in total, and immediately when a user is disabled or reset. The dashboard's automatic refresh does not count as activity.
- MFA reset is by Admin only and is logged. Nobody can reset their own, so **you need at least 2 Admin users**. A server command, also logged, covers emergencies.
- Vendor keys are in `.env` only (see 2.9). DNC and bot API URLs and keys are backend settings, as the design states.
- Keys we issue to Power Automate and vendors are shown once and stored only as a hash.
- Exported files are protected against spreadsheet formula injection.
- Rate limits on login and on all inbound APIs.

---

## 8. APIs

### We provide (external)
| Method | Path | Used by |
|---|---|---|
| POST | `/api/v1/cases` | Power Automate, header `X-API-Key`. Returns the case number |
| POST | `/api/v1/callbacks/bot` | Bot vendor: our `case_id`, customer number, disposition, failure reason, **callback time and note**, transcript, duration; time of the call and call outcome optional until phase 2 (`docs/BOT_RESULT_API.md` v2.1) |
| POST | `/api/v1/callbacks/email-cpv` | Email vendor: attempt ID, result (or "delivered"), reason |
| GET | `/health` | Monitoring |

### For the screens (`/api/app/...`, user login required; API keys do not work here)
Auth and MFA, users and rights, processes and Email API (with test), CPV Masters and fields, cases (list, detail, history, re-initiate with edits), **activity ticker**, dashboard figures **and export**, CPV report (filters, paging, row detail, Excel/CSV export).

---

## 9. Screens (as designed)

| # | Screen | Design file |
|---|---|---|
| 1 | Login + MFA code | `Main` |
| 2 | Sidebar (auto-fold, pin, saved per browser) | `Sidebar` |
| 3 | Dashboard (list and chart views) | `Dashboard` |
| 4 | Processes list | `Processes` |
| 5 | Process edit | `ProcessEdit` |
| 6 | CPV Masters list (admin, with inbound API card) | `CpvMasters` |
| 7 | CPV Master edit (field builder, Mask, JSON preview) | `CpvMasterEdit` |
| 8 | CPV Masters user view | `CpvMastersUser` |
| 9 | CPV Master cases | `CpvCases` |
| 10 | Users | `Users` |
| 11 | Reports: CPV report (DNC / Email "Soon", CDR "Parked") | `Reports` |

`DashboardAnimated` is titled "previous animated version", so it will **not** be built. The "Signed in as a user with ENBD and RAK..." line on the cases screen is treated as a design note, not screen text.

**Design additions needed** (small, in the same style)
- First-login **change temporary password** and **MFA setup** (QR code + confirm code).
- Users: **edit**, **disable**, **reset MFA** and **reset password**, with confirm dialogs.
- Cases: review reason badges, round and re-initiations used, and Admin **Re-initiate** for tech errors with its warning.
- Cases: **Re-initiate all tech errors** for an Admin, by process and failed API. The confirm step shows how many cases are affected and how many customers may already have been contacted. **[D10]**
- Field builder: the **field type** dropdown, and `submission_id` in the JSON samples.
- Email API window: key helper text that matches D7. Create button hidden once an API exists.
- Cases: the "Ask an Admin to correct masked fields" note.
- Phone layout for every screen. Only the Dashboard has the top-bar menu today; Reports hides the sidebar with no replacement.

**Dashboard data rules**
- The process dropdown filters everything on the page; Today / 7 days / 30 days / Custom.
- Cases are counted by the date they were received. Arrows compare with the previous period of the same length; for today, yesterday until the same time.
- **Verified rate = verified cases / received cases. [R1]** Today's rate therefore rises through the day as calls finish.
- DNC hits bar compares with the limit in `.env` (default 5%). Display only. **[A22]**
- Bot & system health: connect rate (from call outcome; "—" with "from phase 2" while no outcomes arrive **[D18]**), average call duration, attempts per case, retries queued, live calls, API status.
- Needs attention: **Callbacks pending**, with the next callback time; opens the cases with the Callback filter. **[D19]**
- Figures refresh every 60 seconds.

**CPV report**
- Columns: Case ID, Process, Inserted, Call initiated, DNC status, Call status, Disposition, case fields (toggle), Attempt 1/2/3, Email sent, Email status.
- Case field columns: with one CPV Master selected, all its fields. Otherwise CPV Master, Customer, Mobile, App ref, and fields shared by the masters shown. Exports always include every field.
- Attempt columns show the **latest round**; the drawer timeline shows every round. **[D6]**
- Email status Failed covers failed, bounced and no response. The drawer shows which. In phase 1 the choices are Not sent, Sent and Failed (sending did not work); the customer's answers follow in phase 2. **[D15]**
- DNC status also has "No data" (D11) and "Not checked". Call status also has "No result", "Call Not Success" **[D33]** and "Call back" **[D18]**; Disposition also has "Call back".
- One export file holds at most 50,000 cases.

**Logo:** the white "Financing Brokers L.L.C." version without the IDMM line, as the design uses on login, sidebar and the phone top bar. The file `Credora Logo_Finance Brokers LLC white (1).svg` is used because its text is converted to shapes. The other SVGs need the Futura font installed and would look wrong without it. The empty margin and purple background are trimmed in step 1; the artwork is unchanged.

**Look and feel:** follow the design and the Credora tokens exactly: purple #6E236A, page background #EBEFF5, Jost (headings) + Inter (text) + JetBrains Mono, pill buttons, chart colours (received #FF1F8F, email #1A5CFF, review #FF7A00, verified #00B86B, bot #9B5CFF, tech #E0193A). Light theme only; the dark colours in the design system are not used in version 1. Animations respect "reduce motion".

---

## 10. Folder structure

```
cpv-platform/
├── docker-compose.yml
├── docker-compose.test.yml      # adds the mock APIs
├── .env.example                 # names only, no real values
├── design/                      # imported screens, Credora tokens and logos (reference only)
├── docs/                        # this plan, API guides, runbook
├── backend/
│   ├── Dockerfile
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/                # settings, database, security, masking, encryption
│   │   ├── models/
│   │   ├── api/
│   │   │   ├── public/          # cases, bot callback, email callback
│   │   │   └── app/             # endpoints for the screens
│   │   ├── workflow/            # statuses, allowed moves, call rules, calling hours
│   │   ├── services/            # cases, users, masking, reports, export, audit, alerts, retention
│   │   ├── integrations/        # dnc, bot, email (raw-request renderer)
│   │   └── worker/
│   ├── mocks/                   # fake DNC, bot and email APIs, not part of the app image
│   └── tests/
└── frontend/
    ├── Dockerfile
    ├── public/fonts/
    └── src/
        ├── pages/
        ├── components/          # sidebar, charts, tables, drawers
        ├── api/
        └── styles/              # generated from design/ds/credora/tokens.json
```

---

## 11. Build steps

| # | Step | Done when |
|---|---|---|
| 1 | Project skeleton, Docker, database, tests, Credora tokens and sidebar | All containers healthy; sidebar matches the design |
| 2 | Audit log, masking and encryption helpers | Audit entries can't be changed; masking tests pass |
| 3 | Login, temp password change, MFA setup, lockout, roles, users and rights | Admin and User log in with correct access |
| 4 | Processes, Email API (raw request + test), CPV Masters, field builder | Admin sets up the 6 processes and 7 masters in the design without code |
| 5 | Inbound case API, validation, API clients (created by server command) | A test submission creates a case under the right master |
| 6 | Mock DNC, bot and email APIs | Every outcome can be triggered on demand |
| 7 | Workflow engine, job queue, DNC and bot calls | A case goes from received to success |
| 8 | Bot callback, retries, calling-hours queue | Retries stop at the limit and never run outside hours |
| 9 | Email CPV: sending only **[D15]** | DNC and final-retry cases get exactly one email |
| 10 | Tech errors, alerts, Admin re-initiate (single and all) | An outage raises one alert, and cases recover |
| 11 | CPV Master user view, cases screen, history, edit, comment, re-initiate | QA fixes and re-initiates a case; masking matches rights |
| 12 | Dashboard, export, daily totals | Figures match the case data for every filter |
| 13 | CPV report and export | Report matches cases; exports are masked and audit-logged |
| 14 | 90-day deletion, backups, load and security tests | A restore from backup is proven |
| 15 | Coolify deployment, Power Automate connection | Full flow works on the test site using mocks |
| 15b | **v2.4:** vendor dispositions, optional outcome and call time, customer callbacks, screens as approved, practice bot and test numbers updated | Each of the four dispositions moves a case as in 2.10; a callback is placed at the time asked, also outside hours, and honoured on the last call; tests pass; test site updated |
| 15c | **v2.5:** cases list with every field, CPV status, date filter, received, last activity and aging; Booking date field type; case details as a slide-in panel | Aging and the date filter give the right cases for every date choice, also finished, invalid and masked booking dates; masked values stay hidden; tests pass; test site updated |
| 15d | **v2.6:** CPV Master list with date filter, Total cases, Verified, Pending; Fields, Masked, Review and last-case time removed | The three counts are right for every period, also with no cases; tests pass; test site updated |
| 15e | **v2.7:** a call without a result is assumed unanswered; late results used; protection against missing results; vendor document 2.2 | No result leads to a retry, and to Email CPV after the last call; a late result stops the next call; after 30 in a row cases stop as tech errors and IT is told; unclear requests are never repeated; tests pass; test site updated |
| 16 | Connect real DNC, bot and email APIs, one by one | Each is tested on internal numbers, then one bank pilots |

AAFAQ is in your original brief but not in the design. It can be added later on screen, with no code.

### Mock APIs
The last two digits of the test mobile number choose the DNC and bot result; a word in the email address chooses the email result. The full list is in `backend/mocks/README.md`. They accept made-up numbers starting with `05 000` only, so real customers cannot be used by mistake. Waiting times can be shortened so a full retry cycle runs in seconds. The bot result and all error answers use a draft format until the vendor's samples arrive.

### Tests that must always pass
- No call when DNC is true, unclear or out of date. "No data" allows a call [D11].
- Never two open calls to the same number.
- No call outside hours, on unselected days, or beyond the limit, including when several jobs run at once.
- A server restart during a call request never causes a second call.
- A User can never reach another process's data.
- A masked field is never returned in full to a User without View masked data, including in exports, history, transcripts and search.
- The same submission number from two different forms creates two cases.
- Secrets and customer data never appear in logs or the audit log.
- A callback is never placed before the time asked, never more than one call over the limit, and never to a number on DNC. Outside hours only a customer callback can call. (v2.4)

---

## 12. What I need from you

**Before step 1**
- Nothing further. The logos are received and saved in `design/logos/`.

**Before step 4**
- Field list for each CPV Master (from the Microsoft Forms), which fields are masked, and which is the name, mobile, email and reference

**Before steps 10 and 15**
- Email server (SMTP) details for alerts, and the IT recipients
- A domain name for the platform, and a test domain
- Confirmation that your Power Automate licence includes the HTTP action (normally Premium)

**Before step 16, from each vendor**

| API | Needed |
|---|---|
| All three | Test and live URLs, authentication method, sample success and error responses, timeouts, rate limits, IP allow-listing, shared or per bank |
| DNC | Number format, exact true/false field, meaning of "not found", how long a result stays valid |
| Bot call | Required fields, agent/script ID per bank, whether it accepts and returns our attempt ID, whether it blocks repeat requests, confirmation that its own redialling is off, all dispositions, **call outcomes (connected / no answer / busy)**, call duration |
| Email CPV | Required fields, template per bank, link expiry, **confirmation that its own reminders are off, whether it reports delivery**, all outcomes |
| Callbacks | Whether they can send our API key or a signature, and whether they resend if we are offline |

**From your compliance team**
- Permitted calling hours and days
- Approval for customer data passing through Cloudflare, Microsoft Forms/Power Automate, and the bot and email vendors
- Approval of the 90-day rule, including 30-day backups
- Whether 5% is the right DNC limit figure

---

## 13. Decisions and assumptions

### Your decisions
| # | Decision |
|---|---|
| D1 | No close-as-failed / close-as-duplicate; unfixed cases stay in manual review until deletion |
| D2 | No possible-duplicate hold; only exact re-sends are de-duplicated (scope corrected by R2) |
| D3 | Field builder marks one field as Mobile and optionally one as Email (extended by R13) |
| D4 | Settings not on screen live in `.env` |
| D5 | Email raw request takes keys from `.env` through `{{secret:NAME}}`; approved hosts only (field format changed by R12) |
| D6 | Report attempt columns show the latest round |
| D7 | Vendor keys stay in `.env`; they are never typed on screen |
| D8 | One verification email per round; no reminder email |
| D9 | Masked fields are read-only for all Users; only an Admin can change them |
| D10 | Admin has "Re-initiate all tech errors", by process and failed API |
| D11 | DNC `null` / "Not Found" = the operator has no data: call the customer and record "No data" |
| D12 | Bot process ID is set per process; campaign ID and file name per CPV Master, sent as typed |
| D13 | Only one open call per phone number, because the calling system cannot return our attempt ID |
| D14 | Vendor samples still missing are planned later; practice services use a draft format until then |
| D15 | Phase 1 only **sends** the Email CPV. Receiving the customer's answer is phase 2: no email results, no 72-hour limit. Cases stay at "Email CPV sent" |
| D16 | The bot vendor's dispositions are Verification Success, Verification Failed (with reason), Call Back (with time) and Call Not Success. Call score is phase 2. "Email sent" and "Email verification success" are our own statuses |
| D17 | Call Not Success = retry, like no answer; after the last retry, Email CPV. Not a tech error |
| D18 | Call outcome and time of the call are optional until phase 2 (no dialer API yet); `case_id` and customer number are required |
| D19 | A customer callback is placed at the time asked, even outside calling hours and days: the customer's request is consent, and the bank allows it. New status "Callback scheduled"; dashboard shows callbacks pending |
| D20 | A callback counts as a retry within the process's retry count |
| D21 | A callback asked on the last allowed call is still honoured (one extra call) |
| D22 | No limit on how far ahead a callback may be; the DNC check stays before every callback |
| D23 | BulkSend already has its own `id`, so we send our case number as `case_id` in BulkSend and the vendor returns it in the result; matching uses `case_id` + customer number (21 Dec 2026) |
| D24 | A **Booking date** field type marks the field aging is counted from; at most one per CPV Master (22 Dec 2026) |
| D25 | The booking date arrives as `YYYY-MM-DD` only; anything else is "not valid" and has no aging (22 Dec 2026) |
| D26 | One date filter with a choice of Received, Last activity or Booking date (22 Dec 2026) |
| D27 | Aging stops on the day a case finished; open cases count to today (22 Dec 2026) |
| D28 | The booking date is also kept as a plain date on the case, so it can be filtered and aged without decrypting every case |
| D29 | The CPV Master list has a date filter on the received date only (22 Dec 2026) |
| D30 | Verified on the CPV Master list = CPV success or Email CPV success (22 Dec 2026) |
| D31 | Pending on the CPV Master list = every case not finished, including manual review and tech errors (22 Dec 2026) |
| D32 | Phase 1: a call without a result is treated as not answered. Phase 2: the calling system reports unanswered calls (23 Dec 2026; details in section 0.6) |
| D33 | A call assumed unanswered is shown as "Call Not Success" (23 Dec 2026) |

### Assumptions
| # | Assumption |
|---|---|
| A1 | Full edit values are kept 90 days; the permanent audit log has masked values only |
| A2 | DNC is rechecked before every call. A result under 15 minutes old for the same number is reused |
| A3 | QA cannot mark a case successful by hand |
| A4 | Compliance accepts Cloudflare and vendor data handling |
| A5 | 1 call + 2 retries = 3 calls per round |
| A6 | Re-initiating resets retries, with a maximum of 3 re-initiations (up to 12 calls per customer) |
| A8 | Timeouts: bot 60 minutes (15 while A27 applies), email 72 hours |
| A9 | Email alerts to IT; bot and email requests are not repeated automatically after a timeout |
| A10 | No email address -> manual review |
| A11 | Emails are sent at any hour |
| A13 | GST, one calling time range on the selected days per process |
| A15 | Email outcomes: success, failed, no response, bounced |
| A16 | Up to 2,000 cases/day and 10 simultaneous calls per process |
| A17 | 90 days counts from case creation, even if the case is open |
| A19 | Sales agents have no login and are not notified |
| A20 | English screens; Arabic transcripts shown right-to-left |
| A21 | No call recordings, transcript only |
| A22 | DNC limit bar is display only, default 5% |
| A23 | A callback that cannot be placed within 30 minutes of the time asked waits for calling hours, if they are closed by then |
| A24 | At most one extra call per round for a callback; a second callback asked on that extra call goes to Email CPV |
| A25 | A masked Booking date stays hidden, but its aging in days is shown |
| A26 | Setting the Booking date field on a CPV Master fills it for that master's existing cases; a QA correction updates it |
| A27 | No result 15 minutes after the call request means nobody answered. The calling system dials at once, and a verification call with its result takes less than 15 minutes |
| A28 | A result that comes after the 15 minutes is still used while no new call or email has started |
| A29 | After 30 calls in a row without a result in one process, further ones are tech errors until a result arrives |
| A30 | Both limits are `.env` settings; 0 minutes switches the assumption off |

### Open points
| # | Needed | From | Before |
|---|---|---|---|
| 1 | Answers to the 6 questions in `docs/BOT_RESULT_API.md` v2 (fields, a result for every call, own redialling off, can a callback change after the call, IP addresses, resending) | Bot vendor | Step 16 |
| 2 | Sample error answers | Bot vendor | Step 16 |
| 3 | Does the file name of a campaign ever change? | Bot vendor | Step 16 |
| 4 | Does the DNC API also cover du numbers? If not, how do we treat them? | Etisalat, compliance | Step 16 |
| 5 | **Phase 2 [D15]:** how the customer confirms, sending our `attempt_id` back, the result address `/api/v1/callbacks/email-cpv`, and the 72-hour limit | You | Phase 2 |

---

## 14. Not in version 1
- Management (totals-only) role
- Holiday and Ramadan calendar, different hours per weekday. *For a public holiday, an Admin must untick that day and tick it again afterwards.*
- Close as failed / duplicate
- API clients screen (keys created by a logged server command)
- Audit log and API call log screens (data is captured; viewed by IT on the server)
- DNC report and Email verification report ("Soon"); CDR report (parked)
- Dark theme
- Sending results to other systems, transcript AI scoring, advanced analytics

**Project location:** build in `C:\Projects\cpv-platform`, not OneDrive, so `.env` secrets do not sync to the cloud.
