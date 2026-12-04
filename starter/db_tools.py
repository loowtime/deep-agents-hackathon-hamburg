"""LangChain tools that give the agent its database: a thin text layer over db.py.

Building blocks
- Nine `@tool` functions: approve the run, read the schema, read the workload, read sample rows,
  measure a query, try a change in a sandbox that always rolls back, plan the accepted indexes,
  commit the plan, and list the decisions so far. Their docstrings are the agent's instructions.
- Every grant, trial, plan and commit is recorded in the agent's own state (`TuningState.decisions`,
  see decisions.py). The human approves the run once, up front, through `db_begin`. Code triages each
  trial into a verdict. A trial that speeds its query but slows another is rejected. db_plan only
  plans indexes that an `accept` trial covers and measures them all together on every trialed query;
  db_commit_plan commits that plan, then re-measures. It does not ask again.
- `EVAL_DISABLED=1` is the deliberately broken harness: every measured trial and plan is accepted
  without triage and nothing is re-measured after a commit. verify_decisions.py catches it.
- Each tool returns compact text. A rejected or failed statement comes back as `ERROR: <message>`
  (not an exception), so the agent reads it and tries again.

Wire it into the agent (graph.py / agent.py / tuner.py):

    from db_tools import DB_TOOLS, GRANT_TEXT, TuningState, needs_grant
    create_deep_agent(..., tools=DB_TOOLS, state_schema=TuningState,
                      interrupt_on={"db_begin": {"allowed_decisions": ["approve", "reject"],
                                                 "description": GRANT_TEXT, "when": needs_grant}})

Needs DATABASE_URL (starter/.env). The SQL safety checks live in db.py.
"""
from __future__ import annotations

import operator
import os
from functools import wraps
from typing import Annotated

import psycopg
from deepagents.graph import DeepAgentState
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import ToolMessage
from langgraph.types import Command
from pglast.stream import RawStream

import db
import decisions
from decisions import Verdict, ms

EVAL_DISABLED = os.environ.get("EVAL_DISABLED") == "1"

GRANT_TEXT = (
    "Approve this tuning run once. The agent will trial indexes, which roll back, "
    "and may commit one accepted plan. You will not be asked again."
)


def needs_grant(request) -> bool:
    """Interrupt db_begin only while this run has no grant. Stable across resume: the grant is recorded after approval."""
    return not decisions.granted(request.state.get("decisions", []))


class TuningState(DeepAgentState):
    decisions: Annotated[list[dict], operator.add]


def _canonical(sql: str) -> str:
    return RawStream()(db._guard(sql, "change"))


def _record(runtime: ToolRuntime, event: dict, text: str) -> Command:
    return Command(update={
        "decisions": [event],
        "messages": [ToolMessage(text, tool_call_id=runtime.tool_call_id)],
    })


def _numbers(baseline: db.Measurement, candidate: db.Measurement, same_results: bool | None,
             result_rows: int | None = None, others: tuple[db.Other, ...] = ()) -> decisions.Numbers:
    return {
        "baseline_ms": baseline.median_ms, "baseline_min_ms": baseline.min_ms, "baseline_max_ms": baseline.max_ms,
        "candidate_ms": candidate.median_ms, "candidate_min_ms": candidate.min_ms,
        "candidate_max_ms": candidate.max_ms, "same_results": same_results, "result_rows": result_rows,
        "regressions": [{"query": o.query, "before_ms": o.before.median_ms, "before_min_ms": o.before.min_ms,
                         "before_max_ms": o.before.max_ms, "after_ms": o.after.median_ms,
                         "after_min_ms": o.after.min_ms, "after_max_ms": o.after.max_ms} for o in others],
    }


def _text_or_error(fn):
    """Turn the failures the agent can fix into `ERROR: ...` text."""
    @wraps(fn)
    def wrapper(*args, **kwargs) -> str:
        try:
            return fn(*args, **kwargs)
        except (db.UnsafeSQL, db.TrialInconclusive, psycopg.Error) as exc:
            return f"ERROR: {str(exc).strip() or type(exc).__name__}"
    return wrapper


def _measurement(m: db.Measurement) -> str:
    return (
        f"median {ms(m.median_ms)} ms (min {ms(m.min_ms)}, max {ms(m.max_ms)}, {m.runs} runs), "
        f"cost {m.total_cost:.1f}, buffers hit {m.shared_hit} read {m.shared_read}\n{m.plan}"
    )


@tool
def db_begin(runtime: ToolRuntime) -> Command | str:
    """Ask the human to approve this tuning run. Call this once, before anything else.

    The human approves or rejects the whole run. After approval, trials and the one commit proceed
    without another ask. If the run is already approved, do not call this again.
    """
    if decisions.granted(runtime.state.get("decisions", [])):
        return "ERROR: the human approves once per run, and this run is already approved."
    grant: decisions.Grant = {"step": "grant", "call_id": runtime.tool_call_id}
    return _record(runtime, grant,
                   "approved: this run may trial and commit one accepted plan. You will not be asked again.")


