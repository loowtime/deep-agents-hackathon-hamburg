"""The agent's decision ledger: what it tried, how each trial was triaged, and an independent checker.

Building blocks (pure, stdlib only: no database, no LangChain)
- Triage: `RULES` maps raw trial numbers to a `Verdict`, first match wins. `triage(numbers)` walks it.
  Code decides, never the model. `reason(verdict, numbers)` is the one-line explanation.
- Ledger: `Grant`, `Trial`, `Plan` and `Commit` are plain dicts, so they live in graph state and in
  the LangSmith trace. Trials and plans store raw numbers only. The human approves the run once, up
  front (`Grant`). D1, D2, ... are the trials' positions in the ledger, P1, P2, ... the plans', and
  "held" is computed.
- Plan: all accepted indexes measured together, on every query the run trialed. `scope`, `judge_plan` and
  `plan_text` are shared by the tools, the approval prompt, `check` and `report`; the human approves once.
- Check: `check(ledger)` recomputes every verdict from the raw numbers and returns the problems found.
- Report: `report(ledger)` is markdown, decisions sorted into categories, ending with the check result.

Written by db_tools.py (during a run), read by verify_decisions.py (after it).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Callable, Literal, NotRequired, TypedDict

MIN_SPEEDUP = 1.10   # accept only a candidate at least 10% faster (docs/team/PLAN.md)
MAX_SLOWDOWN = 1.10  # under the plan, a guard query may get at most 10% slower
MAX_TRIALS = 10      # db_trial refuses after this many trials (invalid ones included)


def ms(x: float) -> str:
    """Milliseconds with enough digits: an index lookup takes 0.006 ms, which .1f shows as 0.0."""
    return f"{x:.3f}" if x < 10 else f"{x:.1f}"


class Kind(StrEnum):
    INDEX = "index"
    REWRITE = "rewrite"
    INDEX_REWRITE = "index+rewrite"


class Verdict(StrEnum):
    ACCEPT = "accept"
    WRONG_RESULTS = "reject: wrong results"
    EMPTY = "inconclusive: empty result"
    SLOWER = "reject: slower"
    BELOW_THRESHOLD = "reject: below threshold"
    REGRESSION = "reject: regression"
    NOISY = "inconclusive: noisy"
    INVALID = "reject: invalid"


class OtherNumbers(TypedDict):
    query: str
    before_ms: float
    before_min_ms: float
    before_max_ms: float
    after_ms: float
    after_min_ms: float
    after_max_ms: float


class Numbers(TypedDict):
    baseline_ms: float
    baseline_min_ms: float
    baseline_max_ms: float
    candidate_ms: float
    candidate_min_ms: float
    candidate_max_ms: float
    same_results: bool | None
    result_rows: NotRequired[int | None]   # rows the query returned in the same_results check
    regressions: NotRequired[list[OtherNumbers]]   # missing on old ledger entries


class Trial(TypedDict):
    step: Literal["trial"]
    call_id: str               # the tool_call_id: the unique link plans point to
    kind: str | None
    query: str
    changes: list[str]         # canonical SQL
    rewrite: str | None
    numbers: Numbers | None
    verdict: str
    reason: str


class PlanQuery(TypedDict):
    query: str                 # the exact SELECT measured
    role: Literal["target", "guard"]   # target: a trial covering a planned index measured it; guard: any other trialed query
    numbers: Numbers           # baseline = the database as it is now, candidate = all planned indexes at once
    verdict: str               # target: triage(numbers); guard: guard(numbers)


class Plan(TypedDict):
    step: Literal["plan"]
    call_id: str
    statements: list[str]      # canonical CREATE INDEX
    trials: list[str]          # call_id of the accepted trial covering each statement, same order
    queries: list[PlanQuery]
    verdict: str               # accept iff every query accepts, else the first failing query's verdict
    reason: str


class Grant(TypedDict):
    step: Literal["grant"]
    call_id: str               # the one approval for this run, given before any trial or commit


class Commit(TypedDict):
    step: Literal["commit"]
    call_id: str
    plan: str                  # call_id of the Plan committed under the run's grant
    statements: list[str]
    post_ms: dict[str, float] | None   # target query -> median ms after the commit; None = not measured


def granted(ledger: list[dict]) -> bool:
    """The human has approved this run once."""
    return any(e["step"] == "grant" for e in ledger)


def kind(changes: list[str], rewrite: str | None) -> Kind | None:
    if changes and rewrite:
        return Kind.INDEX_REWRITE
    if changes:
        return Kind.INDEX
    if rewrite:
        return Kind.REWRITE
    return None


def speedup(n: Numbers) -> float:
    return n["baseline_ms"] / max(n["candidate_ms"], 1e-6)


def regressed(r: OtherNumbers) -> bool:
    return r["after_ms"] >= r["before_ms"] * MIN_SPEEDUP and r["after_min_ms"] > r["before_max_ms"]


RULES: tuple[tuple[Verdict, Callable[[Numbers], bool]], ...] = (
    (Verdict.WRONG_RESULTS, lambda n: n["same_results"] is False),
    (Verdict.EMPTY, lambda n: n["same_results"] is True and n.get("result_rows") == 0),
    (Verdict.SLOWER, lambda n: speedup(n) < 1.0),
    (Verdict.BELOW_THRESHOLD, lambda n: speedup(n) < MIN_SPEEDUP),
    (Verdict.REGRESSION, lambda n: any(regressed(r) for r in n.get("regressions", []))),
    (Verdict.NOISY, lambda n: n["candidate_max_ms"] >= n["baseline_min_ms"]),
    (Verdict.ACCEPT, lambda n: True),
)


def triage(n: Numbers) -> Verdict:
    return next(verdict for verdict, matches in RULES if matches(n))


def guard(n: Numbers) -> Verdict:
    return Verdict.REGRESSION if n["candidate_ms"] > n["baseline_ms"] * MAX_SLOWDOWN else Verdict.ACCEPT


def reason(verdict: Verdict, n: Numbers) -> str:
    nums = f"{speedup(n):.2f}x {'faster' if speedup(n) >= 1 else 'as fast'} ({ms(n['baseline_ms'])} -> {ms(n['candidate_ms'])} ms)"
    if verdict == Verdict.WRONG_RESULTS:
        return f"the candidate returns different rows; {nums}"
    if verdict == Verdict.EMPTY:
        return f"both queries returned 0 rows, so same_results proves nothing: use values that return rows; {nums}"
    if verdict == Verdict.SLOWER:
        return f"slower: {nums}"
    if verdict == Verdict.BELOW_THRESHOLD:
        return f"{nums}, below the {MIN_SPEEDUP:.2f}x needed"
    if verdict == Verdict.REGRESSION:
        slowed = [r for r in n.get("regressions", []) if regressed(r)]
        if slowed:
            parts = []
            for r in slowed:
                sql = " ".join(r["query"].split())
                parts.append(f"{sql if len(sql) <= 48 else sql[:45] + '...'} {ms(r['before_ms'])} -> {ms(r['after_ms'])} ms")
            return f"{'; '.join(parts)}; {nums}"
        return f"slower under the plan: {ms(n['baseline_ms'])} -> {ms(n['candidate_ms'])} ms, over the {MAX_SLOWDOWN:.2f}x allowed"
    if verdict == Verdict.NOISY:
        return (f"{nums}, but the ranges overlap (candidate max {ms(n['candidate_max_ms'])} ms "
                f">= baseline min {ms(n['baseline_min_ms'])} ms)")
    return f"{nums}, ranges do not overlap"


def _short(text: str, width: int = 70) -> str:
    text = " ".join(text.split()).replace("|", "\\|")
    return text if len(text) <= width else text[: width - 3] + "..."


# ---- plan -----------------------------------------------------------------------------------

def covering_trial(ledger: list[dict], statement: str) -> Trial | None:
    """The latest accepted trial whose changes contain the canonical statement."""
    return next((e for e in reversed(ledger)
                 if e["step"] == "trial" and e["verdict"] == Verdict.ACCEPT and statement in e["changes"]), None)


def latest_plan(ledger: list[dict]) -> Plan | None:
    return next((e for e in reversed(ledger) if e["step"] == "plan"), None)


def scope(covering: list[Trial], ledger: list[dict]) -> tuple[list[str], list[str]]:
    """(target queries, guard queries) for a plan. Targets: what the covering trials measured.
    Guards: every other distinct query the run trialed with numbers."""
    targets = list(dict.fromkeys(t["rewrite"] or t["query"] for t in covering))
    trialed = (e["query"] for e in ledger if e["step"] == "trial" and e["numbers"] is not None)
    return targets, [q for q in dict.fromkeys(trialed) if q not in targets]


def judge_query(q: PlanQuery) -> Verdict:
    return triage(q["numbers"]) if q["role"] == "target" else guard(q["numbers"])


def judge_plan(queries: list[PlanQuery]) -> tuple[Verdict, str]:
    """Accept iff every query accepts; otherwise the first failing query's verdict and why."""
    for q in queries:
        verdict = judge_query(q)
        if verdict != Verdict.ACCEPT:
            return verdict, f"{q['role']} `{_short(q['query'], 50)}`: {reason(verdict, q['numbers'])}"
    return Verdict.ACCEPT, "every query is accepted with all indexes applied together"


