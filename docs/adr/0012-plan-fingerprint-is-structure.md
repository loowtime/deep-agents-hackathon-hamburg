# A Plan fingerprint is structure, and every number is left out

A Plan fingerprint is the plan tree's node types, join order, and the relation or index each node uses. Estimated cost, estimated rows, actual time, actual rows, and buffers are not in it. Two plans with the same structure are the same fingerprint. A Proposal that changes no fingerprint is rejected even if the timings look better. That is the absent-effect check, and it does not use the clock.

We rejected hashing the whole `EXPLAIN` output. Costs and times move between identical plans, so the absent-effect Trap would pass or fail at random. We rejected node-type names alone. A switch from one index to another on the same table would look like no change. An `ANALYZE` or a Query rewrite that only moves estimates, and not the tree, still loses under ADR 0004.
