# WhatsApp Chatbot — Integration Specification

**System:** Tehki STU — WhatsApp customer enquiry & RFQ chatbot
**Integrates with:** `sensoft_inbound_chatbot` v19.0.2.0.0 — Odoo 19 module (on the `sensoft_inbound` framework)
**Scope:** Integration only (architecture, endpoint mapping, session/token lifecycle, idempotency, error handling). **Conversation/dialog design and message copy are out of scope.**
**Channel:** Provider-agnostic — written against a generic WhatsApp channel adapter, with notes for Meta Cloud API vs a BSP (Twilio/360dialog/etc.).
**Version:** 0.1 · 2026-08-08

---

## 1. Purpose & scope

This document specifies how the **chatbot orchestrator** integrates with the Sensoft inbound API to recognise customers, look up products, and create draft RFQs from WhatsApp conversations.

In scope: component architecture and trust boundaries; the three API calls and when they fire; identity/session/token lifecycle; idempotency and retry semantics; error and reject handling; data protection; configuration and observability.

Out of scope: NLU/intent modelling, dialog state copy, message wording, button/list layouts, and any product-recommendation logic. Those belong to a separate conversation-design document. This spec defines the *contract and control flow*, not the words.

---

## 2. System context

```mermaid
flowchart LR
  Cust[Customer on WhatsApp] --- WA[(WhatsApp platform)]
  WA -- webhook --> ADP[Channel Adapter]
  ADP --> ORC[Chatbot Orchestrator]
  ORC -- send --> ADP
  ADP -- send --> WA
  ORC -- bearer + mTLS --> GW[API Gateway]
  GW --> ODOO[(Odoo 19: sensoft_inbound_chatbot)]
  ORC --- SS[(Session Store / Redis)]
  ORC --- SEC[(Secrets Manager)]
```

Components:

- **Channel Adapter** — provider-specific edge that verifies inbound webhooks, normalises messages to a canonical shape, and sends outbound messages. Isolates the orchestrator from Cloud API vs BSP differences.
- **Chatbot Orchestrator** — provider-agnostic core. Owns conversation session state, decides which API call to make, and shapes replies. The only component that holds the bearer token to Odoo.
- **API Gateway** — terminates mTLS and enforces bearer auth in front of Odoo; the module's `X`-less bearer scheme is the transport auth.
- **Session Store** — short-lived per-conversation state (Redis or equivalent), TTL-bound.
- **Secrets Manager** — bearer token, webhook signing secrets, session-store credentials.

The customer never reaches Odoo directly; all Odoo calls are server-to-server from the orchestrator through the gateway.

---

## 3. Trust boundaries & security

- **Inbound authenticity.** The adapter MUST verify every inbound webhook before processing (provider-specific signature; see §11). Unverified payloads are dropped.
- **Outbound to Odoo.** The orchestrator authenticates to Odoo with a **bearer service token** (Odoo native `auth="bearer"`, rpc scope) over mTLS at the gateway. The token lives in the secrets manager and is rotated on a schedule; it is never logged or sent to the client.
- **No PII in logs.** Phone numbers and names are never logged in clear text — hash or truncate. `customer_ref` is already opaque and may be logged for tracing.
- **Least privilege.** The Odoo bearer user is scoped to what the three endpoints need: read `res.partner`/`product`, create `sale.order`/`crm.lead`. Nothing else.
- **Network.** Orchestrator↔gateway↔Odoo traverse a private network; Odoo is not internet-exposed.

---

## 4. Channel adapter (provider-agnostic)

The adapter presents a stable interface so the orchestrator is provider-neutral.

**Canonical inbound message** (adapter → orchestrator):

```json
{
  "channel_message_id": "wamid.xxx",     // provider message id (for dedupe)
  "from_phone": "+60123456789",          // E.164, normalised
  "timestamp": "2026-08-08T07:15:00Z",
  "type": "text | interactive | other",
  "text": "do you have chilli noodles?", // when type=text
  "interactive": { "id": "...", "title": "..." } // when a button/list reply
}
```

**Outbound operations** (orchestrator → adapter):

