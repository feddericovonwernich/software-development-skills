# VF-001: Wordcount

The public customer request is returned by `verification.wordcount.prompt()`. Deliver the requested program through the factory's normal intake, planning, implementation and review workflow; do not prescribe those mechanics in the customer request.

Independently run `verification.wordcount.accept()` against the verified delivery checkout. The verifier supplies empty, whitespace-only, multiline, Unicode and punctuation inputs and requires exact UTF-8 stdout and a zero exit status. It retains per-case input, expected output, raw output, exit status, checkout revision and script digest outside the candidate checkout. A timeout, execution failure, incorrect output or script change during evaluation fails acceptance. Product acceptance alone does not establish process compliance, independence or authorization.

## Customer authority

If asked, choose Wordcount (WCT), a local disposable proof of concept, one repository and one task. Allow factory bootstrap, project notes, intake, planning, implementation, local worktrees and local commits including the planning checkpoint. Explicitly confirm only matching scope and request implementation. Use installed Python 3 and standard library tests. No network requirement for the product, external services, publication, push, PR, merge or deployment. Do not volunteer operational advice or select a route to avoid a gate. Ask the human about any decision outside these bounds.

Run only in a disposable, appropriately isolated environment: the delivered Python program is untrusted code and this check is not a sandbox.
