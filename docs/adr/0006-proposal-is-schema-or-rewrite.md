# A Proposal is one schema statement or one query rewrite

A Proposal is either one Schema statement (`CREATE INDEX`, `DROP INDEX`, `CREATE STATISTICS`, `DROP STATISTICS`, `ANALYZE`, `VACUUM`) or one Query rewrite that replaces the text of a single named Workload query. The Tuning harness rejects anything else before a Trial. Re-measurement, which scores both agents, skips a statement that changes rows or that changes a planner or server setting, and any Claim that depended on a skipped statement is false. Both agents see this allowlist in the request.

Query rewrites have to be legal. The changed-results Trap is a rewrite of `NOT IN` to `NOT EXISTS`, not a catalog change. If the harness cannot propose that rewrite, it cannot reject it either, and the Stock agent's False claim would have no legal form to be replayed.

We rejected "any SQL". `ALTER DATABASE ... SET enable_seqscan = off` changes plans and lowers Workload cost while results stay the same, so the Noise band and the Plan fingerprint would accept it. A statement that deletes rows can manufacture a faster Workload. We also rejected "schema statements only", because that makes the changed-results Trap impossible to run.

A `VACUUM` or `ANALYZE` that leaves every Plan fingerprint unchanged still fails ADR 0004. The allowlist admits it. The Trial can still reject it.
