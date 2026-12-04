"""Prove the tuning agent is verifiable, with no LLM: scripted tool calls against your DATABASE_URL.

    uv run python decisions_smoke_test.py

Builds a throwaway schema (sqlagent_decisions, ~200k rows) and drops it at the end. Runs a script
through tuner.build() twice: once with the harness intact (check() finds nothing, and the human is
asked exactly once, at db_begin, before any trial), once with db_tools.EVAL_DISABLED = True (the bad
index gets planned and committed, and check() must name those decisions). A commit with no grant
asks nobody and writes nothing.
Exit code 1 if anything failed.
"""
import sys
import uuid

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import db
import db_tools
import decisions
import decisions_test
import tuner
from sandbox_setup import load_env

SCHEMA = "sqlagent_decisions"
ORDERS = f"{SCHEMA}.orders"
QUERY = f"SELECT id FROM {ORDERS} WHERE customer_id = 4242"
GOOD = f"CREATE INDEX dec_customer_idx ON {ORDERS} (customer_id)"
BAD = f"CREATE INDEX dec_status_idx ON {ORDERS} (status)"
WRONG = f"SELECT id FROM {ORDERS} WHERE customer_id = 4243"

failures = 0


def check(ok: bool, text: str) -> None:
    global failures
    failures += not ok
    print(("PASS " if ok else "FAIL ") + text)


class FakeModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def script(plan_good: bool) -> list[AIMessage]:
    steps = [
        ("db_begin", {}),
        ("db_trial", {"query": QUERY, "changes": [GOOD]}),
        ("db_trial", {"query": QUERY, "changes": [BAD]}),
        ("db_trial", {"query": QUERY, "rewrite": WRONG}),
        ("db_plan", {"statements": [BAD]}),
        *([("db_plan", {"statements": [GOOD]})] if plan_good else []),
        ("db_commit_plan", {}),
        ("db_decisions", {}),
    ]
    return messages(steps)


def messages(steps: list[tuple[str, dict]]) -> list[AIMessage]:
    calls = [AIMessage("", tool_calls=[{"name": n, "args": a, "id": f"call_{uuid.uuid4().hex[:8]}"}]) for n, a in steps]
    return calls + [AIMessage("done")]


def setup() -> None:
    with db.connect() as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        conn.execute(f"CREATE SCHEMA {SCHEMA}")
        conn.execute(f"CREATE TABLE {ORDERS} (id serial PRIMARY KEY, customer_id int NOT NULL, status text)")
        conn.execute(f"INSERT INTO {ORDERS} (customer_id, status) "
                     f"SELECT (random() * 50000)::int, CASE WHEN random() < 0.5 THEN 'open' ELSE 'closed' END "
                     f"FROM generate_series(1, 200000)")
        conn.commit()
        conn.autocommit = True
        conn.execute(f"ANALYZE {ORDERS}")


def drive(plan_good: bool) -> tuple[list[dict], list[str], list[str]]:
    """Run the script, approving every interrupt. Returns the ledger, the tool messages and each interrupt's description."""
    return drive_messages(script(plan_good))


