# The Tuning harness model has Inspect and propose, and no shell

The model touches the database only through Inspect and a Proposal. Inspect runs one `SELECT`, or one `EXPLAIN` that does not execute the query. It returns rows or plan text and no elapsed time. `EXPLAIN ANALYZE`, writes, DDL, `SET`, and catalogs of timings such as `pg_stat_statements` never run. The model has no shell, so it cannot reach `psql` behind the tool. The Stock agent keeps raw `psql` and the same request. Trials still clone a fresh Scratch copy from the Pristine snapshot plus the Migration so far.

We rejected giving our model the Stock agent's shell. A private `EXPLAIN ANALYZE` is a second clock, and the model will argue with a Verdict that deliberately has no numbers. We rejected allowing `EXPLAIN` and then stripping the timing lines. The statement still executes, and on a write it changes rows. The no-shell rule is the same decision: an Inspect tool with `execute` left on is the shell again.
