# Scenario library: execution report

Generated 2026-12-11 20:05 UTC from the stored results of run
`6098bb39-06bc-4e68-80c3-a781b2f3b1e7` (5500 scenarios, 549 s). Re-create with
`cd backend && python ../scripts/run_scenarios.py` (see SETUP_GUIDE.md, section 7).

| Measure | Count |
|---|---|
| Scenarios in the library | 5500 (targets total 5500) |
| Unique decision signatures (active) | 5500 |
| Duplicate scenarios (same situation and expected result) | 0 |
| Utterances reused in a different situation | 3675 |
| Executable (an automated test exists) | 5500 |
| Tested in the last run | 5500 |
| Passing | 5500 |
| Failing (fail or error) | 0 |
| Skipped (data not loaded) | 0 |

A duplicate is a scenario with the same situation and the same expected decision as another
one, whatever its wording. Reusing an utterance in a different situation (the same words with
and without a shortlist, from a verified and an unverified caller) is not duplication: the
decision differs.

## Coverage by category

| Category | Target | Scenarios | Pass | Fail | Skipped | Untested |
|---|---|---|---|---|---|---|
| ambiguous_unexpected | 300 | 300 | 300 | 0 | 0 | 0 |
| budget_qualification | 400 | 400 | 400 | 0 | 0 | 0 |
| buyer_discovery | 450 | 450 | 450 | 0 | 0 | 0 |
| buyer_readiness | 350 | 350 | 350 | 0 | 0 | 0 |
| errors_recovery | 200 | 200 | 200 | 0 | 0 | 0 |
| follow_up_returning | 250 | 250 | 250 | 0 | 0 | 0 |
| gps_location | 450 | 450 | 450 | 0 | 0 | 0 |
| intent_recognition | 400 | 400 | 400 | 0 | 0 | 0 |
| knowledge_documentation | 250 | 250 | 250 | 0 | 0 | 0 |
| negotiation | 350 | 350 | 350 | 0 | 0 | 0 |
| objection_handling | 650 | 650 | 650 | 0 | 0 | 0 |
| property_comparison | 300 | 300 | 300 | 0 | 0 | 0 |
| property_matching | 400 | 400 | 400 | 0 | 0 | 0 |
| property_search | 450 | 450 | 450 | 0 | 0 | 0 |
| site_visit_conversion | 300 | 300 | 300 | 0 | 0 | 0 |

## Failing scenarios (first 60)

| Code | Category | Utterance | Problems |
|---|---|---|---|
| none | | | |

## What a pass means

Each scenario runs through the real gateway path (`gateway.run_tool`), the engine and the
database, inside a savepoint that is rolled back. Checks use independent oracles where they
exist: SQL over the property table (search and must-have matching), straight-line distance
over the places table (GPS), the specification's scoring arithmetic (readiness), the answer
validator over database evidence (no unsupported facts), and the knowledge documents' own
sections and key facts (RAG). The language model (Tara) is not part of these tests: they prove
the backend's decisions and evidence, not how Tara phrases them on a live call.
