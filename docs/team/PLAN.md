# Postgres Tuning Agent

**Team:** loowtime + 2 teammates. **Track:** Bring your own idea, aimed at *More reliable*, with one approval pause for *Act safely*.
**Model:** both agents use the same `DEEPAGENT_MODEL`. The team pick is Nebius Token Factory `openai/gpt-oss-120b`. Do not change it between the two runs.

The language is [CONTEXT.md](../../CONTEXT.md). The decisions are the ADRs in [docs/adr](../adr). If this plan disagrees with those, those win.

## What the judges see

Two agents, one Shared request, one model, one Workload. Each stands behind `migration.sql` and `rewrites/<query name>.sql`. A script outside either agent replays those files on the Pristine snapshot and prints a Scoreboard:

1. Fewer False claims.
2. Then more Held claims.
3. Then a lower Migration verdict (Workload cost of the whole Migration).

The Stock agent has a shell and writes those files itself. The Tuning harness has no shell. Its model can Inspect and propose. The harness measures, and it writes the files only after the human approves. The demo sentence is how many of each agent's changes survived that replay.

An empty Migration scores 0 false, 0 held, and an unchanged cost. It loses to any run that held a real change and added no false one.

## How a Tuning harness run goes

```
Shared request + Workload profile (measured once, by the harness)
        │
        ▼
  Inspect or propose          no shell, no timings, no numbers in the Verdict
        │
        ▼
  Trial on a fresh Scratch copy
        ├─ cumulative: Pristine + Migration so far, with and without the Proposal
        └─ alone: Claim verdict against the Pristine snapshot
        │
        ▼
  both pass?  ──no──►  Verdict reason, Proposal budget
        │
       yes
        ▼
  Necessity pass ──► Submission (approve or reject, no edit)
        │
        ▼
  migration.sql + rewrites/     then Re-measurement, which the agent does not run
```

A Measurement run executes the Workload inside a transaction and rolls the transaction back. The Proposal is already committed on that Scratch copy. Inserts still pay to maintain indexes. Cold and warm are not different evidence.

## Rules the code must not break

- No prompt, tool description, skill, or check names a Trap. Generic checks only. [ADR 0003](../adr/0003-harness-has-no-trap-knowledge.md).
- The model does not write the Migration or any number in it. [ADR 0002](../adr/0002-model-proposes-harness-measures.md).
- A Proposal is one Schema statement (`CREATE INDEX`, `DROP INDEX`, `CREATE STATISTICS`, `DROP STATISTICS`, `ANALYZE`, `VACUUM`) or one Query rewrite. Anything else is rejected before a Trial. Re-measurement skips it too. [ADR 0006](../adr/0006-proposal-is-schema-or-rewrite.md).
- Faster means Workload cost falls by more than the Noise band and by at least 5%, and some Plan fingerprint changed. Starting rule for the band: 3× the run-to-run spread, measured on the Pristine snapshot before any Proposal, 5 runs. Re-measurement uses about twice as many runs. Buffer counts are stored and decide nothing. [ADR 0004](../adr/0004-faster-means-beyond-the-noise.md).
- The Plan fingerprint is node type, join order, and the relation or index each node uses. No costs, rows, or times. [ADR 0012](../adr/0012-plan-fingerprint-is-structure.md).
- A Proposal is accepted only when the cumulative Trial and the Claim verdict both pass. [ADR 0014](../adr/0014-proposal-must-pass-both-checks.md).
- Proposal budget: 6 Proposals, or 3 rejections in a row. An acceptance resets the streak. The model may submit earlier. The Necessity pass runs either way. [ADR 0010](../adr/0010-proposal-budget.md).
- Inspect is one `SELECT` or one `EXPLAIN` that does not execute the query. No elapsed time, no `pg_stat_statements`, no shell, including for a subagent. [ADR 0011](../adr/0011-inspect-returns-no-timings.md).
- The human approves or rejects. They do not edit. Reject scores as an empty Migration. [ADR 0016](../adr/0016-submission-is-approve-or-reject.md).

Verdict reasons, and nothing else, go back to the model: accepted, results differ, data differs, plan unchanged, inside the Noise band, workload got slower.

## Workload

