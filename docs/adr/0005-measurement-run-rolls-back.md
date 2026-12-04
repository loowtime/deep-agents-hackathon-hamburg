# A Measurement run never commits the Workload

Each Measurement run executes the Workload inside a transaction and rolls that transaction back. The Proposal is committed on the Scratch copy first, so the rollback removes only the Workload's writes. Inserts still pay to maintain indexes, which is what the regression Trap needs. We do not measure autovacuum or bloat, and a cold cache and a warm cache are not different kinds of evidence. The Noise band is the spread across Measurement runs of this one kind.

We rejected committing the writes and cloning a fresh Scratch copy for every run. That would include bloat, and a Trial would be too slow to demo. We rejected flushing the operating-system cache between runs. This sandbox will not do that reliably, and the flush would swamp the timing a Verdict is about. An unchanged Plan fingerprint plus the Noise band already catches an effect that is not really there.

Do not wrap the Proposal and the Workload in one transaction. A schema change that rolls back with the Workload is invisible to the Measurement run.
