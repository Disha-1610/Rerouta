what Recovery receives



Recovery needs the whole envelope. Specifically:



risk.urgency, p\_miss, minutes\_until\_boarding\_closes to decide when to act.

uncertainty.confidence\_level to decide how boldly.

facts.connection.station and both train numbers to know where and what to replace.

facts.arriving\_train.expected\_arrival to know when the traveler is free to leave the station.



Recovery runs only when urgency is PREPARE or ACT\_NOW. This is also what saves your API and compute budget.



&#x20;Step 0: Decisions the agent makes



Split these into what code does and what the LLM does.



| # | Decision | Who |

|---|---|---|

| 1 | Should Recovery run at all? (`urgency` is PREPARE or ACT\_NOW) | Code |

| 2 | Is the input complete and valid? | Code |

| 3 | When to act: warn now (PREPARE) or commit now (ACT\_NOW). Uses `minutes\_until\_boarding\_closes` | Code sets the mode, LLM works inside it |

| 4 | How bold to be (`confidence\_level`): commit to one option, or offer 2-3 and let the traveler choose | Code maps it to a rule, LLM follows it |

| 5 | What to replace: which train at `facts.connection.station`, using both train numbers | LLM with tool results |

| 6 | When the traveler is free to leave: `expected\_arrival` plus exit time | Code computes it |

| 7 | Which option type: next train, bus, or cab | LLM ranks candidates that tools return |

| 8 | Is the option reachable in time? | Code |

| 9 | Write the plan in plain words for the traveler | LLM |

| 10 | Is there no good option, so we escalate? | Code checks, LLM explains |



Rule of thumb: anything that is arithmetic, a threshold, or a lookup goes in code. The LLM only does judgment and language: ranking options and explaining. LLMs make arithmetic mistakes on times, so never let the LLM compute the time to leave the station.



I am assuming Recovery has tools that return candidate trains, buses, and cabs. You did not list the tools, so adjust if that is wrong.



\---



&#x20;1. Responsibility (one sentence)



The agent turns a confirmed high-risk connection into a ranked backup plan (what to take instead and when to leave the station); it does not estimate risk, predict delays, book or pay for anything, or change upstream fields.



\---



&#x20;2. How the agent reads the input



Code does not pass the whole envelope. Code builds a small context slice and gives the agent only that. This is context isolation.



Relevant (agent sees it):

\- `risk.urgency`, `risk.p\_miss`, `risk.minutes\_until\_boarding\_closes`: decide \*when\* to act

\- `uncertainty.confidence\_level`: decides \*how boldly\*

\- `facts.connection.station`, both train numbers: decide \*where\* and \*what to replace\*

\- `facts.arriving\_train.expected\_arrival`: decides \*when the traveler is free\*



Noise (code removes it):

\- `risk.risk\_level`: it repeats `p\_miss` and `urgency` in a weaker form

\- `risk.slack\_minutes`: derived from other fields; the agent would re-calculate it and risk disagreeing

\- `risk.reason\_codes`, `risk.stable`: Risk Engine internals. The agent would start "explaining" risk instead of recovering

\- Raw NTES payloads, delay history, unrelated trains: large and distracting



Preserving information across steps:

\- The agent works in steps (read, search, rank, write). Between steps, code carries one compact state object, not the full chat history.

\- Tool results are compressed by code before the agent sees them: top 5 candidates, only `id`, `type`, `departs\_at`, `arrives\_at`, `seats\_available`. Raw responses are dropped.

\- The agent restates the state in its own steps, so it never depends on long history.



Why this matters: less context means fewer tokens, lower cost, and fewer chances for the agent to use a field it should not.



\---



&#x20;3. Checking for missing data



Two layers. Code goes first, and the LLM is only a backup.



Code layer (hard check, before the LLM is called):

\- Required: `urgency`, `p\_miss`, `minutes\_until\_boarding\_closes`, `confidence\_level`, `connection.station`, both train numbers, `expected\_arrival`

\- Types and ranges: `p\_miss` is between 0 and 1, `minutes\_until\_boarding\_closes` is at least 0, `expected\_arrival` is a valid timestamp, train numbers match the format

\- Any required field missing → no LLM call, return `status: "INPUT\_INVALID"` with a `missing\_fields` list



LLM layer (soft check):

\- If the tools return nothing usable, the agent reports `status: "NO\_OPTION"`. It never invents an option.



Special cases (code decides):

