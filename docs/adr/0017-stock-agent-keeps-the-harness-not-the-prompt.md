# The Stock agent keeps the starter harness, not the complaint-desk prompt

The Stock agent is the starter harness: `create_deep_agent`, a shell, and `psql`. It has no Trial, no Inspect, no Proposal tool, and no approval pause. Its only task text is the Shared request, and it writes `migration.sql` and `rewrites/` itself. The complaint-desk system prompt is not part of the comparison. The Tuning harness is that same harness with the shell removed and a Trial wrapped around each Proposal.

This withdraws the sentence in ADR 0013 that says the Stock agent keeps the starter prompt. That prompt tells the model to triage bank complaints. Left in place, it fights the Shared request, the Stock agent submits an empty Migration, and the Scoreboard credits us for a different task.

We rejected a literally unchanged `prompts/system.md`. "Unchanged" means the harness the starter ships, pointed at this Workload. Both agents are asked to tune the database. Only the harness differs.