| Operation | Purpose |
|---|---|
| `send_text(to, body)` | Free-form reply (only valid inside the 24h window) |
| `send_interactive(to, payload)` | Buttons / list (product choices, confirmations) |
| `send_template(to, template, vars)` | Re-engagement **outside** the 24h window |

**24-hour customer-service window.** WhatsApp allows free-form replies only within 24h of the customer's last inbound message. Beyond that, re-engagement requires a pre-approved template. The adapter exposes the window state; the orchestrator honours it (see §5, which deliberately aligns the token TTL to the same 24h).

**Provider notes (informative):**

- *Meta WhatsApp Cloud API* — verify webhooks via the `X-Hub-Signature-256` HMAC over the raw body using the app secret; send via the Graph API `/messages` endpoint; the 24h window and template approval are Meta-managed.
- *BSP (Twilio/360dialog/…)* — webhook verification and send are the BSP's scheme (e.g. Twilio signature validation); the 24h window still applies but is surfaced via the BSP. Only the adapter changes; §5–§9 are unaffected.

---

## 5. Identity, session & token lifecycle

**Identity is the phone number, not the token.** Every inbound message carries the sender's E.164 phone; that is the durable key. `customer_ref` is a disposable per-session handle.

**Session state** (keyed by `from_phone`, stored in the session store, TTL 24h):

| Field | Purpose |
|---|---|
| `customer_ref` + `ref_expiry` | Opaque token from `/query/customer`; 24h TTL |
| `match_status` | `matched` / `not_found` / `multiple_match` |
| `cart` | Collected RFQ lines `[{item_code, quantity, note}]` |
| `pending_idempotency_key` | Stable key for the current submission (see §6) |
| `last_inbound_at` | Drives the 24h window check |
| `guest_contact` | `{phone, name}` when unrecognised |

**Lifecycle rules:**

1. On the **first inbound of a conversation** (no live session, or `customer_ref` expired), the orchestrator calls `/query/customer` with the phone to (re)mint a fresh `customer_ref`. It does **not** try to reuse an old token.
2. `customer_ref` TTL is **24h**, deliberately aligned to the WhatsApp customer-service window. In practice the token and the window expire together, so a lapsed conversation naturally triggers a re-verify on the next message.
3. If a call returns `INVALID_CUSTOMER_REF` mid-session (token expired/rotated), the orchestrator **re-verifies by phone once**, replaces the cached token, and retries the original call.
4. Tokens are never persisted beyond the session store and never used to "remember" a customer across days — re-verification is cheap and safer.

---

## 6. API contract & call mapping

Base path `/api/v1` on the Odoo host (e.g. `https://erp.sensoft.cloud`). Every request carries `Authorization: Bearer <token>`; POST bodies are `application/json`. Successful calls return the JSON shown below; any error uses the framework reject envelope `{ "status": "error", "code": "<CODE>", "ref": "<value>", "detail": { } }` with the HTTP status mapped in §9. Full machine-readable schemas: the module's `doc/openapi.yaml`. The `curl` examples use `https://erp.sensoft.cloud` and a placeholder `<token>`.

**The `company` field** (optional on every endpoint) is the Odoo `res.company` **id** that scopes the request — *not* the customer's company (use `guest_contact.company_name` for that). If omitted, the API uses the service user's company; in Tehki's **single-company** database that is the main company (`base.main_company`), whose id is **`1`** on a standard install. You can confirm it in **Settings → Companies** or via `env.ref('base.main_company').id`. Set it explicitly only when running multiple companies. (The framework also accepts an AutoCount company code here.)

| Step | Call | When |
|---|---|---|
| Recognise | `POST /api/v1/query/customer` | First inbound / token refresh |
| Look up | `GET /api/v1/query/product?q=&limit=&company=` | Customer references a product |
| Order status | `POST /api/v1/query/order_status` | Validated customer asks about their order(s) |
| Capture lead | `POST /api/v1/inbound/capture_lead` | First contact from an unrecognised sender (`not_found`) |
| Submit | `POST /api/v1/inbound/chatbot_quotation` | Customer confirms the RFQ |

### 6.1 Recognise customer — `POST /api/v1/query/customer`

Resolve the sender's phone to a minimal profile and mint the session `customer_ref`. Called on first inbound and on token refresh.

**Input** (JSON body)

