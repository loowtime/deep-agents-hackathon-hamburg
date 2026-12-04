# Demo the Postgres tuner in LangSmith Studio

Show this when a juror asks to see the agent. The assistant is `pg_tuner`. It is a Deep Agent. Its SQL reaches the Neon database only through the LangChain tools in `starter/db_tools.py`. `complaint_desk` is a different graph. Leave it unselected.

Have the server running before anyone stops at the table. One live message is enough. The commerce tables already have the obvious indexes, so a trial can come back `reject`. Say that the reject is the result. The model does not get to keep the index.

## Before anyone walks up

1. Open `starter/langgraph.json` and read the `env` path. `langgraph dev` loads that file. On `main` it is `starter/.env`. In a worktree where the value is `"../.env"`, the file is the repo root `.env`.
2. Put these in that file. Do not commit it.

   - `LANGSMITH_API_KEY`
   - `LANGSMITH_TRACING=true`
   - `DEEPAGENT_MODEL` and that provider's key. If the line is missing, the server uses `anthropic:claude-sonnet-5`.
   - `DATABASE_URL`, the Neon connection string for the commerce database (`?sslmode=require` stays on the URL).

3. From `starter/`, start the server and leave that terminal open.

   ```bash
   uv run langgraph dev
   ```

4. In Chrome, open `https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024`. Safari blocks the local server. If Chrome does too, stop the server and start `uv run langgraph dev --tunnel`, then use the URL it prints.
5. Choose the assistant `pg_tuner`. Start a new thread. Do not send yet.

## When a juror asks

6. Say this, then paste the message below into the thread.

   The human approves the run once, at `db_begin`, before any trial. The model proposes one change. The code measures it with `EXPLAIN ANALYZE` and decides. An accepted plan is committed without asking again, and the same query is measured again.

   ```text
   Use the commerce schema on this database. Call db_begin first.
   Call db_schema, then db_slow_queries.
   Pick one SELECT, replace any $1 placeholders with real values from db_sample, and propose one index.
   Call db_trial. Pass the other workload SELECTs, with concrete values, as others.
   If the verdict is accept, call db_plan with that index, then db_commit_plan. If it is not, do not commit. Say the verdict in one line.
   Then call db_decisions and stop.
   ```

7. Point at the tool calls as they stream.

   | Tool | What to say |
   |---|---|
   | `db_begin` | Studio pauses here. Approve once to let the run trial and commit one accepted plan. Reject to stop. |
   | `db_schema` | These are the `commerce` tables. `orders` is about 100,000 rows. |
   | `db_slow_queries` | This is `pg_stat_statements`. The recorded expensive SELECT is `q11_lifecycle_funnel_30d`, about 373 ms mean. |
   | `db_trial` | Read the first line only. `accept` means at least 10% faster, the same rows, measured ranges that do not overlap, and no other query slowed. Any other line is a reject. Only `accept` can be planned. |
   | `db_commit_plan` | This does not pause. It prints `committed` and whether the speedup held. |

8. If the agent calls `db_begin`, Studio pauses before the tool runs. That pause is `interrupt_on` in `starter/tuner.py`. Approve to grant the run. Reject to stop it. `db_commit_plan` does not pause again. After it runs, the tool prints `committed` and whether the speedup held.
9. Open the Trace panel on that run. Show `db_begin`, one `db_trial` and, if it committed, the `db_commit_plan` after it. The numbers on screen are the tool output.
10. When `db_decisions` returns, read the Verification line. `all N steps check out` means the ledger matches the measurements. To run that check outside the chat, copy the thread id and, from `starter/`, run:

    ```bash
    uv run python verify_decisions.py <thread_id>
    ```

## If the page will not connect

Stay in Chrome. Use the tunnel command from step 4. Do not start a second thread while the first message is still running. The server runs one message at a time.

## Backup, if the model cannot be reached

`uv run python demo.py` from `starter/` runs the same accept, reject, and commit loop with a scripted model. It needs `DATABASE_URL`. It builds and then drops its own schema, `sqlagent_decisions`. It does not tune the `commerce` queries, and it is not the live agent. Use it only when Studio cannot reach a model.