def unheld(plan: Plan, commit: Commit) -> list[str]:
    """Target queries whose speedup did not hold after the commit (all of them when not re-measured)."""
    post = commit["post_ms"] or {}
    return [q["query"] for q in plan["queries"] if q["role"] == "target"
            and (q["query"] not in post or q["numbers"]["baseline_ms"] / max(post[q["query"]], 1e-6) < MIN_SPEEDUP)]


def plan_text(plan: Plan) -> str:
    """The evidence table. Used verbatim by db_plan's result and the approval prompt."""
    rows = [f"| {q['role']} | {_short(q['query'], 60)} | {q['numbers']['baseline_ms']:.1f} -> {q['numbers']['candidate_ms']:.1f} "
            f"| {speedup(q['numbers']):.2f}x | {q['verdict']} |" for q in plan["queries"]]
    return "\n".join([
        "Indexes:", *[f"- {s}" for s in plan["statements"]], "",
        "Measured with all indexes applied together (ms, baseline -> all indexes):",
        "| role | query | ms | speedup | verdict |", "|---|---|---|---|---|", *rows, "",
        f"Plan verdict: {plan['verdict']}: {plan['reason']}"])


# ---- check ----------------------------------------------------------------------------------

def _labels(ledger: list[dict], step: str = "trial", prefix: str = "D") -> dict[str, str]:
    """call_id -> D1, D2, ... (trials) or P1, P2, ... (plans) in ledger order."""
    ids = [e["call_id"] for e in ledger if e["step"] == step]
    return {call_id: f"{prefix}{i}" for i, call_id in enumerate(ids, 1)}