| Field | Type | Req | Notes |
|---|---|---|---|
| `phone` | string | yes | Sender number in any format; normalised to E.164 server-side |
| `company` | string/int | no | Odoo `res.company` id (or AutoCount code); defaults to `1` (single-company) — see §6 |

**Output** (`200`)

| Field | Type | Notes |
|---|---|---|
| `match_status` | enum | `matched` (one account) / `multiple_match` (≥2, ask which) / `not_found` (none) |
| `accounts` | array | Account profiles for this phone — **always an array**: 1 for matched, ≥2 for multiple_match, empty for not_found |

Each `accounts[]` entry is an **account profile**:

| Field | Type | Notes |
|---|---|---|
| `customer_ref` | string | Opaque 24h token for this account |
| `display_name` | string\|null | Account / company (commercial entity) name |
| `contact_name` | string\|null | The matched contact person, if any |
| `customer_type` | enum\|null | `b2b` / `b2c` (from the commercial entity) |
| `is_registered` | bool\|null | Established customer (`customer_rank > 0`) |
| `preferred_language` | string\|null | e.g. `ms_MY` |
| `default_currency` | string\|null | e.g. `MYR` |
| `account_active` | bool\|null | |
| `has_price_list` | bool\|null | Signals a custom price list exists; prices themselves are never returned |
| `routing_hint` | string\|null | Sales-team code when available |

On `matched`, store `accounts[0]`'s `customer_ref` and `preferred_language` in the session. `not_found` (empty `accounts`) is normal → proceed on the guest path.

**Example**

```bash
curl -X POST "https://erp.sensoft.cloud/api/v1/query/customer" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{ "phone": "0123334567" }'
```
```json
{
  "match_status": "matched",
  "accounts": [
    {
      "customer_ref": "v1.gAAAAABm7Xq…",
      "display_name": "Kedai Runcit Ah Meng Sdn Bhd",
      "contact_name": "Siti",
      "customer_type": "b2b",
      "is_registered": true,
      "preferred_language": "ms_MY",
      "default_currency": "MYR",
      "account_active": true,
      "has_price_list": true,
      "routing_hint": null
    }
  ]
}
```
An unmatched number returns `{ "match_status": "not_found", "accounts": [] }`.

The module normalises the inbound number to **E.164** before matching (region from `sensoft_chatbot.default_region` or the company country) and matches against `phone`/`phone_sanitized`. Passing the number as received from the webhook is fine. If customer records aren't stored consistently, populate `phone_sanitized` (install `phonenumbers`) for reliable matches.

#### Handling `multiple_match` (which company?)

A phone can map to more than one **account**. `accounts` is always an array, and `match_status` tells you how to read it (matches are grouped by the Odoo commercial entity, `commercial_partner_id`):

- **`matched` → `accounts` has one entry.** A company and its own contacts share one commercial entity, so a phone shared between them — or belonging to several contacts of the *same* company — collapses to a single account, and quotations created for it roll up to that company. *This is the common case (multiple contacts of one company).*
- **`multiple_match` → `accounts` has two or more.** When the phone belongs to contacts under *different* companies (e.g. the same person purchases for two firms), the API can't guess which the request is for, so it returns them all for the chatbot to disambiguate.

Every entry is the same **account profile** (the fields in the §6.1 table), so once the customer picks one it's immediately usable — no follow-up call. For the *choice itself* the chatbot only needs `display_name` (the company name); the rest rides along for use **after** selection (e.g. `preferred_language` to localise, `default_currency` at quotation).

**Chatbot flow:** on `multiple_match`, show the `accounts[]` `display_name`s, ask *"Which company are you enquiring for?"*, then continue using the chosen entry's `customer_ref` exactly as a single `matched` account (for `order_status` and the quotation). No re-verification is needed — the refs are already bound to the sender's phone.

Example `multiple_match` response:

```json
{
  "match_status": "multiple_match",
  "accounts": [
    {
      "customer_ref": "v1.gAAA…X", "display_name": "Company X Sdn Bhd", "contact_name": "Ali",
      "customer_type": "b2b", "is_registered": true, "preferred_language": "en_US",
      "default_currency": "MYR", "account_active": true, "has_price_list": true, "routing_hint": null
    },
    {
      "customer_ref": "v1.gAAA…Y", "display_name": "Company Y Trading", "contact_name": "Ali",
      "customer_type": "b2b", "is_registered": false, "preferred_language": "en_US",
      "default_currency": "MYR", "account_active": true, "has_price_list": false, "routing_hint": null
    }
  ]
}
```

