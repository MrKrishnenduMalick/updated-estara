# ESTARA

ESTARA is an AI real estate sales platform for developers and brokers. Its agent, **Tara**, talks
to buyers by voice (Vapi) or chat. She is the only conversational brain: ESTARA's backend gives her
analysis and evidence each turn (the buyer's context, matching homes and why they fit, nearby
places, verified answers, what is still unknown) and she decides what to say and ask. She
recommends properties, handles objections honestly, compares homes, qualifies the buyer and books
a site visit request, which your team confirms in the dashboard.

This repository is a complete demo, safe to share publicly. Everything in it is synthetic: 2,900
properties from ₹20 lakh to over ₹100 crore in 51 cities across 8 countries, 5,758 nearby places,
the developers, projects, policies and all the people. It
runs on free plans only: GitHub, Render, Supabase and Vapi's free credit.

| Part | Where | What it is |
| --- | --- | --- |
| `backend/` | Render web service (Python 3.12, FastAPI) | API, rules, CRM, the Vapi tool gateway, the simulated call |
| `frontend/` | Render static site (Next.js static export) | Public website, the "Talk to Tara" page, staff dashboard |
| `dataset/` | in the repo | Generator, validator, the 2,900-property dataset, nearby places and demo policy documents (JSON, CSV, Markdown) |
| `vapi/` | for review | Exported tool definitions (`tools.json`) and Tara's instructions (`assistant_prompt.md`); regenerate with `python scripts/export_vapi.py` |
| `supabase/cron.sql` | Supabase SQL editor | Keep-awake ping and demo reset every 6 hours |
| `render.yaml` | Render Blueprint | Creates both Render services in one go |
| `e2e/smoke.mjs` | your machine or CI | Browser test of the whole demo, at desktop and phone width |

## Honesty rules built into the code

- Tara has no facts of her own. Every price, date, size and availability she says comes from a
  tool that reads the database. Tool answers are ready-to-speak text (lakh, crore, AED, £), so the
  language model never makes up a number.
- A budget marked maximum, fixed or preferred is never exceeded. A flexible budget may stretch, by
  10% by default, and Tara says so when it does. When she widens the area, bedroom count or type
  to find a match, she says that too.
- Lead scores and stage changes follow fixed, explainable rules. The AI can move a lead forward,
  but never into the staff-only stages (completed visit, negotiation, converted, lost).
- The AI can only request a site visit. A signed-in staff member confirms it.
- In demo mode, a request to speak to a human books a callback instead of dialling anyone.
- Company answers come only from documents a staff member has verified, with a citation. If
  nothing covers a question, Tara says she has no confirmed answer and the team gets a task.
  Call transcripts and earlier AI answers are never treated as evidence.
- A buyer's must-haves (a hospital within 3 km, possession by a date, a strict budget) are hard
  filters: a property that fails one, or can't be shown to meet it, is never offered as a match.
- Buyers are remembered across calls (caller ID, or phone number plus name on the web), with a
  history of every change to their requirements. Earlier details are used only once identity is
  verified.
- The business decisions are made by a deterministic engine, not the language model: budget,
  must-haves, which property "the second one" is, what is true about it, and the next step.
  Replies are checked against the records before they are spoken. Each call's transcript is
  fact-checked afterwards, and unsupported statements are flagged for the team. This reduces
  wrong answers; it does not guarantee there are none.
- Tara understands and replies in English, Hindi, Hinglish and Bengali.
- Several Vapi accounts can be saved; exactly one is active. Switching, choosing or changing an
  assistant, disconnecting, and changing or deleting synced tools first show the exact target,
  change and impact, and apply only after approval. Calls in progress stay on their own account.
- Nearby places, slots and bookings in the demo are synthetic and labelled so; a demo booking is
  never described as a confirmed visit.

## Start here

- **Setup guide (local, Supabase, Vapi, tests, deploy): [SETUP_GUIDE.md](SETUP_GUIDE.md)**
- **What changed in this release: [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)**
- Connect Vapi from the dashboard: [docs/vapi-setup.md](docs/vapi-setup.md)
- Knowledge, evidence and buyer memory: [docs/knowledge-and-memory.md](docs/knowledge-and-memory.md)
- Conversation engine and answer validation: [docs/CONVERSATION_ENGINE.md](docs/CONVERSATION_ENGINE.md)
- Live checklist for your Vapi assistant: [docs/VAPI_MANUAL_VERIFICATION.md](docs/VAPI_MANUAL_VERIFICATION.md)
- Evaluation results: [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md)

- Run it on your computer: [docs/local-development.md](docs/local-development.md)
- Put it online for free: [docs/deployment.md](docs/deployment.md), which links to the Supabase,
  Render and Vapi guides
- Show the demo to someone: [docs/demo.md](docs/demo.md)
- How it fits together: [docs/architecture.md](docs/architecture.md)

All guides are in [docs/](docs/):

- [installation](docs/installation.md)
- [local development](docs/local-development.md)
- [deployment](docs/deployment.md)
- [Supabase](docs/supabase.md)
- [Render](docs/render.md)
- [Vapi setup](docs/vapi-setup.md)
- [tool sync](docs/tool-sync.md)
- [dataset](docs/dataset.md)
- [import](docs/import.md)
- [demo](docs/demo.md)
- [architecture](docs/architecture.md)
- [troubleshooting](docs/troubleshooting.md)
- [sales intelligence upgrade](docs/sales-intelligence-upgrade.md)
- [production upgrade](docs/production-upgrade.md)
- [test results](docs/test-results.md)

## Demo sign-ins

| Role | Email | Password |
| --- | --- | --- |
| Sales manager | manager@estara-demo.com | `DEMO_PASSWORD`, default `EstaraDemo2026!` (shown on the sign-in page in demo mode) |
| Sales agent | agent@estara-demo.com | the same |
| Administrator | owner@estara-demo.com | `SEED_ADMIN_PASSWORD`, which is private and never published |

## Status

Tested here on 12 December 2026 (details in [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)):

- Backend: 160 tests pass against PostgreSQL 16 with PostGIS and pgvector, including mocked Vapi
  integration tests (several accounts, approvals, sync). Lint passes and the migrations check
  clean.
- Scenario library: 5,500 of 5,500 executable scenarios pass on the full database
  ([docs/SCENARIO_REPORT.md](docs/SCENARIO_REPORT.md)).
- Dataset: 2,900 records stored and validated in the database (12 of 12 checks).
- Evaluation: factual 73/73, decisions 130/130, validator 29/29, tool failures handled 11/11. This
  is a regression baseline written alongside the engine, not an independent benchmark.
- Website and dashboard: type check, lint and build pass. Browser tests: `features.mjs` 16/16 and `smoke.mjs` 16/16 (desktop and phone).

Not live-tested:

- **Live Vapi and voice.** This includes whether the model follows `analyze_buyer_turn`, and Hindi and
  Bengali speech recognition. Use [docs/VAPI_MANUAL_VERIFICATION.md](docs/VAPI_MANUAL_VERIFICATION.md).
- **The deployed Render and Supabase services.** These need your accounts and keys.
  [docs/deployment.md](docs/deployment.md) has the exact steps.
