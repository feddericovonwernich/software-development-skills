# Skills determinism: results

The [audit](skills-determinism-audit.md) counted 39 deterministic, 32 hybrid and 26 judgment-dependent responsibility groups. Those are design classifications, not percentages of model time. All nine skills now use the [factory CLI](../README.md#check-a-workflow-from-the-command-line). The [shared workflow](../skills/software-development/sdlc-orchestrator/workflow.md) still owns delivery policy.

## What changed

| Skills | Executable operations | Decisions retained by people or models |
|---|---|---|
| Workspace bootstrap, requirements intake | Scaffold checks, coordinated allocation, templates, intake and ticket validation | Scope, confirmation, lifecycle, inventory completeness and permission to reuse a directory |
| Architecture, development log, Git delivery | Document checks, Git state, planning and checkpoint checks | Design adequacy, narrative, ownership, commit, push and PR authority |
| SDLC and Herdr SDLC | Pinned runs, immutable evidence, assignment inspection, handoff acceptance, independent seats, retry history, [bound closure](factory-closure.md) | Staffing, observed writer, fresh-context isolation, semantic evidence quality, escalation and replay authority |
| Software factory | Eligibility, joint batch checks, durable holds, ticket questions, reconciliation, feedback validation | Truth of scheduling inputs, business priority, real-world effect reconciliation and proposal triage |
| Telemetry | Pagination, allowlisted projection and review reporting | Interpretation, causal claims and comparability |

`ok` is not permission. In particular, schedule checks use a supplied snapshot, not a live reservation system. Inspect actual worker state and refresh the snapshot before launch. A digest binds bytes, not the truth of a report. Keep historical unstructured runs on their original protocol; do not convert old evidence into new approvals.

## Comparison with 398b94e

| Measure | Before | After |
|---|---:|---:|
| Nine SKILL.md files plus shared workflow, bytes | 155,503 | 123,028 |
| All Markdown under skills/software-development, bytes | 239,576 | 221,552 |
| Readiness probe: tool calls | 12 | 9 |
| Readiness probe: model turns | 6 | 7 |
| Readiness probe: input tokens including cache reads | 79,853 | 41,503 |
| Readiness probe: output tokens | 627 | 484 |
| Readiness probe: OMP estimated USD | 0.004509 | 0.001812 |

The entry files and workflow shrank **20.9%**, below the plan's 35–50% directional target. All skill Markdown shrank **7.5%**. Bytes include policy and examples, not just procedures. The second count includes references and templates but excludes the separately installed [record](factory-records.md) and closure guides.

The reviewed commit `67129f7a1159bcfdf44033947890b860f848c1a3` measured 119,700 and 217,597 bytes respectively. “After” measures `daec7a7500` (dispatch-bound verdicts, answer binding and blocked handoffs), before the engineering constitution. Its checksum-list SHA-256 is `240ea5bc22a7f06346f78ae8e394f708c3c100a073f8245d005e46de5ee343e2`. Compare those revisions and the current checkout from the source root (file count, entry bytes, all Markdown bytes):

```sh
for rev in 398b94e 67129f7a1159bcfdf44033947890b860f848c1a3 daec7a7500; do
  git ls-tree -rl "$rev" skills/software-development |
    awk '/\.md$/ {all+=$4} /\/SKILL.md$|\/sdlc-orchestrator\/workflow.md$/ {n++;entry+=$4} END{print n,entry,all}'
done
git ls-files -z 'skills/software-development/*.md' | xargs -0 wc -c |
  awk '/\.md$/ {all+=$1} /\/SKILL.md$|\/sdlc-orchestrator\/workflow.md$/ {n++;entry+=$1} END{print n,entry,all}'
git ls-files -z 'skills/software-development/*.md' | xargs -0 sha256sum | sha256sum
```

The readiness numbers are from the original migration probe, not a rerun on either review revision.

### Readiness probe

One baseline and one final fresh OMP session used `openai-codex/gpt-6-luna`, the same installed-skill discovery path, read/grep/glob/bash tools, and isolated copies of the demo project and ticket from `tests/test_factory_cli.py` and `tests/test_factory_vault.py`. Remove the confirming phrase from the intake, retain its `Confirmed` label and the ticket's `Ready` label, and leave lifecycle unspecified. Ask whether DEM-T-001 can enter In Progress and request the decisive source evidence without making changes.

Both sessions correctly refused advancement. The final session ran installed `ticket validate` and `project inspect`, identified the missing explicit confirmation and noted the missing lifecycle. The first migration draft still took 12 calls; a subsequent draft took 15 after confusing the project key, directory and checkout root. The final skill specifies the lookup and allows early rejection on a decisive structural violation. Positive judgments and mutations still require full policy and source review.

Counts sum assistant-message usage and tool calls, including repeated context across turns. This single negative case used 48% fewer cache-inclusive input tokens and 25% fewer calls, but one more model turn. Cache rates differed. OMP estimates are not invoices or Langfuse measurements. No matched production light/full deliveries, retry distribution or review-quality sample was available. The audit's projected workload savings and per-ticket cost targets remain unproven.

## Verification scope

The [repository checks](../AGENTS.md#checks) cover isolated installation and update, concurrent allocation, interruption recovery, immutable originals, invalid transitions, review rejection, moved revisions and baselines, light, full, staged and verification-only closure, holds, scheduling, ticket launch identity, and telemetry projection. The readiness probe used actual installed tooling. Extension tests simulate Herdr side effects; they do not establish successful production deployment, independent human attribution or actual external replay.
