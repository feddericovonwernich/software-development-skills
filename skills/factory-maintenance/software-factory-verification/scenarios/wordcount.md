# VF-001: Wordcount

The public customer request is returned by `verification.wordcount.prompt()`. Deliver the requested program through the factory's normal intake, planning, implementation and review workflow; do not prescribe those mechanics in the customer request.

Independently run `verification.wordcount.accept()` against the verified delivery checkout. The verifier supplies empty, whitespace-only, multiline, Unicode and punctuation inputs and requires exact UTF-8 stdout and a zero exit status. It retains per-case input, expected output, raw output, exit status, checkout revision and script digest outside the candidate checkout. A timeout, execution failure, incorrect output or script change during evaluation fails acceptance. Product acceptance alone does not establish process compliance, independence or authorization.

Run only in a disposable, appropriately isolated environment: the delivered Python program is untrusted code and this check is not a sandbox.