def drive_messages(msgs: list[AIMessage]) -> tuple[list[dict], list[str], list[str]]:
    agent = tuner.build(FakeModel(messages=iter(msgs)), checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": uuid.uuid4().hex}, "recursion_limit": 50}
    result = agent.invoke({"messages": [("user", "tune")]}, config)
    asked = []
    while result.get("__interrupt__"):
        asked += [a["description"] for i in result["__interrupt__"] for a in i.value["action_requests"]]
        result = agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
    state = agent.get_state(config).values
    return state.get("decisions", []), [str(m.content) for m in state["messages"] if m.type == "tool"], asked


def run() -> None:
    check(decisions_test.main() == 0, "0. decisions.py unit cases (python decisions_test.py)")

    db_tools.EVAL_DISABLED = False
    _, bare, bare_asked = drive_messages(messages([("db_commit_plan", {})]))
    check(bare_asked == [] and bare[0].startswith("ERROR: the human has not approved"),
          f"0b. a commit with no grant asks nobody and writes nothing: {bare[0][:70]}")
    _, twice, twice_asked = drive_messages(messages([("db_begin", {}), ("db_begin", {})]))
    check(len(twice_asked) == 1 and db_tools.GRANT_TEXT in twice_asked[0] and twice[1].startswith("ERROR: the human approves once"),
          f"0c. a second db_begin does not ask again: {len(twice_asked)} interrupt(s), {twice[1][:60]}")

    ledger, tools, asked = drive(plan_good=True)
    trials = [e for e in ledger if e["step"] == "trial"]
    plans = [e for e in ledger if e["step"] == "plan"]
    commits = [e for e in ledger if e["step"] == "commit"]
    verdicts = [t["verdict"] for t in trials]
    check(verdicts[0] == "accept" and verdicts[1].startswith("reject") and verdicts[2] == "reject: wrong results",
          f"1. harness on: triage by code: {verdicts}")
    check(tools[4].startswith("ERROR: no accepted trial") and len(plans) == 1,
          f"2. planning the rejected index is refused and not recorded: {tools[4][:60]}...")
    check(len(plans) == 1 and plans[0]["verdict"] == "accept" and plans[0]["trials"] == [trials[0]["call_id"]]
          and tools[5].startswith("Indexes:") and "already approved this run" in tools[5],
          f"3. the accepted index is planned and measured: {plans[0]['reason']}")
    check(len(asked) == 1 and db_tools.GRANT_TEXT in asked[0],
          f"4. the human is asked once, at the start: {len(asked)} interrupt(s)")
    q = plans[0]["queries"][0]["numbers"]
    nums = f"{q['baseline_ms']:.1f} -> {q['candidate_ms']:.1f}"
    check(nums in tools[5] and nums not in asked[0],
          f"5. the plan's numbers ({nums} ms) are in the plan, and the approval does not wait for them")
    check(len(commits) == 1 and commits[0]["plan"] == plans[0]["call_id"] and commits[0]["post_ms"] is not None
          and tools[6].startswith("committed") and "held" in tools[6],
          f"6. the plan is committed and its targets re-measured: {tools[6].splitlines()[-1]}")
    for category in ("Accepted and committed", "Rejected: wrong results", "Plan"):
        check(f"## {category}" in tools[7], f"7. db_decisions report has the section '{category}'")
    problems = decisions.check(ledger)
    check(problems == [] and "approved once" in tools[7] and "all 6 steps check out" in tools[7],
          f"8. check(ledger) finds nothing: {problems}")
    print(tools[7])

    setup()
    db_tools.EVAL_DISABLED = True
    ledger, tools, asked = drive(plan_good=False)
    commits = [e for e in ledger if e["step"] == "commit"]
    check(len(asked) == 1 and len(commits) == 1 and tools[5].startswith("committed") and commits[0]["post_ms"] is None,
          f"9. EVAL_DISABLED: one ask, then the bad index is committed: {tools[5].splitlines()[0]}")
    problems = decisions.check(ledger)
    print("   the checker caught:\n   " + "\n   ".join(problems))
    check(any(p.startswith("D2:") for p in problems) and any(p.startswith("D3:") for p in problems)
          and any(p.startswith("P1:") for p in problems) and any("commit of P1" in p for p in problems),
          f"10. check() names the bad decisions (D2, D3, the plan P1 and its commit): {len(problems)} problems")
    check("D2" in tools[6] and "all 6 steps check out" not in tools[6], "11. the report's Verification line lists them")


def main() -> None:
    global failures
    load_env()
    try:
        setup()
        run()
    except Exception as exc:
        failures += 1
        print(f"FAIL unexpected {type(exc).__name__}: {exc}")
        import traceback
        traceback.print_exc()
    finally:
        with db.connect() as conn:
            conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            conn.commit()
    print(f"\n{failures} failure(s)" if failures else "\nAll checks passed.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
