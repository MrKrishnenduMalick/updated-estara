# Conversation engine

ESTARA splits each conversation turn into two jobs:

- **The language model (Vapi's) handles the conversation.** It listens, phrases and keeps the tone natural.
- **ESTARA's backend makes the business decisions.** It decides what the buyer means, which property they mean, what is true about it, whether it fits, and what happens next.

Tara (Vapi's model) is the only conversational brain. Once per buyer turn she calls one tool,
`analyze_buyer_turn`. It returns analysis: what the buyer meant, the facts and evidence, what
was resolved, what is missing and why, and the limits she must respect. It returns **no lines to
read and no next question**: Tara decides what to say, what to ask and how to lead the
conversation. (Release 2's `consult_buyer` returned `say` and `next_question`, which made the
backend a second brain; release 3 removed that.) The engine is plain Python: no language model,
no randomness, so the same words and records always give the same decision and can be tested.

```
buyer speech -> Vapi transcriber -> Tara (Vapi model) -> analyze_buyer_turn(message, property_id?)
   -> language -> understand -> buyer context -> decide (tools, rules, memory, RAG, GPS) -> validate
   <- { outcome, understood, buyer_context, facts, matches, missing_information, constraints, ... }
Tara chooses her own words and question from that analysis, in `reply_language`
end of call -> transcript audit against the evidence the call actually received
```

The engine lives in `backend/app/engine/`.

| File | Job |
| --- | --- |
| `language.py` | Detects English, Hindi (Devanagari), Hinglish, Bengali and romanised Bengali, including mixed script. Converts digits and number words (डेढ़ = 1.5, আড়াই = 2.5) and glosses common phrases to English for the rules. |
| `understand.py` | Extracts facts: budget shape (minimum, preferred, maximum, flexibility, down payment, charges included), bedrooms, locations, workplace, features (lift, quiet area, parking), requirements and must-markers, corrections, rejections and property references. Classifies intents in priority order. |
| `buyer_context.py` | Builds the structured buyer-context object (section 4.1): identity, purpose, location, important places, budget, type, bedrooms, requirements and must-haves, assumptions kept apart from statements, timeline, shortlist, preferred and rejected properties, objections, corrections with their history, site visit, lead score, last interaction and next action. |
| `context.py` | Per-call state (`calls.state`): shortlist, active property, questions asked. Resolves "the second one", "the first and third", "that project", names and "it"; asks when a reference is ambiguous or out of range. |
| `validate.py` | Removes any fact in the analysis that the evidence of this turn does not support. |
| `consultant.py` | The decision flow and the `analyze_buyer_turn` result. |

## What `analyze_buyer_turn` returns

| Field | Meaning |
| --- | --- |
| `outcome` | What the engine found, e.g. `matches_found`, `no_property_meets_requirements`, `requirements_incomplete`, `cheaper_alternatives`, `comparison`, `property_facts`, `verified_answer`, `sources_disagree`, `no_verified_answer`, `visit_slots_available`, `stretch_ceiling_unknown`, `objection_evidence`, `out_of_scope`. |
| `understood`, `reply_language` | The facts and intents read from this turn, and the language to answer in. |
| `buyer_context` | The structured context above, compacted to what is known. |
| `facts` | Validated statements Tara may use (in her own words). |
| `matches`, `properties`, `property`, `comparison`, `nearby`, `slots`, `knowledge` | Structured data: each match with `within_budget`, `satisfied`, `not_satisfied`, `trade_offs`, `needs_confirmation`. |
| `resolved` / `ambiguous_between` | Which property a reference was taken to mean, and how; or the candidates when it is unclear. |
| `missing_information` | What is still unknown and why it matters, so Tara can choose one natural question. |
| `confirm_assumption` | An inference (e.g. "family suggests near a school") to confirm before using it. |
| `constraints` | Limits she must respect: the budget ceiling, demo-data disclosure, "the visit is not confirmed". |
| `decision_trail` | The steps behind the decision; stored on the call and shown on the call page. |
| `removed_unsupported_claims` | Present only when the validator removed something. |

## Decisions the engine owns

- **Budgets.** A maximum, fixed or preferred budget is never exceeded. A flexible budget stretches only by the stated percentage (10% if none was given), and ESTARA says when it does. "You said it was 90 lakh" is a claim about a price, not a new budget. The engine checks that claim against the record.
- **Must-haves.** A must-have is a hard filter. A must-marker ("must", "only", "zaroori", "lagbei") applies only to the requirement it qualifies. An inferred requirement ("it's for my family" suggests near a school or hospital) is confirmed before it is used:
  - "yes, it's a must" makes it mandatory.
  - "yes, but not a must" makes it strong.
  - "no" makes it flexible.
- **No match.** ESTARA says so honestly. It works out what one change to a flexible preference would find, flexible preferences first, and asks the buyer about that change. It never quietly relaxes a must-have.
- **Repetition.** "Other options" excludes the properties already shown, and the same list is not recommended twice. Rejected properties are recorded and never offered again.
- **Corrections.** "Earlier you said…" makes ESTARA look the fact up again and say plainly whether the earlier answer was wrong.
- **Site visits.** Statuses are requested, available, booked, team-confirmed, cancelled and failed. In demo mode slots are synthetic and bookings are labelled demo bookings; a visit is never described as confirmed unless staff confirmed it.
- **Handoff.** A request for a person, a complaint or a legal question leads to a transfer, or to a callback in demo mode or when transfer is off.
- **Objections.** These use the sales-intelligence library. A price objection ("the first one is expensive, anything cheaper?") returns cheaper homes that keep the context, every must-have and the bedroom count.
- **Flexible budgets.** "I can stretch a little" records flexibility without a ceiling: matches stay within the stated budget, dearer options are only counted, and the ceiling is listed as missing information. Nothing above the stated figure is presented until the buyer names how far they can go.
- **Preferred areas.** "Preferably New Town" ranks New Town first; a match elsewhere lists "in New Town" under `not_satisfied` so the trade-off is stated, never hidden.

## Memory and identity

Buyer memory persists across calls (requirements with priority mandatory, strong, flexible or exploratory, and source explicit or inferred; change history; rejected properties; language). The previous call's shortlist and language are carried over **only** for a lead whose identity was verified: caller ID, or phone number plus a matching name on a web call. An unverified caller is treated as new, and nothing about another buyer is revealed.

## The answer validator

`validate()` breaks each fact into claims and checks each one against the evidence the engine actually gathered on this turn. That evidence is the property records it read, verified knowledge, FAQ answers, the buyer's own stated figures, slot labels and the visit status.

| Claim | Checked against |
| --- | --- |
| Money (₹, lakh, crore, L, Cr, M, k; about 0.6% tolerance for rounding) | Prices and figures in the evidence |
| Plain numbers (exact match) and dates | Evidence numbers and dates |
| "Available" or "sold" | The property's status |
| Ready to move or under construction, and possession | The property record |
| Fits the budget | The strict budget ceiling |
| "Meets your requirement" | Mandatory compliance for that property |
| Cheaper, costlier or bigger | Both properties' records |
| Offers and discounts | Verified evidence only. Negated sentences ("there is no offer") pass. |
| Urgency, scarcity and guaranteed returns | Always removed |
| "Visit confirmed" | The visit's real status |

A fact that fails is removed from `facts`. If nothing safe is left, the outcome says there is no confirmed answer. ESTARA does not claim this removes every hallucination:

- Tara can still say something that is not in the analysis, because spoken output cannot be intercepted.
- The prompt therefore forbids adding facts, and the **post-call audit** runs the same validator over the transcript's assistant lines. It uses the evidence that call actually received: the tool results, the linked and shortlisted properties and the visit status.
- Unsupported statements appear on the call page under **Fact check** and raise an `unsupported_claim` notification.
- Both checks are rule-based. They catch the claim types in the table above, not every possible wrong sentence.

## Languages

- **Supported forms.** English, Hindi, Hinglish, Bengali and romanised Bengali. Detection works on the transcribed text.
- **Not covered by the tests.** Whether Vapi's transcriber produces good Hindi or Bengali text, and whether the voice speaks them well, depends on the assistant's transcriber and voice settings. Neither was tested here (see [VAPI_MANUAL_VERIFICATION.md](VAPI_MANUAL_VERIFICATION.md)).

## Tests

- `tests/test_engine.py`: unit tests for the engine.
- `tests/test_geo_and_context.py`: the section 17 eight-turn context conversation, budget expressions, the workplace example, and a check that the analysis contains no script fields.
- The scenario library (5,500 executable scenarios, [SCENARIO_REPORT.md](SCENARIO_REPORT.md)).
- `tests/test_evaluation.py`: the evaluation dataset `backend/evals/estara_eval.json`. It has 23 conversations, 74 turns and 29 validator cases, and injects 11 tool failures. Run `python scripts/run_evaluation.py` to regenerate [EVALUATION_REPORT.md](EVALUATION_REPORT.md).
- Add a case whenever a real call goes wrong.
