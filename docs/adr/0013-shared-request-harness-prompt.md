# The shared request states the task; the harness prompt states only the tools

Both agents see one Shared request. It names the queries and their Weights, limits the deliverable to the allowlist of Schema statements and to Query rewrites keyed by query name, says a change is worth standing behind only when results stay the same and the Workload gets faster, and states the Proposal budget. It does not mention nulls, selectivity, insert cost, cold caches, or an example of a bad rewrite.

The Harness prompt adds the tool mechanics only. The model may Inspect and propose. The harness measures, writes the Migration, and returns a Verdict reason with no numbers. It does not add a Postgres checklist. The no-shell rule from ADR 0011 covers any subagent. The Stock agent keeps the starter prompt, the Shared request, and raw `psql`. It is not given Inspect, propose, or the trial code.

We rejected putting the success condition only in the Harness prompt. The Stock agent would then be scored on a task it was never given. We rejected adding trap hints to either text. That is ADR 0003, and a system prompt is the easiest place to break it.