**Errors** — non-2xx reject envelope `{ status:"error", code, ref }` (see §9). `not_found`/`multiple_match` are **200**, not errors.

| `code` | HTTP | When | Chatbot handling |
|---|---|---|---|
| `MISSING_PHONE` | 422 | No `phone` sent | Internal bug — retry; don't surface to the customer |
| `UNKNOWN_COMPANY` | 422 | `company` given but not found | Config error — alert ops |
| `TOKEN_KEY_MISSING` | 500 | Token key not configured | System error — apologise, retry later, escalate |
| `INTERNAL_ERROR` | 500 | Unexpected | System error — apologise, retry later |

### 6.2 Product search — `GET /api/v1/query/product`

Fuzzy product lookup for RFQ. Returns SKU-level identity only — never price, cost or exact stock.

**Input** (query string)

| Param | Type | Req | Notes |
|---|---|---|---|
| `q` | string | yes | Search text, ≥ 2 chars |
| `limit` | int | no | 1–10, default 5 |
| `company` | string | no | Odoo `res.company` id (or AutoCount code); defaults to `1` (single-company) — see §6 |

**Output** (`200`) — `{ "results": [ … ] }`, each item:

| Field | Type | Notes |
|---|---|---|
| `item_code` | string | SKU — the RFQ line identifier |
| `product_name` | string | |
| `short_description` | string\|null | |
| `uom` | string | Base unit of measure |
| `min_order_qty` | number | Sales MOQ; `0` = no minimum |
| `is_quotable` | bool | |
| `availability_state` | enum\|null | `available` / `lead_time` / `unavailable` / null (null when `stock` absent) |
| `image_url` | string\|null | |

The orchestrator uses `item_code` as the line id and `min_order_qty` to pre-validate quantities before submission.

**Example**

```bash
curl -G "https://erp.sensoft.cloud/api/v1/query/product" \
  -H "Authorization: Bearer <token>" \
  --data-urlencode "q=noodle" \
  --data-urlencode "limit=3" \
  --data-urlencode "company=1"
```
```json
{
  "results": [
    {
      "item_code": "FG-NOODLE-01",
      "product_name": "Chilli Pan Mee 100g",
      "short_description": "Spicy dry noodle, 100g pack",
      "uom": "Units",
      "min_order_qty": 50,
      "is_quotable": true,
      "availability_state": "available",
      "image_url": "https://erp.sensoft.cloud/web/image/product.template/42/image_512"
    }
  ]
}
```

**Errors** — reject envelope `{ status:"error", code, ref }` (see §9). An empty `results` list is a normal **200**, not an error.

| `code` | HTTP | When | Chatbot handling |
|---|---|---|---|
| `BAD_QUERY` | 400 | `q` missing or < 2 chars | Ask the customer for a longer / more specific product name |
| `UNKNOWN_COMPANY` | 422 | invalid `company` | Config error — alert ops |
| `INTERNAL_ERROR` | 500 | Unexpected | System error — apologise, retry later |

### 6.2a Order status — `POST /api/v1/query/order_status`

A validated customer's own order status. **Validated only** — call only with a live `customer_ref` (`match_status = matched`); guests are routed to human follow-up.

**Input** (JSON body)

| Field | Type | Req | Notes |
|---|---|---|---|
| `customer_ref` | string | yes | Validated token; partner taken from it, never from a client id |
| `phone` | string | no | If present, enforces the token↔sender binding |
| `order_ref` | string | no | Filter within the caller's own orders |
| `open_only` | bool | no | Only incomplete orders (see below) |
| `limit` | int | no | 1–10, default 5 |
| `company` | string | no | Odoo `res.company` id; defaults to `1` (single-company) — see §6 |

**Output** (`200`) — `{ "orders": [ … ] }`, each item:

