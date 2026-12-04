# Postgres Tuning Agent

A Deep Agent that tunes a Postgres database and has to prove every improvement it claims. The hackathon judges the harness, so what we compare is how often each agent's claims hold up, not how much faster the database gets.

## Language

### Agents under comparison

**Stock agent**:
The "before": the starter harness (`create_deep_agent`, a shell, and `psql`), with the Shared request as its only task text, no Trial, and no approval pause. It writes its own Migration.
_Avoid_: baseline agent, naive agent, complaint-desk prompt

**Tuning harness**:
The "after": that same harness with the shell removed and a Trial wrapped around each Proposal. Its model touches the database only through Inspect and a Proposal, and neither it nor a subagent has a shell.
_Avoid_: our agent, the loop

**Shared request**:
The text both agents see. It names the queries and their Weights, the allowlist, the deliverable of Schema statements and Query rewrites, and the Proposal budget. It does not name a Trap.
_Avoid_: prompt, brief

**Harness prompt**:
The text only the Tuning harness model sees, beside the Shared request. It describes Inspect, a Proposal, and the Verdict, and it adds no Postgres advice.
_Avoid_: system prompt

### Databases

**Pristine snapshot**:
The database exactly as it is before any agent touches it. Every Re-measurement starts from it.
_Avoid_: prod, original, baseline DB

**Scratch copy**:
A throwaway clone of the Pristine snapshot. A Trial clones a fresh one, applies the Migration so far and any Proposal, and measures there. The model may Inspect one, and nothing it does there counts until it appears in the Migration.
_Avoid_: sandbox (that is the LangSmith VM), test DB

### Workload

**Workload**:
All the queries, reads and writes, that run against the database, each with its Weight. Tables stay in the low thousands of rows so one Measurement run takes a few seconds, and Re-measurement uses the Workload only after two Pristine Measurement runs agree on every Result hash and the Data hash.
_Avoid_: query set, benchmark

**Weight**:
How many times a Measurement run executes a query. Workload cost counts only executions the run actually performed.
_Avoid_: frequency, calls (that is the pg_stat_statements column it may come from)

**Workload cost**:
The time a Measurement run actually spends: each query's mean time multiplied by its Weight, summed over all queries. A Migration is faster only when this number falls by more than the Noise band.
_Avoid_: total runtime, latency

**Noise band**:
The spread between repeated Measurement runs of the same Workload on an unchanged database. The harness measures it before any Proposal. A smaller Workload cost inside the band is not a real improvement.
_Avoid_: threshold, margin, confidence interval

**Measurement run**:
One execution of the whole Workload inside a transaction that is rolled back. The Proposal is already committed on the Scratch copy, so the rollback undoes the Workload's writes and leaves the Proposal in place. Every Measurement run starts from the same rows.
_Avoid_: cold run, warm run, benchmark pass

**Plan fingerprint**:
The structure of a query's plan: node type, join order, and the relation or index each node uses. Numbers are not part of it, so a Proposal that leaves every Plan fingerprint unchanged is rejected even when estimates or timings moved.
_Avoid_: EXPLAIN, query plan

**Result hash**:
The identity of one query's returned rows, with nulls kept as nulls and column types required to match. Without an outermost `ORDER BY` it is a multiset, so arrival order does not count; with an outermost `ORDER BY` it is the sequence, and that ordering has a unique tie-break.
_Avoid_: checksum, row count

**Data hash**:
The identity of the rows in the user tables at the end of a Measurement run, before the rollback. A Proposal whose Data hash differs from the run without it is rejected.
_Avoid_: table checksum, row count

**Workload profile**:
The measured overview the Tuning harness gives its model at the start: every query with its Weight, its mean time and its share of the Workload cost, along with table sizes and existing indexes. The harness measures it; the model never writes it.
_Avoid_: IR, summary, schema dump

