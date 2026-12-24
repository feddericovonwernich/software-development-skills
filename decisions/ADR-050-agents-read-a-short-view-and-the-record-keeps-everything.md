# ADR-050: Agents read a short view, and the record keeps everything

## Status

Accepted

Replaces the body layout of [ADR-020](ADR-020-the-cli-leads-every-dispatch-with-its-assigned-unit.md). Its rule stays: the CLI leads a checkpoint dispatch with the unit the objective selected, and no prose is parsed.

## Date

2026-12-24

## Context

A dispatch, an outcome and a verdict are records: digests, baselines and bindings that commands check. Agents read the same files as their instructions and reports. Issue #206 measured what that costs:

- About three quarters of what a worker read of its dispatch was the header. Its largest fields (the baseline of the worktree, the repairs already made) are read only by commands.
- About 80% of an outcome and more than half of a verdict was header. The orchestrators knew it and cut the output with their own `jq`, `awk` and `sed` filters, which often left out `judgment_required`.
- The notes that coordinators wrote were long paragraphs. They repeated the header and the standing rules, and the few facts the worker needed were inside them.
- The text the CLI adds never said what counts as finished for a test of missing behavior, and told a recheck to implement.

## Options

- **A: Tell agents to read less.** Orchestrators already did, each with another filter, and lost the judgments.
- **B: Take the fields out of the records.** Commands need them to refuse stale evidence and changed inputs, and issued records must keep working.
- **C: Give each reader a view, rendered from the record by its owner.** The record does not change. The view must say where the record is, and must not become a second source of truth.
- **D: Also refuse notes that are too long or repeat the header.** A length limit would stop valid recovery work, and judging prose is not a rule a machine can apply (ADR-020).

## Decision

**C.** The Assignment owns both views (`delivery/assignment/model/sheet.py`). They grant nothing and prove nothing, and no command reads them back.

- **A producer reads a task sheet.** `factory_assignment_context` returns it as plain text: the task, its details, how to finish, and where to work, with the approved files and decisions by path. `assignment context` keeps its JSON and adds `sheet`; `--text` prints only that. A reviewer's context and packet do not change, and `--text` refuses a reviewer.
- **An orchestrator reads a hand-off view.** `handoff read` validates exactly as `handoff validate` does, saves the complete validation in the assignment's scratch directory under a name with the attempt and digest, and shows from the same bytes the result, every exception the factory saw, the evidence once, what is left to judge and the whole report. It accepts nothing: `handoff accept` still revalidates against the saved file. `handoff validate` stays.
- **The CLI's own text says what finished means** (`delivery/ticket/model/units.py`). For a checkpoint or a retained verification, `## Task` leads, the coordinator's notes follow unchanged under `## Details`, `## Finish` says which proof this dispatch needs, what each status means, when to stop and when not, and `## Background (not your task)` comes last. Any other producer's notes are the task: they come first, then `## Finish`. A recheck says to change the unit only if its check fails because of a defect in it. The bound check is part of `## Finish`. The rules behind these words stay with the Assignment (`completion_requirement`, `partial_needs_check`, `SAFE_STOPS`, `HANDOFFS`), and publication asks the same ones.
- **Notes have a shape, taught by the dispatch template and not enforced:** one result, one rule per line, and nothing the CLI already writes.
- **`dispatch prepare` creates the scratch directory** it names, before it publishes. It refuses a symlink or a file in its place and never clears it.

## Results

Measured with the [instruction-evals](../.agent/skills/instruction-evals/SKILL.md) skill on 2026-12-24: twelve synthetic jobs, seven with traps seen in real runs and five written by a reviewer who had not tuned the text. *Before* is the record, the CLI's old text and long notes; *now* is the task sheet, the new text and notes in the template's shape. Tokens are the mean input of a whole job.

| Model | Runs each | Passed before | Passed now | Tokens before | Tokens now | Cost now |
|---|---|---|---|---|---|---|
| gpt-6-luna (worker seat), 7 tuned jobs | 42 | 33 | 42 | 131K | 47K | -59% |
| gpt-6-luna, 5 other jobs | 30 | 30 | 30 | 80K | 40K | -48% |
| claude-sonnet-5-5, all jobs | 36 | 35 | 36 | 72K | 47K | -47% |
| gpt-6.2-sol, all jobs | 36 | 36 | 36 | 110K | 45K | -60% |

- **The view alone saved tokens and showed no gain in results.** With only the view changed, luna passed 33 of the 42 tuned jobs, as before, with other failures. With the clearer text it passed 40, and with the notes' shape 42.
- **The gain is in specific defects, not in general ability.** Of luna's nine failures before, six were tests of missing code reported as unfinished, two edited a file to settle a contradiction instead of stopping, and one stopped rightly but did not name the missing file. The five other jobs passed 30 of 30 before and now.
- **The template works through a coordinator.** gpt-6.2-sol wrote each assignment from the same material with both templates, and luna carried them out. The whole old form passed 43 of 48 at 124K tokens, the whole new form 47 of 48 at 58K. With the new sheet and text for both, the old template's notes passed 45 and the new one's 47, so most of that difference is tokens. The median length of the notes fell from 710 to 310 words.
- **Old notes showed no clear loss.** Assignments in the old form passed 40 of 48 behind the new sheet, and old notes with the new text 45 of 48, against 43 of 48 before. These imitate dispatches issued before the update; no real one was resumed.
- **How to say "stop" needs care.** This is an observation from exploratory rounds whose jobs still changed, not a controlled comparison. When the text put the stop rule first, or told workers to stop for a missing input without saying how to look for it, workers stopped for records that were there and for the file they were to create. The text now says where to look, what is no substitute, and what is not an input.

The jobs are small, repeats of a job are not new jobs, the stops above were tuned on these jobs, and the submission command is a stub. The hand-off view has contract tests only: nobody has measured whether orchestrators decide better with it.

## Consequences

- Dispatch bodies differ from the previous release. Registered dispatches are never rendered again: a worker with an older one gets a sheet around its stored body. A preparation that an update interrupts between publishing and registering is refused (`original_mismatch`), as after ADR-020; a new attempt continues.
- Whoever adds a header field that an agent must act on has to add it to the view too. `tests/delivery/test_agent_views.py` covers what the views show today; it cannot know about a new field.
- Notes can still be long, or contradict the unit. The unit leads, and the worker is told to stop on a contradiction.
- The texts can be measured again with the [instruction-evals](../.agent/skills/instruction-evals/SKILL.md) skill. It runs paid models, so it is no test and no gate.
- Reviewers still read their dispatch as before. That is separate work.