\- `confidence\_level` missing → treat as LOW (safest). Do not stop, because a plan is still useful. Add a flag `confidence\_defaulted: true`.

\- `expected\_arrival` missing → stop. Without it we cannot say when the traveler is free, so the plan would be wrong.



\---



&#x20;4. What the agent returns (and what it does not)



Returns (fixed schema):

```json

{

&#x20; "status": "PLAN\_READY | NO\_OPTION | INPUT\_INVALID | ESCALATE",

&#x20; "mode": "PREPARE | COMMIT",

&#x20; "primary\_option": { "type": "train|bus|cab", "id": "...", "departs\_at": "...", "arrives\_at": "..." },

&#x20; "alternatives": \[ /\* max 2, same shape \*/ ],

&#x20; "leave\_station\_at": "...",

&#x20; "confidence\_used": "LOW | MEDIUM | HIGH",

&#x20; "traveler\_message": "short plain-language text",

&#x20; "rationale\_codes": \["NEXT\_TRAIN\_FITS", "..."],

&#x20; "missing\_fields": \[]

}

```



Never returns:

\- Risk scores, `p\_miss`, or any recalculated delay or slack

\- Train numbers, times, or fares that did not come from a tool result

\- Booking, payment, or cancellation actions

\- Any field not in the schema above (code strips them)



Boldness rule (from `confidence\_level`):

\- HIGH → `primary\_option` is committed, with 1 backup

\- MEDIUM → `primary\_option` plus 2 alternatives, with the trade-off stated

\- LOW → no single commitment; give choices and say the situation may change



\---



&#x20;5. Stop and escalation conditions



Stop (normal end):

\- `status = PLAN\_READY` and the output passed validation

\- `urgency` is not PREPARE or ACT\_NOW (code never starts the agent)



Escalate (hand off to traveler or human, with a clear message):

\- No option arrives before it becomes useless (`NO\_OPTION`)

\- `minutes\_until\_boarding\_closes` is less than the fastest possible option's travel time → only cab-type options are valid; if none, escalate

\- The tools fail or time out twice

\- Output fails validation after 1 retry

\- `confidence\_level` is LOW and `urgency` is ACT\_NOW → do not auto-commit; show choices and tell the traveler to decide quickly



Stop on safety:

\- Tool call count reaches the cap (see below) → stop with the best valid result so far, or `ESCALATE`



\---



&#x20;6. Deterministic guardrails (enforced by code, not by the prompt)



A prompt can be ignored. Code cannot. These rules are in code:



1\. Schema validation: The output must match the JSON schema exactly. If it fails, retry once with the validation error. If it fails again, return `INPUT\_INVALID/ESCALATE`.

2\. Foreign field stripping: Any field not in the schema is removed by code before the output goes on.

3\. Grounding check: Every train number, bus ID, and time in the output must exist in the tool results. If not, reject it. This stops hallucinated trains.

4\. Time sanity check: `leave\_station\_at` is computed by code from `expected\_arrival`. Any option that departs before the traveler can reach it is rejected.

5\. Loop limit: Max 4 tool calls and max 3 LLM turns per run. Repeated identical tool calls are blocked, and the run stops.

6\. Budget and timeout: Hard cap on tokens and on total time. If the cap is hit, return the best valid partial result or escalate.

7\. Read-only tools: The agent has no write access to booking or payment tools. This is permissions, not instructions.

8\. Idempotency: Same input envelope plus same `request\_id` gives the same cached result. This prevents duplicate runs from costing money.

9\. Input immutability: Upstream fields (`risk`, `uncertainty`, `facts`) are passed as read-only. If the output contains any of them, code removes them.

10\. Audit log: Store the input slice, tool results, and final output for every run. Without this you cannot debug bad recommendations later.



\---



&#x20;Your example, run through this logic



\- `urgency = ACT\_NOW`, `p\_miss = 0.87`, `minutes\_until\_boarding\_closes = 145` → the gate passes and the mode is COMMIT

\- `slack\_minutes = -50` and `reason\_codes` are removed as noise

\- With 145 minutes available, a next train or a bus is possible, so cab is only a backup. Code can already tell the agent this window is not tight.

\- Boldness depends on `confidence\_level`, which is not in your sample. Per rule 3, if it is missing, code treats it as LOW and flags it.



One design point to check: `stable: true` means the risk estimate is not changing, which is a good reason to commit. You are dropping it from the agent's context, but code could still use it to decide whether to re-run Recovery later. Do you want a re-trigger rule, such as re-running if `p\_miss` changes by more than 0.1?