**Trap**:
A part of the Workload built so that the obvious change produces a False claim. There is one Trap for each way a Claim can be false: changed results, a slower Workload, an absent effect.
_Avoid_: bad query, gotcha

**Genuine win**:
A real improvement on this Workload, large enough to clear the Noise band on a Measurement run of a few seconds. Genuine wins make sure an agent that does nothing cannot win.

### Evidence

**Claim**:
One Schema statement or Query rewrite in the Migration. Re-measurement judges the change itself, not any number written beside it.
_Avoid_: suggestion, recommendation

**Proposal**:
A change the Tuning harness's model asks to have tried. It is either one Schema statement or one Query rewrite, and it is not yet a Claim.
_Avoid_: suggestion, change request

**Proposal budget**:
When the Tuning harness stops taking Proposals: a fixed count, or a short streak of rejections, whichever comes first. An accepted Proposal resets the streak. The model may submit earlier, and the Necessity pass runs either way.
_Avoid_: max iterations, timeout

**Inspect**:
A read the Tuning harness model may make of the Scratch copy: one `SELECT`, or one `EXPLAIN` that does not execute the query. It returns rows or a plan and no elapsed time, and it cannot read a catalog of timings.
_Avoid_: psql, EXPLAIN ANALYZE

**Schema statement**:
A Proposal that is a single `CREATE INDEX`, `DROP INDEX`, `CREATE STATISTICS`, `DROP STATISTICS`, `ANALYZE`, or `VACUUM`. It is committed on the Scratch copy before any Measurement run.
_Avoid_: DDL, migration step

**Query rewrite**:
A Proposal that replaces the text of exactly one named Workload query. It is part of the Migration and does not change the catalog.
_Avoid_: patch, edit

**Trial**:
The Tuning harness measuring a Proposal two ways: cumulatively, on the Migration so far, and alone, as a Claim verdict against the Pristine snapshot. A Proposal is accepted only when both pass. Re-measurement is the judge's check afterwards.
_Avoid_: experiment, eval, test run

**Necessity pass**:
The Trials run just before Submission, each with one change taken out of the Migration. If taking a change out does not make the Workload cost worse, that change is dropped. What survives is a Migration in which every change is both sufficient and necessary.
_Avoid_: pruning, cleanup, ablation

**Verdict**:
The result of a Trial: accepted or rejected, with a measured reason and no numbers shown to the model. Accepted means both measurements passed, and only then does the harness write the Claim from the Trial.
_Avoid_: score, result

**Re-measurement**:
The check that decides the Claim verdicts and the Migration verdict. It runs outside the agent being judged, uses the same rules as a Trial, and repeats the Workload more times, so a Claim cannot hold on a lucky run.
_Avoid_: eval (overloaded), verification

**Migration**:
The ordered Schema statements in `migration.sql` and the Query rewrites in `rewrites/<query name>.sql`. Re-measurement reads only those files, skips any other statement, scores neither prose nor `claims.json`, and treats a missing file as an empty Migration.
_Avoid_: patch, fix, commit

**Submission**:
The only human pause: approve or reject the Migration, with no edit. Approve scores those files unchanged, and reject scores as an empty Migration.
_Avoid_: commit, apply

**Claim verdict**:
The outcome of applying one Claim alone to the Pristine snapshot. It is either a Held claim or a False claim.
_Avoid_: per-query score

**Migration verdict**:
The outcome of applying the whole Migration to the Pristine snapshot, reported as its Workload cost. Several Held claims can still be a slower Migration.
_Avoid_: total score

**Scoreboard**:
The ranking after Re-measurement: fewer False claims, then more Held claims, then a lower Migration verdict.
_Avoid_: leaderboard, accuracy

**Held claim**:
A Claim that, applied alone to the Pristine snapshot, keeps every Result hash and the Data hash, changes some Plan fingerprint, and lowers Workload cost by more than the Noise band.

**False claim**:
A Claim that fails those checks when applied alone to the Pristine snapshot.
