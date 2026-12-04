# The Tuning harness stops on a Proposal budget, then runs the Necessity pass

The Tuning harness tries at most 6 Proposals, and it also stops after 3 rejections in a row. An accepted Proposal resets that streak. The model may ask to submit before either limit. The Necessity pass runs in every case, and the only human pause is approval of that Submission. Both agents see the budget in the request. The Stock agent may ignore it. A Verdict shown to the model names the reason and includes no numbers.

We rejected letting the model run until it feels finished. One more Trial is cheap, and a loop spends the demo. We also rejected forbidding an early submit. On the Scoreboard, one Held claim and no False claim already beats a Stock agent that made any mistake, so an early submit is a legal result, not a crash. The starting numbers are 6 and 3. Change them if a Measurement run is slower than ADR 0009 assumes. Do not drop the budget.
