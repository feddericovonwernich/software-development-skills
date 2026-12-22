# Ticket handoffs

For the factory orchestrator and the ticket owner: ownership of a ticket attempt, its completion and blocked handoffs, and replacement. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Ticket ownership

For structured factory assignments initialize the pinned brief with `run init RUN TICKET --record RECORD --owner ID` using the assigned orchestrator. `assignment inspect-ticket` is read-only. After confirming the old writer cannot act, `herdr_ticket_spawn` reserves the replacement and transfers an existing brief before starting the agent. If interrupted, reconcile the claim, workspace, prior reports and `run resume-check RECORD` first. For a missing transfer only, use `factory --root DELIVERY run handover RECORD --attempt N --owner ID --dispatch-sha256 SHA` with the latest replacement and independently retained dispatch digest. Never resend a claim. The transfer checks the original repository, branch, base and locator and records the report boundary. `owner` in resume output is active; the brief retains the original owner and ordered `ownership` dispatch digests. Never edit old reports or assign a ticket orchestrator to any worker or reviewer lane.

## Reconcile a ticket handoff

For factory ticket handoff use `assignment reconcile-ticket FACTORY_RUN RUN TICKET --attempt N --dispatch-sha256 SHA --outcome-sha256 SHA` against the planning root. Supply independently retained factory-index digests, not hashes inferred from current files. Omit the outcome digest only while awaiting an original. Require `status: COMPLETE` or `BLOCKED` and matching identity. A matched outcome is not a gate decision.

The Done transition pins the verified report digest on the ticket and retains the factory closure manifest. After Done, the dispatched ticket owner runs `factory --root WORKTREE assignment submit-ticket RECORD --body FILE` with a Markdown summary without frontmatter. The CLI rechecks that same closure and report before publishing the assigned planning outcome. Retry only the same summary after an interrupted publication; reconcile any conflicting original.

## Blocked ticket handoff

The current factory-assigned ticket owner names the blocker, impact, missing proof and next decision in the body. Use the pinned checkout and current attempt:

```sh
"$F" --root "$WORKTREE" assignment block-ticket "$RECORD" --attempt "$ATTEMPT" \
  --body blocker.md --evidence captures.json
```

`--evidence` takes a JSON array of capture records; omission means `[]`. The command publishes and links the immutable BLOCKED verification report in delivery **before** publishing the assigned BLOCKED outcome in planning. It does not transition the ticket, clear holds or authorize replacement. A failed report must not be bypassed with a manual outcome.

The handoff must pair with the planning ticket, because nobody can change the status once the owner is released (ADR-036). Before production, leave the ticket `Ready`: the report binds its unchanged bytes. After start, record the blocker in Implementation Handoff or Notes, as Markdown, and run `ticket transition SLUG ID --to Blocked --authorize --reason TEXT` from the planning checkout **first**. Otherwise `block-ticket` refuses with `blocked_status` and publishes nothing. Blocking or finishing a ticket refuses a body that holds patch text at the margin, such as `+- ` lines (`patch_text`), fenced or not: write the lines themselves, or quote a diff indented, as in a fenced code block under a list item (ADR-039). A replay after interruption checks exactly what resumption will: a report linked before production finishes only on the Ready ticket whose bytes it binds, and one linked after start only on the Blocked ticket. Before such a report, `block-ticket` retains the bound bytes as `preflight-ticket-SHA256.md` in the delivery root, so an edited ticket can be restored from that file. A handoff an earlier build published has no such copy: recover the bytes from Git or the coordination history (`factory archive inspect RUN`), or keep the ticket held. While a report revision is published but not linked, the owner may not move the ticket to In Progress. Once its BLOCKED handoff is linked, the owner also publishes no further report revision and registers no round, since either would outdate the handoff. Only a replacement owner, after handover, continues the ticket. Only the report `block-ticket` writes for the owner's own attempt, dispatch, launch claim and outcome is a handoff. A factory ticket's BLOCKED report published by hand may not carry those fields. A standalone run's BLOCKED report, which may link a worker outcome, is never a handoff. A replay finishes a handoff published before an interruption, linked or not, as it was admitted: a hold resolved since then does not reopen whether the ticket may block.

The two writes are not a transaction. On error or interruption inspect the brief, report, claim and exact outcome before retrying. If only the report step succeeded, resume with the same owner, attempt, body and evidence; preserve the original. Reconcile an existing outcome instead of overwriting it. Stop on conflicts or uncertain ownership. Verify both originals and retain the outcome digest independently before scheduling.

## Reconcile a handoff an earlier build left In Progress

Builds before ADR-036 let a started ticket's owner publish its BLOCKED handoff without the Blocked transition. Once that owner is released, `ticket transition` refuses everyone (`execution_stale`), `schedule check --resume-journal` refuses the In Progress ticket (`invalid_resume`), and a reset request waits (`reset_held`). Never reopen the owner, edit the status or send it another launch. After [accepting the handoff](scheduling.md#coordinator-journal), the scheduling owner records the status the handoff already established:

```sh
"$F" --root "$PLANNING" ticket reconcile-blocked "$SLUG" "$ID" --authorize --reason "$RECORDED_REASON"
```

