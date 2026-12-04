# The Migration is two paths, and prose is not scored

The Migration is the ordered Schema statements in `migration.sql` and the Query rewrites in `rewrites/<query name>.sql`, both in the output folder. The Shared request names those paths. Re-measurement reads those files and nothing else. It skips a statement that changes rows or a planner or server setting, as ADR 0006 already says. It does not read the model's final message, and it does not read `claims.json`. A missing file is an empty Migration: 0 False claims, 0 Held claims, unchanged Workload cost. The Tuning harness writes those same paths from accepted Trials.

We rejected scraping SQL out of the final message. That would mean the scorer chooses which of the Stock agent's ideas count. We rejected trusting `claims.json`. ADR 0008 judges the change, not the numbers written beside it. Either agent may still write `claims.json` for a human to read.
