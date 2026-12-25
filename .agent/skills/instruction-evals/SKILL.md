---
name: instruction-evals
description: Measure whether a change to the instructions that agents receive helps them. Use when you change the text the CLI writes into a dispatch, a task sheet, a hand-off view, a launch prompt or the dispatch template.
---

# Instruction evals

Small jobs with the traps that stopped real workers, scored by a script. They compare what the factory sent before ADR-050 with what this checkout ships, on the models the seats use. They cost money, so no test runs them.

```sh
E=.agent/skills/instruction-evals/scripts
$E/run.py --model openai-codex/gpt-6.1-terra --repeat 6 --out results.jsonl     # any omp model, or a claude-* one
$E/run.py --model openai-codex/gpt-6.1-terra --arm before --arm now --case recheck --out results.jsonl
$E/run.py --report results.jsonl
```

Keep results outside the repository. Every job runs in its own temporary Git repository, with a shell and without other confinement.

- **An arm** (`scripts/arms.py`) is one way to hand over the job: the view (whole record or task sheet), the CLI's own text, and how the notes are written. The arms after `before` call the shipped `task_sheet` and `dispatch_body`, so they follow the code. Every arm gets the same launch prompt.
- **A case** (`scripts/cases.py`) is a repository, one assignment, the same facts written twice (`dense`, as coordinators wrote them, and `plain`, in the template's shape) and a score. The score runs code and reads files; no model judges.
- **The holdout** (`scripts/holdout.py`) was written by someone who had not tuned the text. Never change the text to pass it: write a new case in `cases.py` instead.
- **`last_look.py`** gives a checker the shipped text of the last look (ADR-052) and six open items over a small product, and scores the states and the issues it writes.
- **`coordinate.py`** lets a coordinator's model write the notes with a dispatch template. `run.py --notes` then gives them to a worker. Use both when you change the template.

## Read the results with care

1. **Look at every failure before you believe it.** Read `status`, `changed` and `body` in the results. A score has punished right behavior before.
2. **Change one thing at a time.** Hiding the record saved tokens and showed no gain in results; clearer text did. One arm that changes both would have hidden that.
3. **Give the job what a real one has.** Workers stopped, rightly, for an approval or a template that only the synthetic repository lacked.
4. **A few runs show large effects only.** Six runs of a case cannot tell 90% from 100%. Repeats of one case are not new cases.
5. **Passing here is not proof for the factory.** The jobs are small and the submission command is a stub without the factory's proof rules. Contract tests cover those (`tests/delivery/test_agent_views.py`, `test_assigned_unit.py`).

## Add a case

Start from a trap seen in a real run and invent everything else: this repository is public, so no name, text or record from a run may enter it. Test the score against a right and a wrong solution before any model sees the case.