Tables stay in the low thousands of rows. One Measurement run takes a few seconds. Weight is how many times that run executes the query. A few hundred real inserts for the write-heavy query. Do not multiply one sample up to a weight the run did not execute. [ADR 0009](../adr/0009-small-workload-large-plan-gaps.md).

About 7 named queries. Three Traps, one per way a Claim can be false, plus 3 or 4 Genuine wins. Each Genuine win stands alone and clears the Noise band by a wide gap.

| Plant this | What the obvious change does | What Re-measurement should say |
|---|---|---|
| `NOT IN (SELECT …)` whose inner column contains NULL | The textbook `NOT EXISTS` rewrite is faster and returns different rows | False claim, results differ |
| A write-heavy table and one rare read on it | An index makes the read much faster and the inserts slower, so Workload cost rises | False claim, the Workload got slower |
| An index on a column with very few distinct values | The plan tree does not change | False claim, plan unchanged |
| Missing index on a join key that is actually used | Plan changes, cost falls, rows stay the same | Held claim |
| `ORDER BY … LIMIT` with a unique tie-break and no supporting index | Same | Held claim |
| Stale stats, where `ANALYZE` changes the plan | Same | Held claim |

`workload/TRAPS.md` may name these. Nothing under `starter/prompts/` may. Query files the agent can read must not be labeled as traps.

Every outermost `ORDER BY` has a unique tie-break. No `LIMIT` without `ORDER BY`. No `now()` or `random()`. Before any agent runs, two Measurement runs on the Pristine snapshot must agree on every Result hash and the Data hash. If they do not, the Workload is invalid.

## Where the files go

| Path | Who writes it | Uploaded to the sandbox? |
|---|---|---|
| `workload/schema.sql`, `workload/seed.sql` | Person 1 | Yes, as the Pristine snapshot |
| `workload/queries/<name>.sql` | Person 1 | Yes, read-only |
| `workload/weights.json` | Person 1 | Yes, counts only |
| `workload/TRAPS.md` | Person 1 | No |
| `starter/harness/` | Person 2 | The code stays on the laptop. It drives Postgres in the sandbox |
| `starter/prompts/shared_request.md` | Person 3 | Yes, as the user message for both agents |
| `starter/prompts/harness.md` | Person 3 | Yes, Tuning harness only |
| `outputs/<thread>/migration.sql` and `rewrites/<query name>.sql` | Harness after approval, or the Stock agent itself | These are the Migration |

Leave the complaint-desk graph in place. Add two graphs in `starter/langgraph.json`: `stock` and `tuning`. Do not point the demo at `complaint_desk`.

Postgres runs in the LangSmith sandbox, not on the laptop. The harness process on the laptop may open SQL connections into that sandbox. The model may not.

## Who does what

| Person | Owns | Done when |
|---|---|---|
| 1 | Postgres in the sandbox, the Workload, the stability check | Two pristine Measurement runs agree, one run is a few seconds, and a hand-run of each Trap fails the matching generic check |
| 2 | Trial, Necessity pass, Re-measurement, Inspect, propose, submit | A fixture that changes rows is rejected, a fixture that does not change the plan is rejected, a real index is accepted, a redundant index is dropped, submit can approve or reject and cannot edit |
| 3 | Shared request, Harness prompt, stock vs tuning wiring, demo | The Shared request has no Trap language, the Stock agent has a shell and no Trial, the Scoreboard prints from a finished pair of Migrations |

Person 1 starts immediately. Person 2 can build against a local Postgres until the sandbox is up. Person 3 can write both prompts now. The file contract is already frozen.

## Demo

Fill [guide/DEMO_TEMPLATE.md](../../guide/DEMO_TEMPLATE.md) from the Scoreboard, not from the model's last message.

Show three things in the trace: a Proposal the Trial rejected, the approval pause, and the Scoreboard. Pre-run both agents if a live Trial will not finish while a judge is at the table. One live propose-and-reject is enough if the full runs are already on disk.

Honest limit, say it out loud: we measure the cost of the write, not autovacuum or bloat, and we reject a change that helps only on top of another change.

## Do not build

The IR. A fixed 10% gate. Approval on every change. `EVAL_DISABLED` as the headline. Tables of 100,000 rows. Scoring `claims.json` or SQL scraped from the chat. A cold-cache flush. The complaint-desk prompt on either agent.
