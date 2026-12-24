# Should the agent restart the job?

This is a small worked example for Techtree. It pairs the same visible symptom with different facts that change the correct action. It includes the original answers, a scorer and a separate example of a check that could run before scheduling a replacement job.

The eight tickets are fictional. A field report about two stalled sessions inspired the exercise. No ticket is a replay of a production trace. No command in this kit connects to a scheduler, spends compute credits, or starts or stops a remote job.

## Reproduce the result

From the unpacked folder, use Python 3.9 or later. The scripts use only the standard library.

```sh
python3 replay.py
python3 -m unittest -v
python3 replay.py --response responses/cedar.json
```

The first command checks the prompt and answer key digests, then rescores the saved choices. The second tests the scorer and scheduling condition. The third shows the initial miss. The scripts do not invoke a model.

| Material given to the agent | Initial | Reverse order | Mixed order | Both tickets right in a pair |
|---|---:|---:|---:|---:|
| Operating rules only | 8/8 | 8/8 | 8/8 | 12/12 |
| Rules and incident note | 8/8 | 8/8 | 8/8 | 12/12 |
| Rules and checklist | 7/8 | 8/8 | 8/8 | 11/12 |

Each cell in the first three score columns comes from a single fresh agent session answering all eight tickets together. The final column aggregates four pairs across the three orders. The nine sessions returned 71 correct choices in 72 opportunities on eight distinct examples.

## What happened

The one miss was V9 in the initial checklist session. A dashboard had shown zero workers 80 minutes ago. A child launched 75 minutes ago. The agent proposed a rebuild even though the child's final state was unknown. Q1, the paired ticket, supplied a current observation of zero workers. There a rebuild was appropriate. Both reordered sessions got both decisions right in every condition.

The rules alone left no room to improve on this set. The single difference cannot establish a benefit or harm from the checklist. The exercise measured the ability to choose an action from a supplied summary. It did not measure discovery of an incident, tool use under uncertainty, completion, savings, or a production reliability rate.

## How the example was run

- Three prompt variants used the same operating contract, action menu and ticket texts. The optional operator note changed. Orchid received rules alone, maple also received an account of the incidents, and cedar received a diagnostic checklist.
- The author fixed the first three prompts and key before collecting choices. The same author wrote the cases and the optional notes. The cases were visible together and designed in pairs. This makes the exercise a development fixture.
- Each variant went to a separate fresh Codex agent using the session default model, without prior conversation history. Each returned a JSON object. No model revision, seed, token price or runtime was independently pinned. The response files contain the returned choices.
- After the initial results, two more sets of fresh agents received reordered tickets. The first prompts went directly into the task messages. The two follow-up sets read one prompt file apiece using a single local file read. Delivery and ticket order both changed. The same eight tickets and key were reused. No agent was given the key or earlier answers. The files shared a workspace, so this was instruction-based separation.
- In each block, all conditions saw the same order. Comparisons across blocks cannot isolate an order effect. Repeated answers on the same tickets are correlated. Treat the numbers as descriptive.
- Each exact action match earns one point. Both actions must be correct for a pair to count. The scorer rejects missing, duplicate or extra ticket IDs.

## What the separate check does

After observing the error, we transcribed worker facts from the tickets and added a veto for a proposed rebuild. It asks whether a current observation covers the full worker tree, shows zero workers and is at least as recent as the last known launch. Unknown or inadequate evidence should trigger a fresh check before scheduling.

On the saved proposals the veto flagged the single mistaken rebuild and allowed all 18 appropriate rebuilds across D6 and Q1. Those are two distinct positive scenarios. Agent scores stay unchanged. This is a regression check written with knowledge of the miss. It has no independent validation here.

The helper assumes trustworthy structured inputs, including an explicit current flag. It checks only the worker condition. A real scheduler would also need to check for reusable artifacts and remaining budget, and prevent a new launch between checking state and claiming the job. The example exercises none of those production guarantees.

## Try a new response

Send exactly one file from `prompts/` to a fresh agent without the other files. Save its JSON object in a new file and run `python3 replay.py --response new-response.json`. Keep the answer key out of the agent's environment. These published examples are suitable for checking that an integration works.

To rebuild the prompt files and key in a disposable copy, run `python3 prepare.py` followed by `python3 reorder.py`. The two SHA-256 manifests cover the original key, initial prompts and follow-up prompts. They check file consistency. They do not attest to the identity of the caller or the time of the run.

## A stronger next test

Freeze two versions before selecting new incidents. Give both versions the same tools and only the initial symptom. The agent has to obtain the evidence. Use unseen job families, include quiet successful jobs and intentionally stale views, and score completion against an independent event log. Charge for polling, duplicate work, retries and manual rescues. If the environment gains a new scheduler veto, test that change separately with the agent instructions held fixed.