The reason must already be in the ticket body. The ticket identity is checked as for `ticket transition --to Blocked`, so add `--allow-pi` for separately authorized PI work. The command takes scheduling ownership and the pinned delivery. It requires all of the following:
- the journal's latest attempt has an accepted BLOCKED handoff;
- its outcome, report, claim and brief still match their digests;
- the report was published after start;
- the owner's execution is closed;
- writer reconciliation returns `proceed`, with no live or ambiguous writer, pending retry or unresolved effect.

It changes only the status scalar, In Progress to Blocked. It does not consult the current objective, so it also works after an approved reset, and it never consumes, repeats or invalidates one. It rewrites no original, journal entry or pin. A repeat returns `changed: false`.

`drift` lists every metadata key and section that changed since the attempt started the ticket, as the coordination history retained it at the transition to In Progress, other than the status. Implementation Handoff and Notes, optional or not, may only grow: a line may be added or extended, as after the template's "Blocker details" bullet. A changed or removed line in them is drift too. `note_additions` lists every line they gained. Without a retained start the last commit stands in, and `drift` says so. Drift is reported, not refused: confirm each change and each addition is in scope before replacement. The coordination history archives the ticket, outcome and report bytes under `ticket reconcile-blocked`.

Then continue with [blocked replacement](#blocked-replacement) on the same pin and worktree. [After an upgrade](../recovery/upgrades.md#reconcile-a-blocked-handoff-left-in-progress) gives the whole order.

## Blocked replacement

A published `BLOCKED` handoff can precede the start checkpoint. Leave that ticket `Ready`; use the same replacement commands below, never a second fresh launch. The CLI requires the unchanged ticket recorded by `block-ticket` and no delivery rounds beyond preflight inputs. After start, keep the planning ticket `Blocked`. Neither path authorizes work until the old writer is inactive, the blocker is resolved and preflight and authorization are renewed.

Refresh the scheduling snapshot. With the managed journal, save `journal reconcile` as in the [coordinator journal](scheduling.md#coordinator-journal) and run `schedule check MANIFEST --ticket ID --resume-journal ID` against the planning checkout. Repeat `--resume-journal` for each selected Blocked ticket. This reads the latest accepted attempt and applies the same blocked checks without copying digests.

For a prior unmanaged index, save the following `assignment reconcile-ticket` result in ignored factory scratch and check the entire selection against the planning checkout:

```sh
"$F" --root "$PLANNING" assignment reconcile-ticket "$FACTORY_RUN" "$RUN" "$ID" \
  --attempt "$ATTEMPT" --dispatch-sha256 "$DISPATCH_SHA" --outcome-sha256 "$OUTCOME_SHA" \
  > "$RECONCILIATION"
"$F" --root "$PLANNING" schedule check "$MANIFEST" --ticket "$ID" \
  --resume-blocked "$RECORD" "$ATTEMPT" "$DISPATCH_SHA" "$OUTCOME_SHA"
```

Repeat `--resume-blocked` once per selected Blocked ticket. Use its canonical factory `delivery.json`, current owner attempt and independently retained dispatch and outcome SHA-256 values. The check verifies the pin, repository and branch, current ownership, original launch claim, matched BLOCKED outcome, blocked report, run reconciliation and planning `ticket validate --resume`. It does not reserve capacity, prove inactivity, resolve a blocker or authorize a replacement.

After success and independent authorization, use the scheduling owner's pane and a Markdown instructions body **without frontmatter**. Do not draft or write the dispatch.

```sh
"$F" --root "$PLANNING" assignment prepare-replacement "$ID" \
  --reconciliation "$RECONCILIATION" --manifest "$MANIFEST" --body "$BODY"
```

The command repeats the selected ticket's scheduling and blocked checks against the saved reconciliation and linked `block-ticket` report. It preserves the factory writer, pin, repository, branch and base, names the new owner after its attempt (`<ticket>-owner-<attempt>`, returned as `orchestrator`), and publishes the next assignment with the verified predecessor outcome digest. Retain the returned dispatch digest before launch. Publication neither claims the launch nor transfers ownership. After interruption retry identical inputs only while unclaimed; a conflicting original, claim, outcome or drift requires reconciliation. Inspection and handover recheck the predecessor. Only resume In Progress after the Blocked Gate and preflight pass; never relabel Ready.

**Prior-answer exception only:** Instead of `prepare-replacement`, select the exact authorized prior question/answer sequence that still applies, not simply the newest answer. For a Blocked replacement include `resume_outcome_sha256` from the retained index (and `pi_authorized: true` only for separately authorized PI work). Leave out `orchestrator` and `assignment`: the factory names the new owner as `prepare-replacement` would and returns it as `orchestrator`; a draft that names another is refused. Do not copy question or answer digests into the draft. Publish the complete replacement Markdown draft **once** via:

```sh
"$F" --root "$PLANNING" question bind-answer "$RECORD" "$SEQUENCE" --dispatch-draft replacement.md
"$F" --root "$PLANNING" assignment inspect-ticket "$FACTORY_RUN" "$RUN" "$ID" --attempt "$NEXT"
```

Binding verifies the selected originals and generates the `answer_binding` object in dispatch frontmatter. Inspection rechecks that binding; it does not judge applicability, reserve a launch or transfer ownership. Stop on mismatch and obtain any missing decision. For this exception verify the inspection digest against the saved binding result and use the successful `assignment inspect-ticket` JSON as `journal pin` input before reservation and handover.