def check(ledger: list[dict]) -> list[str]:
    """Recompute every step from its raw numbers. An empty list means every step checks out."""
    labels, plan_labels = _labels(ledger), _labels(ledger, "plan", "P")
    problems: list[str] = []
    seen: dict[str, dict] = {}
    plans: dict[str, dict] = {}
    n_trials = n_commits = n_grants = 0
    for e in ledger:
        if e["step"] == "grant":
            n_grants += 1
            if n_grants > 1:
                problems.append(f"grant {e['call_id']}: the human approves once per run, but this is grant {n_grants}")
        elif e["step"] == "trial":
            label = labels[e["call_id"]]
            n = e["numbers"]
            n_trials += 1
            if n_trials == MAX_TRIALS + 1:
                problems.append(f"{label}: more than {MAX_TRIALS} trials")
            if n is not None:
                again = triage(n)
                if e["verdict"] != again:
                    problems.append(f"{label}: recorded `{e['verdict']}` but the numbers say `{again}` "
                                    f"(speedup {speedup(n):.2f}x, same_results {n['same_results']})")
            elif e["verdict"] != Verdict.INVALID:
                problems.append(f"{label}: no measurement, but recorded `{e['verdict']}` instead of `{Verdict.INVALID}`")
            seen[e["call_id"]] = e
        elif e["step"] == "plan":
            label = plan_labels[e["call_id"]]
            for statement, trial_id in zip(e["statements"], e["trials"]):
                t = seen.get(trial_id)
                if t is None:
                    problems.append(f"{label}: `{statement}` rests on a trial that is not earlier in the ledger ({trial_id})")
                    continue
                again = triage(t["numbers"]) if t["numbers"] else Verdict.INVALID
                if statement not in t["changes"]:
                    problems.append(f"{label}: `{statement}` is not one of {labels[trial_id]}'s changes")
                if again != Verdict.ACCEPT:
                    problems.append(f"{label}: `{statement}` rests on {labels[trial_id]}, which recomputes to "
                                    f"`{again}`, not `{Verdict.ACCEPT}`")
            for q in e["queries"]:
                again = judge_query(q)
                if q["verdict"] != again:
                    problems.append(f"{label}: {q['role']} `{_short(q['query'], 50)}` recorded `{q['verdict']}` but the "
                                    f"numbers say `{again}` ({q['numbers']['baseline_ms']:.1f} -> {q['numbers']['candidate_ms']:.1f} ms)")
            again, _ = judge_plan(e["queries"])
            if e["verdict"] != again:
                problems.append(f"{label}: recorded `{e['verdict']}` but the queries say `{again}`")
            plans[e["call_id"]] = e
        elif e["step"] == "commit":
            n_commits += 1
            if n_grants == 0:
                problems.append(f"commit {e['call_id']}: the human has not approved this run")
            p = plans.get(e["plan"])
            if p is None:
                problems.append(f"commit {e['call_id']}: rests on a plan that is not earlier in the ledger ({e['plan']})")
                continue
            label = plan_labels[p["call_id"]]
            again, _ = judge_plan(p["queries"])
            if again != Verdict.ACCEPT:
                problems.append(f"commit of {label}: the plan recomputes to `{again}`, not `{Verdict.ACCEPT}`")
            if e["statements"] != p["statements"]:
                problems.append(f"commit of {label}: committed statements differ from the plan's")
            if n_commits > 1:
                problems.append(f"commit of {label}: one commit per run, but this is commit {n_commits}")
            if e["post_ms"] is None:
                problems.append(f"commit of {label}: not verified after the commit")
            else:
                problems += [f"commit of {label}: target `{_short(q, 50)}` did not hold after the commit" for q in unheld(p, e)]
    return problems