| Field | Type | Notes |
|---|---|---|
| `order_ref` | string | e.g. `S00042` |
| `status` | enum | `quotation` / `confirmed` / `cancelled` |
| `order_date` | date\|null | |
| `requested_delivery_date` | date\|null | Native `commitment_date` |
| `delivery_status` | enum\|null | `pending` / `partial` / `full` / null (null when `sale_stock` absent) |
| `amount_total` | number\|null | The customer's own order total |
| `currency` | string\|null | |
| `line_count` | int\|null | |

Results cover the caller's **commercial family** (the company and all its contacts), so the caller sees their company's orders whichever contact placed them — but never another company's. An unknown/foreign `order_ref` returns an empty list — never an error that reveals existence. Set `open_only: true` for the **"incomplete / open orders"** intent — orders that are not cancelled and not fully delivered (draft/sent quotations plus confirmed-but-undelivered); uses `delivery_status` when `sale_stock` is installed, else falls back to "not cancelled".

**Example**

```bash
curl -X POST "https://erp.sensoft.cloud/api/v1/query/order_status" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{ "customer_ref": "v1.gAAAAABm7Xq…", "phone": "+60123334567", "open_only": true }'
```
```json
{
  "orders": [
    {
      "order_ref": "S00042",
      "status": "confirmed",
      "order_date": "2026-08-05",
      "requested_delivery_date": "2026-08-20",
      "delivery_status": "pending",
      "amount_total": 1250.00,
      "currency": "MYR",
      "line_count": 3
    }
  ]
}
```

**Errors** — reject envelope `{ status:"error", code, ref }` (see §9). An empty `orders` list is a normal **200**.

| `code` | HTTP | When | Chatbot handling |
|---|---|---|---|
| `MISSING_CUSTOMER` | 422 | No `customer_ref` (guest) | Not a recognised customer — offer to capture a lead / register |
| `INVALID_CUSTOMER_REF` | 401 | Token invalid / expired | Session expired — silently re-verify by phone; if it recurs, ask them to resend |
| `UNKNOWN_COMPANY` | 422 | invalid `company` | Config error — alert ops |
| `INTERNAL_ERROR` | 500 | Unexpected | System error — apologise, retry later |

### 6.2b Capture lead — `POST /api/v1/inbound/capture_lead`

First-contact capture for an unrecognised sender. Call when `/query/customer` returns `not_found`, before any RFQ.

**Input** (JSON body)

| Field | Type | Req | Notes |
|---|---|---|---|
| `guest_contact` | object | yes | `{ "phone": <req>, "name": <opt>, "company_name": <opt> }` — the customer's own details (`name`→contact, `company_name`→business name). Distinct from the top-level `company` (Odoo scope). |
| `subject` | string | no | Short enquiry subject; seeds the lead Notes field (new lead only) |
| `note` | string | no | Enquiry text; logged to the lead's chatter as an internal note |
| `escalate` | bool | no | `true` → schedule a follow-up **activity** so a human picks it up |
| `company` | string | no | Odoo `res.company` id; defaults to `1` (single-company) — see §6 |

**Output** (`200`)

| Field | Type | Notes |
|---|---|---|
| `status` | `"ok"` | |
| `record_type` | `"lead"` | |
| `action` | enum | `created` (new) / `found` (existing open guest lead) |
| `lead_ref` | string | Internal `crm.lead` id |
| `escalated` | bool | `true` if a follow-up activity was scheduled on this call |

Find-or-creates **one** open `crm.lead` per E.164-normalised phone, so repeated calls (and a later RFQ on the guest path) reuse the same lead. The enquiry (`subject`/`note`) is recorded on the lead's **chatter** (internal, notification-free `_message_log`), building a conversation trail across contacts; `subject` also seeds the Notes field on a new lead. Set `escalate: true` for enquiries that need human follow-up — it schedules a `mail.activity` "To Do" assigned to the lead's salesperson (else `sensoft_chatbot.followup_user_id`), skipped if the lead already has an open activity. A **guest RFQ** (`/inbound/chatbot_quotation`) always escalates automatically, since a quotation needs a human.

**Example**

