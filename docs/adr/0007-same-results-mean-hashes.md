# Same results means a Result hash and a Data hash

A Trial rejects a Proposal when any Result hash or the Data hash differs from the Measurement run without that Proposal. A Result hash is the multiset of rows when the query has no outermost `ORDER BY`, and the sequence when it does. Column types must match, and nulls stay nulls. The Workload gives every outermost `ORDER BY` a unique tie-break. Before any Proposal, two Measurement runs on the Pristine snapshot must agree on every Result hash and the Data hash. If they do not, the Workload is invalid and the run stops.

We rejected hashing rows in arrival order. A new index changes that order, so every Genuine win would look like a changed result. We rejected ignoring order on every query. A top-N query could then keep the same rows in the wrong order and still pass. We rejected comparing row counts. A rewrite can return the same count and different rows.

The Data hash covers a write that returns nothing. It is taken inside the Measurement run's transaction, before the rollback.
