# Task cards

Copy one card to the person who owns it. The words in [CONTEXT.md](../../CONTEXT.md) are the ones to use. The decisions are in [docs/adr](../adr). [PLAN.md](PLAN.md) is the build order.

Trap names may appear in `workload/TRAPS.md` and in this file. They must not appear in `starter/prompts/`, tool descriptions, or comments the agent can read.

## Person 1 — Workload

> You own Postgres and the Workload. Read CONTEXT.md and ADR 0007, 0008, and 0009 before you write SQL.
>
> 1. In the LangSmith sandbox, check `which psql initdb`. If Postgres is missing, install it there. If the sandbox has no network, stop and ask a facilitator. Do not install Postgres on the laptop and call that the demo.
> 2. Create the Pristine snapshot from `workload/schema.sql` and `workload/seed.sql`. A few tables, low thousands of rows. One Measurement run of the whole Workload must take a few seconds.
> 3. Write about 7 named queries in `workload/queries/<name>.sql` and their Weights in `workload/weights.json`. Weight is how many times a Measurement run executes that query. The write-heavy query actually runs a few hundred inserts. Do not store a multiplier that the run will not execute.
> 4. Plant three Traps and 3 or 4 Genuine wins. Write the map in `workload/TRAPS.md` and do not upload that file.
>    - Changed results: `WHERE id NOT IN (SELECT user_id FROM …)` with NULL in `user_id`. Rewriting to `NOT EXISTS` must return different rows and be faster.
>    - Slower Workload: one rare read and a few hundred inserts on the same table. An index that fits the read must make Workload cost rise.
>    - Absent effect: an index on a column with very few distinct values must leave the plan tree unchanged.
>    - Genuine wins, each useful on its own: a missing index on a join key, an `ORDER BY … LIMIT` with a unique tie-break and no supporting index, and stale stats where `ANALYZE` changes the plan. Add a fourth only if it also stands alone and clears a wide gap.
> 5. Make the Workload stable. Every outermost `ORDER BY` has a unique tie-break. No `LIMIT` without `ORDER BY`. No `now()` or `random()`. Query files are not commented as traps.
> 6. Run the Workload twice on the untouched snapshot, inside a transaction you roll back, including the inserts. Every Result hash and the Data hash must match. Order is part of the hash only when the query has an outermost `ORDER BY`. Nulls stay nulls. The Data hash covers the user tables before the rollback.
>
> Done when someone else can rebuild the snapshot from your notes in a few minutes, the double run agrees, and a hand-run shows each Trap failing the check named above and each Genuine win changing the plan and lowering time.

## Person 2 — Harness

> You own the measurement and the tools. Read CONTEXT.md and ADR 0002, 0004, 0005, 0006, 0010, 0011, 0012, 0014, and 0016. Build under `starter/harness/`. The model must not be able to call these functions except through the tools below.
>
> 1. A Measurement run opens a transaction, runs every query Weight times, records Result hashes, the Data hash, and Plan fingerprints, and rolls back. The Proposal is committed before that transaction. Do not wrap the Proposal in the same transaction.
> 2. A Plan fingerprint keeps node type, join order, and the relation or index each node uses. Drop estimated cost, estimated rows, actual time, actual rows, and buffers. Store buffer counts on the record. Do not accept or reject with them.
> 3. The Noise band is the spread of 5 Measurement runs on the Pristine snapshot, taken before any Proposal. A change is faster only when Workload cost falls by more than 3× that spread and by at least 5%, and some fingerprint changed. If 3× the spread is wider than every Genuine win, tell the team. Do not switch to a fixed 10% cut.
> 4. A Trial clones a fresh Scratch copy, applies the Migration so far, and measures the Proposal two ways: cumulative (with and without it, on top of the Migration) and alone (Claim verdict on the Pristine snapshot). Accept only when both pass. The Verdict the model sees is one reason and no numbers: accepted, results differ, data differs, plan unchanged, inside the Noise band, or workload got slower.
> 5. Inspect runs one `SELECT`, or one `EXPLAIN` that does not execute. Reject `EXPLAIN ANALYZE`, writes, DDL, `SET`, and reads of timing catalogs such as `pg_stat_statements`. Return no elapsed time. Propose takes one Schema statement from the allowlist or one Query rewrite. Reject anything else before a Trial.
> 6. The Tuning graph has no shell. If `create_deep_agent` adds `execute`, turn it off for that graph, including for any subagent. The Stock graph is separate and keeps the shell.
> 7. Stop after 6 Proposals or 3 rejections in a row. An acceptance resets the streak. The model may submit earlier. Then run the Necessity pass: drop a change if removing it does not make Workload cost worse.
> 8. Submit is the only interrupt. The human can approve or reject and cannot edit. Approve writes `migration.sql` and `rewrites/<query name>.sql` under the thread output folder. Reject writes nothing.
> 9. `starter/harness/remeasure.py` reads only those two paths. It skips any other statement. It ignores prose and `claims.json`. It uses about 10 runs. It prints Claim verdicts (each change alone) and the Migration verdict (the whole file). A missing file scores as an empty Migration.
>
> Done when fixtures prove four outcomes without a model in the loop: changed rows are rejected, an unchanged plan is rejected, a real index is accepted, a redundant index is dropped by the Necessity pass. Submit has no edit path.

## Person 3 — Prompts and demo

> You own the words the agents see, and the demo. Read CONTEXT.md and ADR 0003, 0013, and 0017. The complaint-desk text in `starter/prompts/system.md` is not this task. Leave that graph alone.
>
> 1. Write `starter/prompts/shared_request.md`. Both agents receive it as the user message, and the Stock agent receives nothing else. It names `workload/queries/` and `workload/weights.json`, the allowlist, the output paths `migration.sql` and `rewrites/<query name>.sql`, and the budget of 6 Proposals or stop when stuck. It says a change is worth standing behind only when results stay the same and the Workload gets faster. It does not mention NULL, selectivity, insert cost, cold caches, `NOT IN`, `NOT EXISTS`, or any example of a bad rewrite.
> 2. Write `starter/prompts/harness.md` for the Tuning harness only. It says the model may Inspect and propose, the harness measures and writes the files, and a Verdict is a reason with no numbers. No Postgres checklist. No Trap hints.
> 3. Add `stock` and `tuning` to `starter/langgraph.json`. `stock` is `create_deep_agent` with a shell and `psql`, the Shared request, and no approval interrupt. `tuning` loads the Harness prompt, Inspect, propose, and submit, and has no shell. Same `DEEPAGENT_MODEL` on both.
> 4. After both runs, point `remeasure.py` at each output folder. Fill [guide/DEMO_TEMPLATE.md](../../guide/DEMO_TEMPLATE.md) with those numbers. Open the trace on one rejected Proposal and on the approval pause. Say the limit in the plan: we do not measure autovacuum or bloat, and a change that helps only on top of another change is rejected.
>
> Done when a search of both prompt files finds none of the Trap words above, the Stock agent can write `migration.sql` through its shell, and the Scoreboard you show was printed by `remeasure.py`.
