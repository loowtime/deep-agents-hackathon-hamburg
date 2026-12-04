# Faster means beyond the measured noise, and only if the plan changed

A Trial calls a Proposal faster only when Workload cost falls by more than the Noise band and by at least a small floor, and only when some Plan fingerprint changed. The harness measures the Noise band on the Pristine snapshot before any Proposal, from several repeated runs of the whole Workload. The starting rule is three times that spread, and at least 5%. Re-measurement uses the same rule with about twice as many runs. Pages read (`EXPLAIN (ANALYZE, BUFFERS)`) are stored on the Verdict and never accept or reject anything.

We rejected a fixed "10% faster" cut. On the shared sandbox a short query moves more than that between runs, so the same Claim would hold in one demo and fail in the next. We also rejected making buffer counts the deciding metric. They are stable, but they miss CPU-bound changes and they are a worse sentence for a judge than "the harness knows how noisy its own clock is."

If the first live measurement makes three times the spread larger than any Genuine win, change the multiplier. Do not go back to a fixed percentage, and do not let an unchanged plan through on a good timing.