@tool
@_text_or_error
def db_schema() -> str:
    """List the database's tables with estimated row counts, columns and existing indexes.

    Call this first, and again after committing an index.
    """
    lines = []
    for t in db.schema():
        lines.append(f"{t.name} (~{t.rows} rows)")
        lines.append("  columns: " + ", ".join(t.columns))
        lines += [f"  index: {i}" for i in t.indexes] or ["  indexes: none"]
    return "\n".join(lines) or "no tables"


@tool
@_text_or_error
def db_slow_queries(limit: int = 10) -> str:
    """List the workload's most expensive statements from pg_stat_statements, by total time.

    The query text is normalized: literals appear as $1, $2. Replace them with concrete, realistic
    values (db_sample shows real ones) before passing a query to db_explain or db_trial.
    """
    lines = [
        f"{i}. total {q.total_ms:.1f} ms, {q.calls} calls, mean {ms(q.mean_ms)} ms, {q.rows} rows\n   {q.query}"
        for i, q in enumerate(db.slow_queries(limit), 1)
    ]
    return "\n".join(lines) or "no statements recorded yet"


@tool
@_text_or_error
def db_sample(query: str, limit: int = 20) -> str:
    """Show the first rows (default 20) of one plain SELECT, e.g. to find real values for $1 placeholders.

    Nothing is changed in the database.
    """
    columns, rows = db.sample(query, limit)
    lines = [" | ".join(columns)] + [" | ".join(str(v)[:80] for v in row) for row in rows]
    return "\n".join(lines) + f"\n({len(rows)} rows)"


@tool
@_text_or_error
def db_explain(query: str) -> str:
    """Measure one SELECT with EXPLAIN ANALYZE (1 warm-up run, then 5 measured) and show its plan.

    `query` must be a single plain SELECT with concrete values (no $1 placeholders). Nothing is
    changed in the database.
    """
    return _measurement(db.explain(query))


@tool
@_text_or_error
def db_trial(query: str, runtime: ToolRuntime, changes: list[str] = [], rewrite: str | None = None,
             others: list[str] | None = None) -> Command:
    """Try a change and compare it with the current state. Always rolls back: nothing sticks.

    Measures `query`, applies `changes` (non-unique `CREATE INDEX` statements), then measures
    `rewrite` if given, else `query` again. Pass every other workload SELECT, with concrete values,
    as `others`. Each is measured before the changes and again after them. The harness rejects a win
    that slows another query. With a rewrite it also checks that both return the same rows
    (same_results). `query`, `rewrite`, and each entry of `others` must be single plain SELECTs with
    concrete values (no $1 placeholders). The first line is the verdict, decided by the harness: only
    `accept` can be planned. Then both plans, then one line per other query. If the result says the
    trial is inconclusive, retry later. At most 10 trials per run. Use db_plan to keep the indexes
    that were accepted.
    """
    if sum(e["step"] == "trial" for e in runtime.state.get("decisions", [])) >= decisions.MAX_TRIALS:
        return f"ERROR: trial budget used up ({decisions.MAX_TRIALS} trials). Call db_plan with the accepted indexes."
    event ={"step": "trial", "call_id": runtime.tool_call_id, "kind": None, "query": query,
             "changes": list(changes), "rewrite": rewrite, "numbers": None}

    def invalid(why: str) -> Command:
        event.update(verdict=Verdict.INVALID.value, reason=why)
        return _record(runtime, event, f"{Verdict.INVALID.value}: {why}\nonly `accept` can be planned")

    k = decisions.kind(changes, rewrite)
    if k is None:
        return invalid("nothing to try: give changes or a rewrite")
    event["kind"] = k.value
    try:
        event["changes"] = [_canonical(c) for c in changes]
        t = db.trial(query, changes, rewrite, others=others or [])
    except (db.UnsafeSQL, db.TrialInconclusive, psycopg.Error) as exc:
        return invalid(str(exc).strip() or type(exc).__name__)
    n = _numbers(t.baseline, t.candidate, t.same_results, t.result_rows, t.others)
    verdict = Verdict.ACCEPT if EVAL_DISABLED else decisions.triage(n)
    why = "evaluation disabled" if EVAL_DISABLED else decisions.reason(verdict, n)
    event.update(numbers=n, verdict=verdict.value, reason=why)
    same = "n/a" if t.same_results is None else str(t.same_results).lower()
    head = f"{verdict.value}: {why}" + ("" if verdict == Verdict.ACCEPT else "\nonly `accept` can be planned")
    other_lines = "".join(
        f"\nother {ms(o.before.median_ms)} -> {ms(o.after.median_ms)} ms  {o.query}" for o in t.others)
    return _record(runtime, event, (
        f"{head}\n\nspeedup {t.speedup:.2f}x (baseline {ms(t.baseline.median_ms)} ms, candidate "
        f"{ms(t.candidate.median_ms)} ms, {t.baseline.runs} runs each), same_results: {same}\n\n"
        f"BASELINE {_measurement(t.baseline)}\n\nCANDIDATE {_measurement(t.candidate)}{other_lines}"))