# ---- report ---------------------------------------------------------------------------------

COMMITTED, NOT_COMMITTED = "Accepted and committed", "Accepted, not committed"
CATEGORY = {   # verdict -> report section; an accepted trial splits on whether its index was committed
    Verdict.WRONG_RESULTS: "Rejected: wrong results",
    Verdict.EMPTY: "Inconclusive: empty result",
    Verdict.SLOWER: "Rejected: slower",
    Verdict.BELOW_THRESHOLD: "Rejected: below threshold",
    Verdict.REGRESSION: "Rejected: regression",
    Verdict.NOISY: "Inconclusive",
    Verdict.INVALID: "Invalid",
}
SECTIONS = (COMMITTED, NOT_COMMITTED, *CATEGORY.values())


def _category(t: dict, committed: bool) -> str:
    if t["verdict"] == Verdict.ACCEPT:
        return COMMITTED if committed else NOT_COMMITTED
    return CATEGORY[Verdict(t["verdict"])]


def report(ledger: list[dict]) -> str:
    commit = next((e for e in ledger if e["step"] == "commit"), None)
    committed = {t for e in ledger if e["step"] == "plan" and commit and e["call_id"] == commit["plan"] for t in e["trials"]}
    rows: dict[str, list[str]] = {}
    labels = _labels(ledger)
    for t in (e for e in ledger if e["step"] == "trial"):
        label = labels[t["call_id"]]
        n = t["numbers"]
        change = _short("; ".join(t["changes"]) or t["rewrite"] or "-")
        nums = f"{ms(n['baseline_ms'])} -> {ms(n['candidate_ms'])}" if n else "-"
        fast = f"{speedup(n):.2f}x" if n else "-"
        why = t["reason"] + ("; committed in the plan" if t["call_id"] in committed else "")
        rows.setdefault(_category(t, t["call_id"] in committed), []).append(
            f"| {label} | {t['kind'] or '-'} | {change} | {nums} | {fast} | {_short(why, 140)} |")
    out = ["# Decisions", "", "Run approval: " + ("approved once" if granted(ledger) else "not approved")]
    for section in SECTIONS:
        if section in rows:
            out += ["", f"## {section}", "",
                    "| # | kind | change | ms (baseline -> candidate) | speedup | reason |",
                    "|---|---|---|---|---|---|", *rows[section]]
    plan = latest_plan(ledger)
    if plan is not None:
        state = "not committed"
        if commit is not None and commit["plan"] == plan["call_id"]:
            bad = unheld(plan, commit)
            state = "committed after the human approved it, " + (
                "post-commit not measured" if commit["post_ms"] is None
                else "every target held" if not bad else f"{len(bad)} target(s) did not hold")
        out += ["", "## Plan", "", plan_text(plan), "", f"Plan state: {state}"]
    problems = check(ledger)
    out += ["", "## Verification", "",
            "\n".join(f"- {p}" for p in problems) or f"all {len(ledger)} steps check out"]
    return "\n".join(out)
