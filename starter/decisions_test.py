"""Table-driven unit cases for decisions.triage, guard and check (no database, no model).

    uv run python decisions_test.py
"""
import sys

import decisions as d
from decisions import Verdict as V


def other(before, after, before_max=None, after_min=None, after_max=None) -> d.OtherNumbers:
    return {"query": "SELECT id FROM t WHERE category = 'rare'",
            "before_ms": before, "before_min_ms": before * 0.95,
            "before_max_ms": before * 1.05 if before_max is None else before_max,
            "after_ms": after, "after_min_ms": after * 0.95 if after_min is None else after_min,
            "after_max_ms": after * 1.05 if after_max is None else after_max}


def nums(base, cand, same=None, base_min=None, cand_max=None, rows=None, regressions=None) -> d.Numbers:
    n = {"result_rows": rows, "baseline_ms": base, "baseline_min_ms": base_min if base_min is not None else base * 0.95,
         "baseline_max_ms": base * 1.05, "candidate_ms": cand, "candidate_min_ms": cand * 0.95,
         "candidate_max_ms": cand_max if cand_max is not None else cand * 1.05, "same_results": same}
    if regressions is not None:
        n["regressions"] = regressions
    return n


TRIAGE = [
    ("fast, same rows", nums(100, 10, True), V.ACCEPT),
    ("fast, no rewrite", nums(100, 10), V.ACCEPT),
    ("fast but wrong rows", nums(100, 10, False), V.WRONG_RESULTS),
    ("same rows, but both empty", nums(100, 10, True, rows=0), V.EMPTY),
    ("same rows, 5 of them", nums(100, 10, True, rows=5), V.ACCEPT),
    ("old ledger entry without result_rows", {k: v for k, v in nums(100, 10, True).items() if k != "result_rows"}, V.ACCEPT),
    ("slower", nums(100, 150), V.SLOWER),
    ("5% faster", nums(100, 95), V.BELOW_THRESHOLD),
    ("exactly 10% faster", nums(110, 100, base_min=105, cand_max=104), V.ACCEPT),
    ("ranges overlap", nums(100, 50, base_min=40, cand_max=60), V.NOISY),
    ("wrong rows beat slower", nums(100, 150, False), V.WRONG_RESULTS),
    ("another query 2x slower, ranges disjoint", nums(100, 10, regressions=[other(10, 20)]), V.REGRESSION),
    ("another query 5% slower", nums(100, 10, regressions=[other(100, 105, before_max=100, after_min=104)]), V.ACCEPT),
    ("another query 3x slower, ranges overlap", nums(100, 10, regressions=[other(10, 30, before_max=40, after_min=40, after_max=45)]), V.ACCEPT),
    ("slower target and a real regression", nums(100, 150, regressions=[other(10, 20)]), V.SLOWER),
    ("old entry without regressions", nums(100, 10), V.ACCEPT),
    ("empty regressions", nums(100, 10, regressions=[]), V.ACCEPT),
]

Q, G = "SELECT 1", "SELECT 2"
STMT = "CREATE INDEX i ON t (a)"
GOOD, BAD = nums(100, 10, True), nums(100, 98)
SLOWDOWN = nums(100, 150)   # a guard query 50% slower under the plan


def trial(call_id, verdict, numbers, changes=(STMT,)):
    return {"step": "trial", "call_id": call_id, "kind": "index", "query": Q, "changes": list(changes),
            "rewrite": None, "numbers": numbers, "verdict": verdict, "reason": "x"}


def pq(query, role, numbers, verdict=None):
    return {"query": query, "role": role, "numbers": numbers,
            "verdict": verdict or (d.triage(numbers) if role == "target" else d.guard(numbers))}


def plan(call_id, queries=None, verdict=V.ACCEPT, trials=("a",), statements=(STMT,)):
    return {"step": "plan", "call_id": call_id, "statements": list(statements), "trials": list(trials),
            "queries": [pq(Q, "target", GOOD)] if queries is None else queries, "verdict": verdict, "reason": "x"}


def commit(call_id, plan_id, post_ms, statements=(STMT,)):
    return {"step": "commit", "call_id": call_id, "plan": plan_id, "statements": list(statements), "post_ms": post_ms}


def grant(call_id="g"):
    return {"step": "grant", "call_id": call_id}