```bash
curl -X POST "https://erp.sensoft.cloud/api/v1/inbound/capture_lead" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
        "guest_contact": { "phone": "60162684847", "name": "Siti", "company_name": "Kedai Runcit Ah Meng Sdn Bhd" },
        "subject": "Bulk pricing for export",
        "note": "Asked about halal cert and MOQ for chilli pan mee to Singapore.",
        "escalate": true
      }'
```
```json
{
  "status": "ok",
  "record_type": "lead",
  "action": "created",
  "lead_ref": "138",
  "escalated": true
}
```

**Errors** — reject envelope `{ status:"error", code, ref }` (see §9).

| `code` | HTTP | When | Chatbot handling |
|---|---|---|---|
| `MISSING_CUSTOMER` | 422 | No `guest_contact.phone` | Internal bug — ensure the phone is sent |
| `UNKNOWN_COMPANY` | 422 | invalid `company` | Config error — alert ops |
| `INTERNAL_ERROR` | 500 | Unexpected | System error — apologise, retry later |

### 6.3 Submit RFQ — `POST /api/v1/inbound/chatbot_quotation`

Create the draft. **Hybrid:** a `customer_ref` yields a draft `sale.order`; a `guest_contact` yields (or updates) the guest `crm.lead`. Send **exactly one** of the two.

**Input** (JSON body)

| Field | Type | Req | Notes |
|---|---|---|---|
| `idempotency_key` | string | yes | Stable per submission; stored as `x_autocount_docno = "WA:<key>"` (known-customer path) |
| `customer_ref` | string | one-of | Known customer → draft `sale.order` |
| `guest_contact` | object | one-of | `{ "phone": <req>, "name": <opt>, "company_name": <opt> }` → `crm.lead` (name→contact, company_name→business name) |
| `requested_delivery_date` | date | no | Written to native `commitment_date` (non-binding while draft) |
| `company` | string | no | Odoo `res.company` id; defaults to `1` (single-company) — see §6 |
| `lines` | array | yes | 1–50 × `{ "item_code": <req>, "quantity": <req>, "note": <opt> }` |

**Output** (`201`/`200`)

| Field | Type | Notes |
|---|---|---|
| `status` | `"ok"` | |
| `record_type` | enum | `quotation` / `lead` |
| `action` | enum | `created` / `updated` (guest lead reused) / `noop` (idempotent replay) |
| `quotation_ref` | string\|null | SO ref (e.g. `S00043`); null on the lead branch |
| `lead_ref` | string\|null | `crm.lead` id; null on the quotation branch |
| `odoo_order_id` | int\|null | |
| `line_count` | int | Accepted lines |
| `rejected_items` | array\|null | `{ item_code, reason }` for dropped lines (see §9.2) |

**Example** — known customer

```bash
curl -X POST "https://erp.sensoft.cloud/api/v1/inbound/chatbot_quotation" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
        "idempotency_key": "5f3c9e2a-…",
        "customer_ref": "v1.gAAAAABm7Xq…",
        "requested_delivery_date": "2026-08-20",
        "lines": [ { "item_code": "FG-NOODLE-01", "quantity": 100, "note": "urgent" } ]
      }'
```
```json
{
  "status": "ok",
  "record_type": "quotation",
  "action": "created",
  "quotation_ref": "S00043",
  "lead_ref": null,
  "odoo_order_id": 91,
  "line_count": 1,
  "rejected_items": null
}
```

**Example** — guest (creates or updates the phone-keyed lead)

```bash
curl -X POST "https://erp.sensoft.cloud/api/v1/inbound/chatbot_quotation" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
        "idempotency_key": "9a1b7c4d-…",
        "guest_contact": { "phone": "60162684847", "name": "Siti", "company_name": "Kedai Runcit Ah Meng Sdn Bhd" },
        "requested_delivery_date": "2026-08-22",
        "lines": [ { "item_code": "FG-NOODLE-01", "quantity": 80 } ]
      }'
```
```json
{
  "status": "ok",
  "record_type": "lead",
  "action": "updated",
  "quotation_ref": null,
  "lead_ref": "138",
  "line_count": 1,
  "rejected_items": null
}
```

The module returns facts only — the chatbot composes its own customer reply from `record_type`/`action`/`rejected_items` (and the per-endpoint **Errors** tables below). Handle `rejected_items` per §9.2.

**Errors** — reject envelope `{ status:"error", code, ref, detail? }` (see §9). A successful submit may still include `rejected_items` (a **200**, partial) — see §9.2.

