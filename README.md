# Support Autopilot

**A small, safety-first customer support auto-responder.** It reads incoming
messages, classifies them, replies instantly to simple questions with
pre-written answers, and escalates anything risky to a human — with the reason
attached.

Built for small shops, freelancers, and small SaaS support inboxes that do not
want a full helpdesk suite.

[![CI](https://github.com/YYMASUD/support-autopilot/actions/workflows/ci.yml/badge.svg)](https://github.com/YYMASUD/support-autopilot/actions/workflows/ci.yml)

---

## The core idea

The classifier is allowed to be wrong. It is **never** allowed to decide that a
reply may be sent.

```
customer message
      │
      ▼
 normalize  →  classify  →  deterministic policy  →  reply or escalate
                                  │
                    ┌─────────────┴─────────────┐
                    ▼                           ▼
             auto-reply (safe)            needs_human + reasons
```

The LLM only proposes `{category, confidence, urgency, sentiment, order_id}`.
A small, fully unit-tested rules engine checks the proposal against hard policy:
category allowlist, confidence threshold, urgency, sentiment, prompt-injection
signals, required details, repeat contacts, and template availability. If any
check fails, the ticket is saved and escalated instead of answered.

This is what makes it safe for a shop: **replies are fixed templates, never
model-generated prose.** The model cannot invent a refund policy.

---

## Features

- **Channel-agnostic webhook** — wire it to a form, email parser, or chat widget.
- **Pluggable classifier** — offline keyword fallback by default, or any
  OpenAI-compatible LLM (OpenAI, Ollama, vLLM, …).
- **Deterministic escalation policy** — low confidence, urgency, anger, billing,
  refunds, account access, prompt injection, missing order IDs, repeat contacts.
- **Editable canned replies** — stored in the database with `{{placeholders}}`.
- **Idempotent ingestion** — `X-Idempotency-Key` or content hashing prevents
  double replies.
- **Agent inbox UI** — server-rendered dashboard, ticket triage, replies, and
  template editing with login, sessions, and CSRF protection.
- **Human queue API** — list escalated tickets, read the history, reply, close.
- **Outbound delivery webhooks** — forward sent replies to your email/chat sender,
  and post escalations to Slack, a queue, or an on-call tool.
- **Email channel** — IMAP polling, SMTP replies, threaded conversations,
  loop prevention, and attachment-safe parsing.
- **Slack/Telegram alerts** — rich escalation cards with a direct inbox link and
  the same retry/outbox guarantees.
- **CSAT surveys** — automatic rating link on close, public feedback page, and
  satisfaction metrics on the dashboard.
- **Learning loop** — agent category corrections become labeled examples that
  can be exported and re-run through the evaluation harness.
- **Multilingual replies** — English, Spanish, and German templates with
  language detection; unsupported languages escalate.
- **Gmail / Microsoft 365** — OAuth2 refresh tokens over IMAP/SMTP XOAUTH2.
- **Worker split** — dedicated delivery worker with an optional Redis lock.
- **Real order status** — optional lookup endpoint enriches or blocks
  “where is my order?” replies; the bot never guesses.
- **Knowledge base** — grounded FAQ answers for shipping and product questions,
  editable without a redeploy.
- **Audit trail** — every classification stores model, confidence, latency,
  reasons, and the raw output.
- **Stats endpoint** — auto-reply rate, escalation rate, category mix, latency.
- **Prometheus metrics** — ingest, auto-reply, escalation, delivery, and DB gauges.
- **Abuse controls** — per-IP rate limit, request-size cap, security headers.
- **PII-aware logging** — emails, phone numbers, and card-like numbers are redacted.
- **SQLite by default, Postgres-ready** — one `DATABASE_URL` change.
- **Docker + CI included**, 144 tests, ~87% coverage, SQLite and Postgres checks.

---

## Quickstart

```bash
git clone https://github.com/YYMASUD/support-autopilot.git
cd support-autopilot
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env
.venv/bin/uvicorn app.main:app --reload
```

Create the first inbox user:

```bash
.venv/bin/python -m app.cli create-user --email you@example.com --role owner
```

Open <http://127.0.0.1:8000/ui> for the agent inbox, or
<http://127.0.0.1:8000/docs> for the interactive API.

### Send a message the bot can handle

```bash
curl -s http://127.0.0.1:8000/webhooks/inbound \
  -H 'Content-Type: application/json' \
  -d '{
    "customer_name": "Sam",
    "customer_email": "sam@example.com",
    "body": "Hi, where is my order? It still has not arrived. Order number 12345."
  }' | python -m json.tool
```

The ticket is stored as `auto_replied`, and `messages[1]` contains the rendered
reply with the order number filled in.

### Send a message that must be escalated

```bash
curl -s http://127.0.0.1:8000/webhooks/inbound \
  -H 'Content-Type: application/json' \
  -d '{
    "customer_email": "alex@example.com",
    "body": "I was charged twice and I want a refund. This is unacceptable and urgent."
  }' | python -m json.tool
```

Expect `"status": "needs_human"`, `"priority": "high"`, and reasons such as
`category_requires_human`, `urgent_message`, `negative_sentiment`.

### Try the guided demo

```bash
.venv/bin/python scripts/demo.py
```

Runs several sample messages through an isolated in-memory database and prints
the decision, reasons, and reply for each.

### Agent inbox

`/ui` is a server-rendered inbox built with Jinja2 and progressive HTMX:

- **Dashboard** — human queue, auto-reply rate, 24-hour volume, delivery health.
- **Tickets** — search across subject/customer/message, filter by status,
  category, and priority, paginate.
- **Ticket detail** — full timeline, classification confidence and policy
  reasons, delivery attempts, agent reply, close-after-reply, status editing.
- **Reply templates** — edit copy and auto-send switches without a redeploy.
- **Settings** — runtime config, integration status, team list, owner-only
  user creation.

Auth is cookie-session based (signed, `HttpOnly`, `SameSite=Lax`), passwords use
PBKDF2-SHA256, and every mutation checks a CSRF token. Set `SESSION_SECRET` and
`SESSION_HTTPS_ONLY=true` in production.

For first boot via environment, set `BOOTSTRAP_ADMIN_EMAIL` and
`BOOTSTRAP_ADMIN_PASSWORD`; an owner is created only when no users exist. Remove
those variables after the account is created.

---

## API

Admin endpoints require `X-API-Key` when `ADMIN_API_KEY` is configured.
Webhook requests require `X-Webhook-Secret` when `WEBHOOK_SECRET` is configured.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/webhooks/inbound` | Ingest a customer message |
| `GET` | `/tickets` | List tickets (`status`, `category`, `limit`, `offset`) |
| `GET` | `/tickets/{public_id}` | Full history + classification |
| `POST` | `/tickets/{public_id}/reply` | Send a human reply |
| `PATCH` | `/tickets/{public_id}` | Change status / category / priority |
| `GET` | `/replies` | List canned reply templates |
| `PUT` | `/replies/{category}` | Edit a template or its auto-send switch |
| `GET` | `/articles` | List knowledge-base articles |
| `PUT` | `/articles/{slug}` | Upsert a knowledge-base article |
| `GET` | `/corrections` | List agent category corrections |
| `GET` | `/corrections/export` | Export corrections as eval JSONL |
| `GET` | `/corrections/stats` | Correction counts by category |
| `GET` | `/stats` | Auto-reply and escalation metrics |
| `GET` | `/csat/{token}` | Public satisfaction survey page |
| `POST` | `/csat/{token}` | Submit a satisfaction rating |
| `GET` | `/deliveries` | Inspect outbound delivery attempts |
| `POST` | `/deliveries/{id}/retry` | Retry a failed delivery |
| `GET` | `/health` | Database + provider health |
| `GET` | `/metrics` | Prometheus-style counters and gauges |
| `GET` | `/ui` | Agent inbox (session auth) |
| `GET` | `/docs` | OpenAPI UI |

### Inbound payload

```json
{
  "channel": "webhook",
  "external_id": "mail-42",
  "customer_email": "sam@example.com",
  "customer_name": "Sam",
  "subject": "Where is my order?",
  "body": "Order number 12345 still has not arrived.",
  "metadata": {}
}
```

Send `X-Idempotency-Key` for exact retry safety. Without it, identical
`channel + email + name + body` content is deduplicated.

Response `201` for a new ticket, `200` with `"duplicate": true` for a replay.

### Example ticket detail (abridged)

```json
{
  "ticket": {
    "public_id": "3f1c…",
    "status": "auto_replied",
    "category": "order_status",
    "priority": "normal",
    "escalation_reasons": [],
    "messages": [
      {"direction": "in", "author": "customer", "body": "Where is my order 12345?"},
      {"direction": "out", "author": "bot", "body": "Hi Sam, … order 12345 …"}
    ],
    "classification": {
      "category": "order_status",
      "confidence": 0.84,
      "urgency": "normal",
      "sentiment": 0.0,
      "needs_human": false,
      "model": "heuristic",
      "reasons": []
    }
  },
  "duplicate": false
}
```

---

## Categories and policy

| Category | Auto-reply | Notes |
| --- | --- | --- |
| `order_status` | ✅ | Requires an extracted order ID |
| `shipping_info` | ✅ | Generic shipping timings |
| `product_question` | ✅ | Stock/size/material questions |
| `returns_refunds` | ❌ | Always human |
| `billing_payment` | ❌ | Always human, high priority |
| `account_access` | ❌ | Always human (security) |
| `complaint` | ❌ | Always human, high priority |
| `other` | ❌ | Fallback |

A reply is sent only when **all** of these hold: the category is in the
allowlist, the template is active with `auto_send=true`, confidence is at least
`CONFIDENCE_THRESHOLD`, urgency is not high, sentiment is above the negative
threshold, no injection signal is present, the message length is sane, required
details (`order_id`) are present, the customer has not contacted repeatedly in
the window, and every template placeholder can be filled.

### Escalation reasons

`no_active_template`, `template_auto_send_disabled`, `category_requires_human`,
`low_confidence`, `urgent_message`, `negative_sentiment`,
`classifier_escalation`, `prompt_injection_suspected`, `message_too_short`,
`message_too_long`, `missing_order_id`, `missing_template_data`, `repeat_contact`.

---

## Using an LLM classifier

The default `PROVIDER=heuristic` needs no network or API key, which keeps tests
and local demos fast and deterministic. For real language coverage, point the
service at any OpenAI-compatible chat-completions endpoint:

```bash
PROVIDER=openai
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
LLM_BASE_URL=https://api.openai.com/v1
```

Local Ollama example:

```bash
PROVIDER=openai
LLM_API_KEY=ollama
LLM_MODEL=llama3.1
LLM_BASE_URL=http://localhost:11434/v1
```

The classifier returns strict JSON, retries transient failures, tolerates servers
without `response_format`, and **fails closed**: if the model is unreachable or
returns garbage, the ticket is escalated with `classifier_escalation`.

> The system prompt explicitly treats customer text as untrusted data, and the
> policy engine independently detects injection patterns. Even a successful
> injection cannot cause a refund — at worst it can only trigger an escalation.

---

## Configuration

All settings are environment variables (see `.env.example`).

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./support.db` | SQLAlchemy URL (SQLite or Postgres) |
| `AUTO_CREATE_SCHEMA` | `true` | Auto-create tables; disable in production |
| `PROVIDER` | `heuristic` | `heuristic` or `openai` |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible base URL |
| `LLM_API_KEY` | — | Required when `PROVIDER=openai` |
| `LLM_MODEL` | `gpt-4o-mini` | Chat model |
| `CONFIDENCE_THRESHOLD` | `0.75` | Minimum confidence to auto-reply |
| `NEGATIVE_SENTIMENT_THRESHOLD` | `-0.5` | Escalate at or below this |
| `MAX_MESSAGE_CHARS` | `4000` | Longer messages escalate |
| `REPEAT_CONTACT_LIMIT` | `3` | Contacts per window before escalation |
| `REPEAT_CONTACT_WINDOW_HOURS` | `24` | Repeat-contact window |
| `ADMIN_API_KEY` | — | Protects ticket/reply/stats endpoints |
| `WEBHOOK_SECRET` | — | Protects the inbound webhook |
| `RATE_LIMIT_PER_MINUTE` | `120` | Per-IP webhook limit; `0` disables |
| `MAX_REQUEST_BYTES` | `1048576` | Hard request body cap |
| `SESSION_SECRET` | derived | Signing key for inbox cookies |
| `SESSION_HTTPS_ONLY` | `false` | Mark session cookie `Secure` |
| `SESSION_MAX_AGE_SECONDS` | `28800` | Inbox session lifetime |
| `BOOTSTRAP_ADMIN_EMAIL` | — | First-boot owner email |
| `BOOTSTRAP_ADMIN_PASSWORD` | — | First-boot owner password |
| `EMAIL_ENABLED` | `false` | Enable inbound/outbound email |
| `EMAIL_ADDRESS` | — | From address and own-address filter |
| `SMTP_HOST` / `SMTP_PORT` | — / `587` | Outbound mail server |
| `IMAP_HOST` / `IMAP_PORT` | — / `993` | Inbound mailbox |
| `IMAP_MAILBOX` | `INBOX` | Mailbox to poll |
| `EMAIL_POLL_SECONDS` | `60` | Poll interval |
| `EMAIL_OAUTH_PROVIDER` | — | `gmail` or `graph` for XOAUTH2 |
| `OAUTH_CLIENT_ID` / `SECRET` | — | OAuth app credentials |
| `OAUTH_REFRESH_TOKEN` | — | Mailbox refresh token |
| `OAUTH_TENANT_ID` | `common` | Microsoft tenant |
| `ORDER_LOOKUP_URL` | — | JSON order-status adapter |
| `ORDER_LOOKUP_TOKEN` | — | Bearer token for lookup |
| `KNOWLEDGE_ENABLED` | `true` | Enable article retrieval |
| `KNOWLEDGE_MIN_SCORE` | `0.5` | Minimum match score for auto-replies |
| `SLACK_WEBHOOK_URL` | — | Slack incoming webhook for escalations |
| `TELEGRAM_BOT_TOKEN` | — | Telegram bot token |
| `TELEGRAM_CHAT_ID` | — | Telegram chat/group ID |
| `PUBLIC_BASE_URL` | — | Used to build ticket links in alerts |
| `OUTBOUND_WEBHOOK_URL` | — | POST every auto-reply for delivery |
| `ESCALATION_WEBHOOK_URL` | — | POST every escalated ticket |
| `OUTBOUND_WEBHOOK_SECRET` | — | Sent as `X-Support-Secret` / HMAC key |
| `NOTIFICATION_TIMEOUT_SECONDS` | `5` | Outbound webhook timeout |
| `REDIS_URL` | — | Optional lock for dedicated workers |
| `DELIVERY_MAX_ATTEMPTS` | `5` | Attempts before dead-lettering |
| `DELIVERY_POLL_SECONDS` | `15` | Retry worker interval |
| `DELIVERY_BASE_BACKOFF_SECONDS` | `30` | First retry delay (doubles) |
| `DELIVERY_WORKER_ENABLED` | `true` | Run the in-process retry loop |
| `DELIVERY_IMMEDIATE_DISPATCH` | `true` | Attempt delivery during ingest |
| `BUSINESS_NAME` | `Acme Store` | Used in replies |
| `BUSINESS_HOURS` | `Monday to Friday, 9:00-17:00` | Used in replies |
| `SUPPORT_EMAIL` | `support@example.com` | Used in replies |

To use Postgres:

```bash
DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/support
pip install "psycopg[binary]"
```

---

## Email channel

The email worker polls an IMAP mailbox, creates tickets, and sends replies over
SMTP. It runs outside the web process:

```bash
# One batch, suitable for cron
python -m app.workers.email_poll --once

# Continuous loop
python -m app.workers.email_poll
```

Configuration:

```bash
EMAIL_ENABLED=true
EMAIL_ADDRESS=support@shop.example
EMAIL_FROM_NAME=Shop Support
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=support@shop.example
SMTP_PASSWORD=app-password
SMTP_STARTTLS=true
IMAP_HOST=imap.example.com
IMAP_PORT=993
IMAP_USERNAME=support@shop.example
IMAP_PASSWORD=app-password
IMAP_MAILBOX=INBOX
```

### Gmail and Microsoft 365

Gmail and Microsoft 365 work over IMAP/SMTP with OAuth2 XOAUTH2, so no app
passwords or provider-specific API code is required:

```bash
EMAIL_OAUTH_PROVIDER=gmail          # or graph
OAUTH_CLIENT_ID=...
OAUTH_CLIENT_SECRET=...
OAUTH_REFRESH_TOKEN=...
OAUTH_TENANT_ID=common              # graph only
```

The token is refreshed automatically and the same sender/poller code is used.
Scopes default to full Gmail mail access, or
`IMAP.AccessAsUser.All SMTP.Send offline_access` for Graph; override with
`OAUTH_SCOPE` or `OAUTH_TOKEN_URL` if needed.

How inbound mail is handled:

- Only `UNSEEN` messages are fetched; processed messages are marked `\Seen`.
- The worker ignores its own address, `Auto-Submitted`, bulk/list mail,
  auto-reply headers, and out-of-office subjects.
- HTML-only mail is converted to text; quoted history (`>` blocks and
  `On … wrote:` separators) is stripped.
- Attachments are recorded as filenames in `raw_payload`; they are never opened.
- A reply whose `In-Reply-To`/`References` matches a stored `Message-ID` is
  appended to the existing ticket and escalated with `thread_reply` — the bot
  does not auto-answer follow-ups.
- New mail runs through the normal classifier/policy pipeline. Allowed
  categories get a threaded SMTP auto-reply; everything else waits for a human.
- Agent replies from the inbox or API are sent over SMTP for email tickets.

For Gmail or Microsoft 365, use an app password (or an OAuth adapter in a
future phase); the standard IMAP/SMTP endpoints work unchanged.

---

## Order lookup

Set `ORDER_LOOKUP_URL` to connect a small JSON endpoint that fronts Shopify,
WooCommerce, Stripe, or your ERP:

```bash
ORDER_LOOKUP_URL=https://ops.example.com/orders/lookup
ORDER_LOOKUP_TOKEN=shared-bearer-token
```

Request:

```json
{"order_id": "12345", "email": "sam@example.com"}
```

Response (either shape works):

```json
{
  "found": true,
  "order": {
    "order_id": "12345",
    "status": "Shipped",
    "carrier": "DHL",
    "tracking_number": "TRK-9988",
    "tracking_url": "https://carrier.example/TRK-9988",
    "estimated_delivery": "12 Dec 2026"
  }
}
```

Behavior:

- Only runs for `order_status` with an extracted order ID.
- On success, the reply is prefixed with the concrete status, carrier, tracking,
  and ETA. The editable canned template still provides the greeting and guidance.
- `404`, `{"found": false}`, or a missing status → escalate with
  `order_lookup_failed`.
- Timeout, bad JSON, or a 5xx → escalate with `order_lookup_error`.
- If no URL is configured, the generic order-status template is used as before.

The lookup result is stored in the classification audit (`raw_json.order_lookup`),
and failures never produce a guessed answer.

---

## Knowledge base

Five safe articles are seeded on first start (shipping times, tracking, sizing,
materials, restocks). Retrieval is keyword-based, local, and deterministic; no
embeddings or external service is required.

For `shipping_info` and `product_question`, a strong article match replaces the
generic template with the article body, wrapped in a greeting and signature. The
normal policy checks still run first. Below `KNOWLEDGE_MIN_SCORE` (default `0.5`)
the template is used. Articles are never auto-sent for refunds, billing, account,
complaint, or `other` categories.

Manage articles through the API:

```bash
curl -X PUT http://127.0.0.1:8000/articles/warranty-policy \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: dev-admin-key' \
  -d '{
    "title": "Warranty policy",
    "body": "All products include a 12-month warranty.",
    "tags": "warranty guarantee",
    "active": true
  }'
```

Set `KNOWLEDGE_ENABLED=false` to disable retrieval entirely. Deactivated articles
are ignored by both retrieval and the API response.

---

## Worker split

The web process can drain the outbox itself, but production deployments should
run the dedicated worker and turn the in-process loop off:

```bash
DELIVERY_WORKER_ENABLED=false
python -m app.workers.delivery          # continuous
python -m app.workers.delivery --once   # cron
```

`python -m app.workers.email_poll` remains a separate inbound worker. For
multiple delivery workers, set `REDIS_URL`; each iteration takes a short
distributed lock so two processes do not send the same row:

```bash
REDIS_URL=redis://localhost:6379/0
DELIVERY_WORKER_LOCK_KEY=support-autopilot:delivery-worker
DELIVERY_WORKER_LOCK_SECONDS=30
```

PostgreSQL already uses `SELECT ... FOR UPDATE SKIP LOCKED`; the Redis lock adds
the same protection for SQLite and for loops that overlap with web-triggered
immediate dispatch.

---

## Outbound delivery and escalation alerts

The service records replies; it does not speak SMTP directly. Set a webhook to
hand the reply to whatever sends email or chat messages:

```bash
OUTBOUND_WEBHOOK_URL=https://your-sender.example/send
ESCALATION_WEBHOOK_URL=https://hooks.slack.com/services/...
OUTBOUND_WEBHOOK_SECRET=shared-secret
```

When an auto-reply is sent, the service POSTs:

```json
{
  "type": "auto_reply",
  "ticket_id": "3f1c…",
  "channel": "webhook",
  "to": {"email": "sam@example.com", "name": "Sam"},
  "subject": "Where is my order?",
  "body": "Hi Sam, … order 12345 …",
  "category": "order_status",
  "created_at": "2026-12-10T15:42:00+00:00"
}
```

When a ticket is escalated, it POSTs the reason list, priority, category, and
customer details to the escalation URL:

```json
{
  "type": "escalation",
  "ticket_id": "8a2d…",
  "priority": "high",
  "category": "billing_payment",
  "reasons": ["category_requires_human", "urgent_message"],
  "subject": "Charged twice",
  "customer_email": "alex@example.com"
}
```

Both calls carry `X-Support-Secret` when `OUTBOUND_WEBHOOK_SECRET` is set, plus
`X-Support-Signature: sha256=<hmac>` over the raw request body.

Agent replies sent through the API or inbox use the same outbound URL with
`"type": "agent_reply"` and an `"author"` field, so one sender integration can
handle both automated and human messages.

Delivery is durable: a row is written to `outbound_deliveries` in the **same
transaction** as the ticket, then attempted immediately. Failed attempts retry
with exponential backoff and move to `dead_letter` after
`DELIVERY_MAX_ATTEMPTS`. Inspect the queue with `GET /deliveries` and retry a
row with `POST /deliveries/{id}/retry`. Delivery is at-least-once; use the
`ticket_id` + `type` fields to deduplicate on the receiving side.

---

### Observability

`GET /metrics` exposes counters for ingested tickets, auto-replies, escalations,
classifier failures, and delivery attempts, plus database-backed gauges for
ticket and delivery status. It is intentionally unauthenticated like `/health`;
put it behind your reverse proxy if the instance is public.

```bash
curl -s http://127.0.0.1:8000/metrics | grep support_
```

Security headers (`nosniff`, `DENY` framing, no-referrer, no-store) are applied
to every response. Webhook requests are limited per IP and capped by
`MAX_REQUEST_BYTES`; oversized bodies get `413`, excess traffic gets `429` with
`Retry-After`.

---

## Learning from corrections

When an agent changes a ticket's category, the inbox records the original and
corrected labels, the latest classification, an optional note, and an optional
safe/unsafe auto-reply label. This happens from both the inbox form and
`PATCH /tickets/{id}`.

Corrections are:

- shown on the ticket detail page,
- listed at `GET /corrections`,
- summarized at `GET /corrections/stats`,
- exported as golden-format JSONL at `GET /corrections/export`,
- written to a file with:

```bash
python scripts/export_corrections.py --output evals/corrections.jsonl
python scripts/evaluate.py --file evals/corrections.jsonl
```

Cases without a safe/unsafe label still count toward category accuracy, while
auto-reply precision and recall only use rows where an agent explicitly said the
bot should have auto-replied or escalated. This lets you build a real evaluation
set from production mistakes without inventing labels.

---

## CSAT surveys

Closing a ticket creates one satisfaction survey for that ticket. Set
`PUBLIC_BASE_URL` so links are absolute:

```bash
PUBLIC_BASE_URL=https://support.shop.example
```

- Email tickets with SMTP configured get a survey email queued through the
  durable outbox.
- Other channels get a `csat_survey` event on `OUTBOUND_WEBHOOK_URL`, so your
  chat/email sender can deliver the link.
- The public page `/csat/{token}` asks for a 1–5 rating and an optional comment.
- Tokens are random, one response per ticket, and repeat submissions never
  overwrite the first.
- The inbox dashboard and `/stats` show response count, response rate, and
  average score.

If `PUBLIC_BASE_URL` is unset, the survey row is still created and the link is
shown on the ticket detail page for manual use.

---

## Multilingual replies

- The heuristic classifier detects English, Spanish, German, and French with
  stopword scoring; the LLM provider returns an ISO language code.
- English templates ship with Spanish and German translations for all three
  auto-reply categories.
- If a message is in another language, the bot does **not** auto-reply in
  English: it escalates with `unsupported_language`.
- Knowledge-base retrieval is English-only for now; translated templates are
  used instead.
- Manage translations through the API:

```bash
curl -X PUT http://127.0.0.1:8000/replies/shipping_info \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: dev-admin-key' \
  -d '{
    "body_template": "Hi {{customer_name}}, delivery is 3-5 days.",
    "translations": {"es": "Hola {{customer_name}}, la entrega tarda 3-5 días."}
  }'
```

---

## Threshold tuning

Sweep confidence thresholds over the golden set plus exported corrections:

```bash
python scripts/tune.py --extra evals/corrections.jsonl --min-precision 0.98
```

The script classifies each case once, then reports precision, recall, coverage,
and false-auto-reply rate for thresholds from 0.50 to 0.95. It recommends the
threshold with the best recall that still meets your precision floor, and prints
the exact `CONFIDENCE_THRESHOLD` value to set.

---

## Slack and Telegram alerts

Escalations can fan out to a Slack channel and a Telegram chat in addition to
the generic `ESCALATION_WEBHOOK_URL`:

```bash
PUBLIC_BASE_URL=https://support.shop.example
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_CHAT_ID=-1001234567890
```

- Slack receives a Block Kit card with priority, category, customer, policy
  reasons, and an **Open in inbox** button.
- Telegram receives an HTML message with the same details and an inbox link.
- Each destination is a separate row in `outbound_deliveries`, so retries,
  backoff, dead-lettering, and `/deliveries` inspection work identically.
- Auto-replies never trigger chat alerts; only escalations do.

---

## Reply templates

Templates live in the `reply_templates` table and are seeded on first start.
Edit them through the API without a redeploy:

```bash
curl -X PUT http://127.0.0.1:8000/replies/order_status \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: dev-admin-key' \
  -d '{
    "body_template": "Hi {{customer_name}}, we are checking order {{order_id}} and will update you today.",
    "auto_send": true,
    "active": true
  }'
```

Placeholders: `{{customer_name}}`, `{{order_id}}`, `{{business_name}}`,
`{{business_hours}}`, `{{support_email}}`, `{{category}}`, `{{subject}}`.
If a template needs a value that is not available, the ticket is escalated
rather than sending a half-filled message.

---

## Tests

```bash
.venv/bin/pytest -q --cov=app --cov-report=term-missing
```

The suite covers the decision table, renderer, heuristic classifier, LLM
provider (mocked HTTP), evaluation metrics, durable delivery retries, order
lookup adapters, knowledge retrieval, email parsing/threading/loop prevention,
IMAP polling, SMTP MIME headers, rate limiting, request limits, inbox
authentication/CSRF/XSS, and the full HTTP flow: auto-reply, escalation,
idempotency, auth, human replies, template editing, stats, and fail-closed
behavior. No network or API key is required. CI additionally applies the
Alembic migration and runs an end-to-end test against PostgreSQL.

```bash
.venv/bin/ruff check app tests
.venv/bin/ruff format --check app tests
```

### Evaluation harness

The golden dataset in `evals/golden.jsonl` measures category accuracy and, more
importantly, **auto-reply precision** — the share of automatic replies that
human labels say should have been sent. False auto-replies are the dangerous
failure mode, so CI fails if precision drops below 95%.

```bash
.venv/bin/python scripts/evaluate.py --min-precision 0.95
.venv/bin/python scripts/evaluate.py --provider openai --json
```

Use it whenever you change thresholds, templates, or the classifier prompt.

### Database migrations

Alembic owns the schema in production. `AUTO_CREATE_SCHEMA=true` is kept for
tests and local demos; set it to `false` once migrations are part of deploy.

```bash
alembic upgrade head                          # apply
alembic revision --autogenerate -m "add x"    # create
```

CI applies the migration to an empty SQLite database and runs `alembic check`
to catch model/schema drift.

---

## Docker

```bash
docker compose up --build
```

The compose file mounts a named volume at `/data` for SQLite persistence and
reads `ADMIN_API_KEY`, `WEBHOOK_SECRET`, `SESSION_SECRET`, and the optional
`BOOTSTRAP_ADMIN_*` variables from the environment. Migrations run automatically
before the server starts.

---

## Project layout

```
app/
  main.py            app factory, lifespan, health
  config.py          pydantic-settings configuration
  models.py          tickets, messages, classifications, reply templates
  schemas.py         request/response models
  core/
    classification.py  schema, heuristic classifier, order-ID extraction
    decision.py        deterministic auto-reply policy
    normalize.py       HTML stripping, context building
    rate_limit.py      sliding-window limiter
    renderer.py        safe template rendering
  middleware.py      body-size and security-header middleware
  metrics.py         dependency-free Prometheus registry
  providers/llm.py   OpenAI-compatible classifier
  services/
    pipeline.py      normalize → classify → decide → persist
    delivery.py      durable outbound outbox + retries + HMAC + SMTP
    evaluation.py    golden-set metrics
    knowledge.py     article retrieval and grounded replies
    order_lookup.py  HTTP order-status adapter
    csat.py          surveys, one-response rules, satisfaction stats
    corrections.py   agent labels, export, correction stats
    tuning.py        confidence-threshold sweeps
    redis_lock.py    optional distributed worker lock
    reporting.py     dashboard and stats queries
    users.py         accounts, password auth, bootstrap
    seed.py          default canned replies
    serializers.py   API projections
  email/             IMAP poller, SMTP sender, OAuth2/XOAUTH2, parser, ingestor
  workers/           email poll + delivery outbox workers
  ui/                Jinja2 inbox, routes, templates, static assets
  api/               webhook, tickets, replies, articles, csat, corrections, deliveries, stats
  cli.py             create-user / list-users commands
  migrations/        Alembic schema history
  evals/             golden dataset
tests/               144 tests, ~87% coverage
scripts/demo.py      offline demo
```

---

## Design notes and limits

- **Fixed replies, not generated replies.** This is deliberate for v1. If you
  later add generated wording, keep the decision layer and a human-approval path.
- **Heuristic mode is a fallback, not a replacement for an LLM.** It is
  keyword-based and English-centric; use `PROVIDER=openai` for real traffic.
- **Content deduplication** treats identical anonymous messages as duplicates.
  Always send `X-Idempotency-Key` from your integration.
- **SQLite** is fine for a single small shop. Move to Postgres before running
  multiple workers under load.
- **No outbound delivery transport built in.** Replies are recorded and POSTed
  to `OUTBOUND_WEBHOOK_URL`; connecting SMTP or a chat provider lives outside
  this service. Delivery is at-least-once, so receivers must deduplicate.
- **No rate limiting or queue.** Processing is synchronous per request; add a
  queue only when volume requires it.

## Roadmap

- Real-time chat widget and session-based conversations
- Multi-tenant workspaces with per-tenant templates and API keys
- Active learning: prompt few-shot examples from corrections
- Richer analytics and scheduled digests

## License

MIT — see [LICENSE](LICENSE).
