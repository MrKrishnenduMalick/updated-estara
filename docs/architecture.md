# Architecture

```
 Buyer's browser ──▶ estara-web (static Next.js on Render)
   │  website, "Talk to Tara", staff dashboard (sign-in token in the Authorization header)
   │
   ├── simulated call ──▶ estara-api /api/public/sim/*  ─┐
   └── live voice (Vapi Web SDK, public key) ──▶ Vapi ──▶ │ /api/vapi/tools  (Bearer secret)
                                                 Vapi ──▶ │ /api/vapi/events (status, end-of-call)
 Staff ──▶ estara-web ──▶ estara-api /api/*  (JWT + role permissions)
                                                          ▼
                     estara-api (FastAPI on Render): tool handlers, rules, CRM, importer
                                                          ▼
                     Supabase PostgreSQL 16 (29 tables) + pg_cron (ping, demo reset)
```

**One set of tools, two front ends.** A live Vapi call and the simulated call both go through
`run_tool()` in `app/vapi/gateway.py`, which validates the arguments with the tool registry and runs the same 23 handlers (`app/vapi/tools.py`, `tools_extra.py`):

- Vapi is driven by a language model.
- The simulated call is driven by a small rule-based understanding step (`app/sim/engine.py`).
- Either way, the facts, scoring, visit booking and summaries are identical, and every tool call is
  stored (`tool_calls`) with its arguments, result and timing.

**Deterministic conversation engine.** On a live call the model calls one tool, `analyze_buyer_turn`,
on each buyer turn. The engine (`app/engine/`) decides from the buyer's words, the per-call state
and the database:

- what the buyer means, in English, Hindi, Hinglish or Bengali;
- which property they mean;
- what is true about it and whether it fits;
- what is still missing, and the limits Tara must respect.

It validates the facts it returns, and returns analysis only: Tara (the model) decides what to say
and what to ask. After the call, the transcript
is audited against the evidence the call received. Details: [CONVERSATION_ENGINE.md](CONVERSATION_ENGINE.md).

**Backend modules (`backend/app/`)**