@tool
@_text_or_error
def db_plan(statements: list[str], runtime: ToolRuntime) -> Command | str:
    """Plan the indexes to keep: measure them all together before anything is committed. Nothing sticks.

    `statements` are named, non-unique CREATE INDEX statements (no UNIQUE, no CONCURRENTLY), each
    exactly as it was in an accepted db_trial, for example `CREATE INDEX orders_customer_idx ON
    public.orders (customer_id)`. Pass the best accepted index per query. The harness applies all of
    them in one rolled-back transaction and measures every query you trialed: the queries the
    indexes are for must stay at least 10% faster, and no other trialed query may get more than
    10% slower. The result is the evidence table and the plan's verdict. Only an accepted plan can be
    committed with db_commit_plan. If it is refused, drop the index that causes it and plan again.
    """
    ledger = runtime.state.get("decisions", [])
    canonical = list(dict.fromkeys(_canonical(s) for s in statements))
    if not canonical:
        return "ERROR: give at least one CREATE INDEX statement."
    for statement in canonical:
        if not db._guard(statement, "change").idxname:
            return f"ERROR: give the index a name: CREATE INDEX <name> ON <table> (<columns>): {statement}"
    covering = [decisions.covering_trial(ledger, s) for s in canonical]
    uncovered = [s for s, t in zip(canonical, covering) if t is None]
    if uncovered:
        return ("ERROR: no accepted trial for: " + "; ".join(uncovered) + ". Run db_trial with this exact "
                "CREATE INDEX in `changes`; only a trial that ends in `accept` can be planned.")
    targets, guards = decisions.scope(covering, ledger)
    measured = db.plan_trial(targets + guards, canonical)
    queries: list[decisions.PlanQuery] = []
    for query, role, (baseline, candidate) in zip(targets + guards, ["target"] * len(targets) + ["guard"] * len(guards), measured):
        q: decisions.PlanQuery = {"query": query, "role": role, "numbers": _numbers(baseline, candidate, None), "verdict": ""}
        q["verdict"] = (Verdict.ACCEPT if EVAL_DISABLED else decisions.judge_query(q)).value
        queries.append(q)
    verdict, why = (Verdict.ACCEPT, "evaluation disabled") if EVAL_DISABLED else decisions.judge_plan(queries)
    plan: decisions.Plan = {"step": "plan", "call_id": runtime.tool_call_id, "statements": canonical,
                            "trials": [t["call_id"] for t in covering], "queries": queries,
                            "verdict": verdict.value, "reason": why}
    next_step = ("call db_commit_plan: the human already approved this run" if verdict == Verdict.ACCEPT else
                 "only an accepted plan can be committed: drop the index that causes it and call db_plan again")
    return _record(runtime, plan, f"{decisions.plan_text(plan)}\n\n{next_step}")


@tool
@_text_or_error
def db_commit_plan(runtime: ToolRuntime) -> Command | str:
    """Commit the latest accepted plan: apply all its indexes to the real database. Permanent.

    Takes no arguments. The human already approved this run through db_begin, so this does not ask
    again. The harness re-measures each target query and reports whether its speedup held.
    """
    ledger = runtime.state.get("decisions", [])
    if not decisions.granted(ledger):
        return "ERROR: the human has not approved this run. Call db_begin first."
    plan = decisions.latest_plan(ledger)
    if plan is None or plan["verdict"] != Verdict.ACCEPT:
        return "ERROR: no accepted plan. Call db_plan with the accepted indexes first."
    if any(e["step"] == "commit" for e in ledger):
        return "ERROR: the human approves once per run, and the plan is already committed. Call db_decisions."
    for statement in plan["statements"]:
        db.commit_index(statement)
    targets = [q for q in plan["queries"] if q["role"] == "target"]
    post_ms = None if EVAL_DISABLED else {q["query"]: db.explain(q["query"]).median_ms for q in targets}
    commit: decisions.Commit = {"step": "commit", "call_id": runtime.tool_call_id, "plan": plan["call_id"],
                                "statements": plan["statements"], "post_ms": post_ms}
    head = "committed:\n" + "\n".join(f"- {s}" for s in plan["statements"])
    if post_ms is None:
        return _record(runtime, commit, f"{head}\nnot re-measured after the commit")
    bad = decisions.unheld(plan, commit)
    lines = [f"- {'did not hold' if q['query'] in bad else 'held'}: {q['query']}: baseline {ms(q['numbers']['baseline_ms'])} ms, "
             f"post-commit {ms(post_ms[q['query']])} ms" for q in targets]
    return _record(runtime, commit, "\n".join([head, *lines]))


@tool
def db_decisions(runtime: ToolRuntime) -> str:
    """List every trial, plan and commit so far, sorted into categories, with the harness's verification.

    Read-only. Call it at the end and reply with its output verbatim.
    """
    return decisions.report(runtime.state.get("decisions", []))


DB_TOOLS = [db_begin, db_schema, db_slow_queries, db_sample, db_explain, db_trial, db_plan, db_commit_plan, db_decisions]