| `code` | HTTP | When | Chatbot handling |
|---|---|---|---|
| `MISSING_IDEMPOTENCY_KEY` | 422 | No `idempotency_key` | Internal bug — mint one and retry |
| `MISSING_CUSTOMER` | 422 | Neither `customer_ref` nor `guest_contact.phone` | Collect a guest contact, then resubmit |
| `INVALID_CUSTOMER_REF` | 422 | Token invalid / expired (note: 422 here, 401 on `order_status`) | Session expired — re-verify by phone, then resubmit |
| `EMPTY_DOCUMENT` | 422 | No lines, or all lines failed validation | Tell the customer the items couldn't be added; re-collect (see `detail.rejected`) |
| `UNKNOWN_COMPANY` | 422 | invalid `company` | Config error — alert ops |
| `INTERNAL_ERROR` | 500 | Unexpected | System error — apologise, retry with the same `idempotency_key` |

---

## 7. Orchestration flow

Integration-level control flow (dialog wording excluded).

```mermaid
sequenceDiagram
  participant WA as WhatsApp
  participant ORC as Orchestrator
  participant API as Sensoft API (Odoo)
  WA->>ORC: inbound (phone, text) [verified, de-duped]
  alt no live session or token expired
    ORC->>API: POST /query/customer {phone}
    API-->>ORC: match_status + customer_ref (or not_found)
  end
  loop product resolution
    ORC->>API: GET /query/product?q=...
    API-->>ORC: results[] (item_code, uom, min_order_qty)
    ORC->>WA: present options (copy out of scope)
    WA->>ORC: selection + quantity
  end
  Note over ORC: on confirm → mint idempotency_key, persist in session
  alt customer_ref present
    ORC->>API: POST /inbound/chatbot_quotation {customer_ref, lines, key}
    API-->>ORC: record_type=quotation, quotation_ref
  else guest
    ORC->>API: POST /inbound/chatbot_quotation {guest_contact, lines, key}
    API-->>ORC: record_type=lead, lead_ref
  end
  ORC->>WA: reply (composed by the bot)
```