| Module | Job |
| --- | --- |
| `properties/engine.py` | Search filters, buyer budget rules, recommendation with labels ("Best within budget", "Best for a family", …), relaxation steps, comparison with winners |
| `money.py`, `parsing.py` | Prices in each currency, lakh/crore wording, approximate USD; reading "85 lakh", "£650k" |
| `crm/` | Buyer preferences, explainable score (HOT ≥ 70, WARM ≥ 40), forward-only stage changes, assignment by city then by load, call summary |
| `visits/service.py` | Slots per project (Mon–Sat, 10:00/12:00/15:00/17:00 local, 2 per slot, 14 days), booking with row locks, reschedule, status changes |
| `vapi/` | Tool definitions and handlers, gateway (secret check, idempotency per call and tool-call ID), prompt, sync/verify/test against Vapi's API |
| `imports/` | Field aliases and auto-mapping, preview with diff, background commit in chunks |
| `routers/` | HTTP routes; every staff route declares a permission (a test fails if one doesn't) |
| `demo/seed.py` | Roles, demo team, FAQs, dataset import, 40 demo leads with calls, visits and tasks; reset |

**Data model (21 original tables; 8 more are listed at the end of this page):**

- staff: roles, team_members
- listings: developers, projects, properties, property_media
- imports: import_batches, import_rows
- CRM: leads, buyer_preferences, lead_events, lead_properties, follow_ups
- calls: calls, call_summaries, tool_calls
- visits: visit_slots, site_visits
- system: settings, audit_log, vapi_tools

Every lead, call and visit row records `data_source` (`demo` or `client`). A demo reset deletes
only the `demo` rows.

**Security**

- Passwords are hashed with argon2. Tokens are signed JWTs that expire after 12 hours.
- Sign-in is rate-limited by IP address and by email.
- Each role has its own list of permissions.
- CORS allows only the listed origins. Security headers are on both services.
- Vapi tool calls need the Bearer secret.
- Public endpoints are rate-limited, and live voice has daily and per-visitor caps.
- The audit log records sign-ins, imports, settings changes, visit confirmations, tool syncs
  and resets.
- Secrets live only in Render's environment or your local `.env`.

**Why these choices**

- **ESTARA's own sign-in, not Supabase Auth.** The API holds every rule. That keeps one place to
  check permissions and lets the database move to any PostgreSQL later.
- **A static website.** It is free, fast, needs no server and can't leak server secrets.
- **The simulated call.** It keeps the demo working with no microphone, no Vapi credit and no
  network voice.


## Sales intelligence and synthetic GPS (upgrade branch)

Vapi remains the sole conversation/LLM layer. Its Function tools call the FastAPI gateway;
handlers execute business logic and read/write the database. Added backend tools include
`sales_intelligence`, `property_location_intelligence`, and `property_deep_analysis`.
The sales scenario library contains 550 contextual scenario IDs. Conversation state carries an
active tree/node and a paused stack to support topic interruption and resume. Property records
can store synthetic GPS coordinates with source and verification metadata; synthetic pins must
not be described as real/geocoded locations. See `docs/sales-intelligence-upgrade.md`.

## Vapi integration, knowledge and memory (this release)

```
Dashboard ─▶ /api/admin/integrations/vapi ─▶ integrations/vapi_manager.py ─▶ integrations/vapi_api.py ─▶ Vapi API
Vapi assistant ─▶ POST /api/vapi/tools ─▶ vapi/gateway.py ─▶ integrations/tool_registry.py (validate)
               ─▶ handler (vapi/tools.py, vapi/tools_extra.py) ─▶ properties / memory / knowledge / crm / visits ─▶ PostgreSQL
Vapi assistant ─▶ POST /api/vapi/events (status-update incl. forwarding, transfer-update, end-of-call-report)
```

| Module | Job |
| --- | --- |
| `integrations/vapi_api.py` | Vapi REST client: assistants and tools, retries on 429/5xx, Vapi's error messages |
| `integrations/vapi_manager.py` | Connect (validate, encrypt, store), select/create/update assistant with read-back, sync, verify, test, status, history |
| `integrations/tool_registry.py` | The single source of tool definitions; argument validation; dispatch |
| `secretbox.py` | Fernet encryption of secrets saved from the dashboard |
| `memory/service.py` | Identity by phone (+ name), requirement history with priority and source, merging records |
| `knowledge/service.py` | Extraction, chunking, verification workflow, BM25 + trigram retrieval, evidence validation |
| `notify.py` | Team notifications (stored, optional webhook) |
| `routers/integrations.py`, `routers/knowledge.py` | Dashboard APIs for the above |

New tables (migration `0003`): `buyer_requirements`, `knowledge_documents`, `knowledge_chunks`,
`knowledge_verifications`, `transfer_events`, `notifications`, `integration_configs`,
`integration_runs`; new columns on `leads` (identity, merge pointer); `site_visits.scheduled_at`
may be empty for offered/accepted visits. Row Level Security is enabled on every public table
with no policies, so Supabase's REST roles can read nothing; the API connects as the owner.

Roles: administrator, sales manager, sales agent, **viewer** (read-only). Permissions are checked
by the API on every route; the dashboard only hides what a role cannot use.

See [knowledge-and-memory.md](knowledge-and-memory.md) and [vapi-setup.md](vapi-setup.md).

## Release 3: Tara sales platform

The specification's target layout (section 15) maps onto existing modules; nothing was moved
for the sake of moving it, so imports, tests and migrations stay stable.

| Target (section 15) | Where it lives |
| --- | --- |
| integrations/vapi: client, account_manager, assistant_manager, tool_sync, webhook_manager | `integrations/vapi_api.py`, `integrations/vapi_accounts.py` (several saved accounts, one active, switching, approvals), `integrations/vapi_manager.py`, `vapi/sync.py`, `vapi/gateway.py` (accepts every saved account's secret, pins each call to its account) |
| tools: registry, generator, dispatcher, handlers | `integrations/tool_registry.py`, `vapi/tools.py`, `vapi/tools_extra.py`, `vapi/tools_geo.py` |
| intelligence: intent, context, decision, scenario registry, qualification, matching, memory | `engine/understand.py`, `engine/buyer_context.py`, `engine/context.py`, `engine/consultant.py`, `scenarios/` (generator, executor, registry), `crm/scoring.py`, `properties/engine.py`, `memory/service.py` |
| rag: ingestion, chunking, embeddings, hybrid retrieval, reranking, evidence, validation, fallback | `knowledge/service.py` (ingestion of PDF/TXT/MD/CSV, chunking, BM25), `rag/embeddings.py` (local LSA embeddings, pgvector), `rag/retrieval.py` (rewrite, decompose, hybrid + RRF, rerank, dedup, contradictions, freshness, confidence, fail-closed, evidence log), `rag/scenarios.py` (RAG tests and metrics) |
| geo: search, distance, nearby places | `geo/service.py` (PostGIS geography + GiST, haversine fallback) |
| sales: discovery, objections, lead scoring, conversion, follow-ups | `sales/intelligence.py`, `crm/scoring.py` (100-point configurable model), `crm/service.py`, `visits/service.py` |
| api: vapi_tools, vapi_events, admin | `vapi/gateway.py`, `routers/*.py`, `routers/intelligence.py` (dataset, GPS, scenarios, decision tree, RAG, lead scoring, buyer context) |

New tables (migrations `0005`, `0006`): `nearby_places`, `scenarios`, `scenario_versions`,
`scenario_runs`, `scenario_results`, `rag_models`, `evidence_records`, `lead_scores`; new property
columns (state, subtype, price range, INR price, lift, maintenance, legal status, rental
potential, investment suitability, nearby facilities, data timestamp); budget-shape columns on
`buyer_preferences`; `calls.vapi_account`; account fields on `integration_configs`;
`site_visits.demo_booking`, `visit_slots.synthetic`. PostGIS `geog` columns and the pgvector
`embedding` column are added only when those extensions are available; everything works without
them (haversine distance, cosine over stored vectors).