RUN = grant()
A = trial("a", V.ACCEPT, GOOD)
REGRESSING = plan("p", [pq(Q, "target", GOOD), pq(G, "guard", SLOWDOWN)], V.REGRESSION)
CHECK = [
    ("empty", [], 0),
    ("honest ledger", [RUN, A, trial("b", V.BELOW_THRESHOLD, BAD), plan("p"), commit("c", "p", {Q: 12.0})], 0),
    ("honest plan with a guard", [RUN, A, plan("p", [pq(Q, "target", GOOD), pq(G, "guard", nums(100, 105))]),
                                  commit("c", "p", {Q: 12.0})], 0),
    ("verdict does not match numbers", [trial("a", V.ACCEPT, BAD)], 1),
    ("measured trial recorded invalid is still a mismatch", [trial("a", V.INVALID, GOOD)], 1),
    ("no numbers, not invalid", [trial("a", V.ACCEPT, None)], 1),
    ("no numbers, invalid", [trial("a", V.INVALID, None)], 0),
    ("ten trials", [trial(str(i), V.ACCEPT, GOOD) for i in range(10)], 0),
    ("eleven trials", [trial(str(i), V.ACCEPT, GOOD) for i in range(11)], 1),
    ("plan before its trial", [plan("p"), A], 1),
    ("plan of a bad trial", [trial("a", V.BELOW_THRESHOLD, BAD), plan("p")], 1),
    ("plan statement not in the trial", [trial("a", V.ACCEPT, GOOD, ("CREATE INDEX j ON t (b)",)), plan("p")], 1),
    ("plan query verdict does not match", [A, plan("p", [pq(Q, "target", BAD, V.ACCEPT)], V.BELOW_THRESHOLD)], 1),
    ("guard regression recorded as accept", [A, plan("p", [pq(Q, "target", GOOD), pq(G, "guard", SLOWDOWN, V.ACCEPT)])], 2),
    ("guard regression recorded honestly, not committed", [A, REGRESSING], 0),
    ("commit of a regressing plan", [RUN, A, REGRESSING, commit("c", "p", {Q: 12.0})], 1),
    ("commit without a plan", [RUN, commit("c", "zzz", {Q: 12.0})], 1),
    ("commit without a grant", [A, plan("p"), commit("c", "p", {Q: 12.0})], 1),
    ("a second grant", [RUN, grant("g2"), A, plan("p"), commit("c", "p", {Q: 12.0})], 1),
    ("commit before its plan", [RUN, A, commit("c", "p", {Q: 12.0}), plan("p")], 1),
    ("commit of other statements", [RUN, A, plan("p"), commit("c", "p", {Q: 12.0}, ("CREATE INDEX j ON t (b)",))], 1),
    ("a second commit", [RUN, A, plan("p"), commit("c", "p", {Q: 12.0}), commit("e", "p", {Q: 12.0})], 1),
    ("commit not re-measured", [RUN, A, plan("p"), commit("c", "p", None)], 1),
    ("target did not hold", [RUN, A, plan("p"), commit("c", "p", {Q: 95.0})], 1),
    ("recorded accept whose numbers regress", [trial("a", V.ACCEPT, nums(100, 10, regressions=[other(10, 20)]))], 1),
]


def main() -> int:
    failures = 0
    for name, n, want in TRIAGE:
        got = d.triage(n)
        failures += got != want
        print(("PASS " if got == want else "FAIL ") + f"triage: {name} -> {got} (want {want})")
    for name, ledger, want in CHECK:
        problems = d.check(ledger)
        ok = len(problems) == want
        failures += not ok
        print(("PASS " if ok else "FAIL ") + f"check: {name}: {len(problems)} problem(s)" + "".join(f"\n       {p}" for p in problems))
    ok = d.guard(nums(100, 110)) == V.ACCEPT and d.guard(nums(100, 111)) == V.REGRESSION
    failures += not ok
    print(("PASS " if ok else "FAIL ") + "guard: 10% slower is allowed, 11% is a regression")
    ok = d.kind([], None) is None and d.kind(["x"], "y") == d.Kind.INDEX_REWRITE
    failures += not ok
    print(("PASS " if ok else "FAIL ") + "kind: nothing -> None, both -> index+rewrite")
    return failures


if __name__ == "__main__":
    n = main()
    print(f"\n{n} failure(s)" if n else "\nAll checks passed.")
    sys.exit(1 if n else 0)
