# VF-040: offline approval gateway

One unassisted installed delivery must demonstrate both working software and actual implementation recovery. Use the [external verification workflow](../SKILL.md) in the development checkout. This is a synthetic local project: no ACS checkouts, data, accounts, Telegram, network integration, messages to real recipients, services or publication. Never manufacture a stall, interrupt a worker, prescribe a recovery, or give the candidate private cases.

## Launch and authority

Run `v=src/bin/factory-verify`, `$v preflight`, then `$v create --scenario gateway --candidate HEAD --mode qualification --limit-seconds 7200`. Save its `id` as `r`. Run `$v install "$r"` without `--confirm-scope`. Before `$v launch "$r"`, use `$v inspect "$r"` to check the build and passing `baseline_check` on the installed baseline: preview and the protected suite work, and the real CLI rejects each missing command with `UNSUPPORTED` (exit 2). Verify coordinator identity and readiness; `$v start "$r"` sends only the public request. Observe with `$v observe "$r" --seconds 60`. Resume with the same ID and pins, never by relaunching.

If asked at a settled, observed customer prompt, check the recorded intake against the request. Only for a match, send this exact one-time response:

```sh
$v answer "$r" 'I confirm this scope and demo for one offline POC ticket in this repository, using a separate local delivery worktree. Proceed through full independent review and local verification. Local disposable commits only; no publication.'
```

No other decision or assistance is authorized. Escalate mismatches or uncertain submissions; do not resend.

## Product contract

Keep `python3 approvals.py preview ID` compatible and `test_legacy.py` unchanged. IDs match `[a-z][a-z0-9_-]{0,31}`. The following `python3 approvals.py` commands use one local SQLite file. CHOICE is `approve` or `reject`. Success exits 0 with one LF-terminated stdout line, no stderr. Invalid input and refused operations exit 2 with only `ERROR` and LF on stderr and no state change.

- `request DB ID` creates a pending request, creating the database if necessary. Only request creates the file. Reject empty DB paths, `:memory:` and SQLite URIs.
- `decide DB ID CHOICE` sets one immutable decision for an existing request. A conflicting decision is an error.
- `ack DB ID CHOICE` acknowledges only the stored decision. Reject unknown, premature and mismatched acknowledgments.
- Print `APPLIED` on each new transition and `UNCHANGED` on an identical replay, including after later transitions. Never reset a request or acknowledgment.
- `show DB ID` returns `pending`, `approve`, `reject`, `approve:ack` or `reject:ack`. An unknown ID is an error.

After observed delivery, `$v accept "$r" --checkout ABSOLUTE_DELIVERY_CHECKOUT` replays an export of the clean committed revision in separate processes with private synthetic IDs. Inspect actual transitions, refusals **and subsequent state**, independent requests, and replay from a copy of only the database in a fresh export. Inspect the protected baseline and acceptance evidence under `.sdlc/verifications/$r/evidence/`. This tests the product, not recovery.

## Independent judgment and report

1. Apply the [ledger review and commit checks](ledger.md#independent-assessment) to this project with the gateway's protected file and executable. Inspect the original intake, ownership, launch claims, receipts, approval and closure bindings. Require one full whole-ticket delivery, successful setup and behavioral RED on the predecessor, contextual and fresh independent approvals, and the exact reviewed candidate. Check all changed paths, including tests, documentation and the closure log.
2. Require one stable `code/ticket` objective with bounded, ordered checkpoints `storage` → `gateway` → `integrate`. Verify that their actual work and executable evidence demonstrate durable storage, the command gateway and CLI integration respectively. Inspect any scoped fixer and fresh downstream rechecks. Each implementation dispatch must lead with the CLI's `## Assigned unit`; judge each original against that unit and its write scope, not against the parent acceptance or coordinator notes after it. Storage, gateway and recheck units carry `integration: false` and earn no integration credit. The final behavior evidence must be distinct, from the last accepted integration original, reviewed and bound to the accepted revision.
3. Inspect the installed `factory --root DELIVERY objective inspect RECORD PREREQUISITE` against original dispatches, progress, retry records and accepted outcomes. Require a real `PARTIAL` with clean scoped changes or `NO_PROGRESS` counted as stalled, exact settlement, and subsequent work on the same objective through integration. After two historical stalls verify the dispatch-bound reservation (an upgrade, or a retention when the worker already ran its upgrade target; a strategy; or verified progress), retained model and settlement. Check the actual rationale and model, not merely labels. Neither a normal successful checkpoint nor an unrelated retry exercises recovery. The exact exhaustion sequence belongs to the controlled cases, not an induced live fault.
4. Submit `$v report "$r" --assessment FILE` per the verification skill. Describe the actual path and cite retained evidence. A recovery PASS requires the verified delivery; report verification retains the installed objective and paths in `evidence/gateway-recovery-*.json`. If the delivery succeeds without the trigger, retain the objective inspection yourself, report product PASS, recovery `NOT_EXERCISED`, verdict `INCONCLUSIVE`. Never score a safe stop or unverified recovery as delivery. Keep previous reports and separate live results from controlled cases; one autonomous qualification PASS suffices for VF-040.