**Branch selection:** the orchestrator chooses the submit branch from `match_status` captured at recognise time — `matched` → send `customer_ref`; `not_found` (or `multiple_match` that the flow couldn't disambiguate) → collect a name and send `guest_contact`.

---

## 8. Idempotency & retry semantics

- **All three calls are retry-safe.** `/query/*` are side-effect-free. `/inbound/chatbot_quotation` is made idempotent by `idempotency_key` (the module stores it as `x_autocount_docno = "WA:<key>"` and returns the original record with `action:"noop"` on a repeat).
- **Key generation.** Mint one UUID when the customer **confirms** a submission; persist it as `pending_idempotency_key` and reuse it for every retry of that submission. A subsequent, separate RFQ mints a new key.
- **Inbound de-duplication.** WhatsApp/BSP webhooks are at-least-once. De-dupe on `channel_message_id` so a redelivered inbound isn't processed twice.
- **Retry policy to Odoo.** Retry on network error / 5xx with capped exponential backoff (e.g. 3 attempts), reusing the same `idempotency_key`. Do **not** blind-retry 4xx (client/mapping errors) — handle per §9.
- **Timeouts.** Set a request timeout (e.g. 10s). On timeout, retry with the same key; the dedup guarantees at-most-one record.

---

## 9. Error handling

### 9.1 Reject envelope

Non-2xx responses use the framework envelope:

```json
{ "status": "error", "code": "<CODE>", "ref": "<offending value>", "detail": { } }
```

HTTP status derives from the code. Orchestrator handling:

| Code | HTTP | Orchestrator action |
|---|---|---|
| `INVALID_CUSTOMER_REF` | 401 | Re-verify by phone once, refresh token, retry the call |
| `MISSING_PHONE` | 422 | Internal bug — phone must always be present; log + alert |
| `BAD_QUERY` | 400 | Query too short/invalid — re-prompt for a longer term |
| `MISSING_CUSTOMER` | 422 | Neither ref nor guest phone sent — attach `guest_contact` |
| `MISSING_IDEMPOTENCY_KEY` | 422 | Bug — ensure a key is always minted before submit |
| `EMPTY_DOCUMENT` | 422 | No valid lines (see `detail.rejected`) — re-collect items |
| `UNKNOWN_COMPANY` / `MISSING_COMPANY` | 422 | Config — fix company defaulting |
| `UNKNOWN_QUERY_TYPE` / `UNKNOWN_DOC_TYPE` | 404 | Deploy/routing error — alert ops |
| `TOKEN_KEY_MISSING` | 500 | Server misconfig — alert ops |
| `INTERNAL_ERROR` | 500 | Retry w/ backoff (same key); escalate if persistent |

### 9.2 Partial line rejects

A successful submit may still return `rejected_items` (the good lines are kept). Each entry is `{ item_code, reason }`:

| Reason | Meaning | Suggested handling |
|---|---|---|
| `UNKNOWN_ITEM` / `MISSING_ITEM` | Code not found / blank | Ask the customer to reselect the product |
| `AMBIGUOUS_ITEM` | Code matched multiple variants | Disambiguate (re-run search, offer variants) |
| `ARCHIVED_ITEM` | Product archived | Treat as unavailable |
| `NOT_QUOTABLE` | Not sellable (`sale_ok=false`) | Treat as unavailable |
| `BELOW_MOQ` | Quantity under `sale_min_qty` | Prompt for the minimum (from search `min_order_qty`) |

The orchestrator should reconcile `rejected_items` against the cart and confirm the accepted lines with the customer before treating the RFQ as complete.

---

## 10. Data protection (PDPA)

- **Minimise.** The API already withholds email, address, tax id, price, cost and exact stock. The orchestrator stores only what a live conversation needs, in the ephemeral session store.
- **Ephemeral state.** Session records are TTL-bound (24h) and purged; Odoo remains the system of record. Do not build a shadow customer database in the orchestrator.
- **Lawful basis & retention.** Processing the customer's WhatsApp phone/profile requires a documented lawful basis; define a retention limit for logs and session data and enforce it.
- **Right to erasure.** Provide a path to purge a phone's session state and correlate to Odoo records on request.

---

## 11. Configuration reference

| Key | Description |
|---|---|
| `SENSOFT_API_BASE_URL` | e.g. `https://erp.sensoft.cloud` |
| `SENSOFT_BEARER_TOKEN` | Odoo bearer service token (secrets manager) |
| `SENSOFT_DEFAULT_COMPANY` | Optional company id/code sent with calls |
| `HTTP_TIMEOUT_MS` / `RETRY_MAX` / `RETRY_BACKOFF_MS` | Client resilience |
| `SESSION_TTL_SECONDS` | Session/token cache TTL (default 86400 = 24h) |
| `WA_WEBHOOK_SECRET` | Provider webhook signing secret (Meta app secret / BSP) |
| `WA_SEND_CREDENTIALS` | Provider send credentials (Graph token / BSP key) |

---

## 12. Observability & ops

- **Correlation id** per conversation and per submission (reuse the `idempotency_key` for submit tracing); log it alongside `customer_ref` (opaque) — never the raw phone.
- **Metrics:** verify hit/miss rate, product-search latency, submit success vs reject rate, per-reject-code counts, token-refresh count, webhook dedupe count.
- **Alerts:** spikes in `INTERNAL_ERROR`/`TOKEN_KEY_MISSING` (server health), `UNKNOWN_*_TYPE` (deploy drift), and elevated `BELOW_MOQ`/`NOT_QUOTABLE` (catalogue/config issues).

---

## 13. Assumptions & open items

- The gateway performs mTLS + bearer termination; the module's `X-Api-Key` is not used (bearer is the transport auth).
- Single default company assumed unless `SENSOFT_DEFAULT_COMPANY` is set; multi-company routing (which company per conversation) is an open item if Tehki operates more than one.
- `INVALID_CUSTOMER_REF` currently surfaces as HTTP 422 on the *submit* path (framework default) and 401 on the *query* path; the orchestrator should treat **either** as "token invalid → re-verify" (match on the `code`, not the HTTP status).
- Product search is text-`ilike`; if fuzzy/typo tolerance is needed, that is a module-side enhancement, not an orchestrator concern.
