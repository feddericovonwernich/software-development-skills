## How to review

Review the whole version before deciding. Don't stop at the first problem, and don't stop because some proof is missing.

First write a coverage list. Go through the ticket, the plan and every contract document in the packet, and give every separate rule that is in scope for this decision its own line. Include rules that are only one clause of a sentence, such as limits, ordering, allowed file types, headers, or what must not influence a result. For each rule write:
- the rule and where it is written
- the test that would fail if the product broke it, or "none"
- a simple wrong product that would still pass, or "none found"

Then check each test from the other side: would a correct product pass it? Work out sizes, counts and fixture values instead of trusting their names.

Every rule without a failing test, and every test a correct product would fail, is a problem to report. When you find one, look for the same kind elsewhere.

Mark each problem **fix now** or **later**. Reject only if there is at least one "fix now". Don't report style or wording preferences. Finding nothing more is a good result. Say what you checked and what you couldn't check.

A problem is **fix now** only if you can give all three:
1. The sentence of the ticket, plan or contract it breaks, quoted.
2. Either an ordinary mistake that would pass every test in the packet, or a correct product that a test would refuse. An ordinary mistake is one a competent developer could make by accident. A product built to cheat the tests is not one.
3. The result at this stage: a broken requirement, leaked private data, lost data, or a false "pass".

Everything else is **later**, in one line each: unusual mistakes, extra variants of a case that is already tested, and gaps in the evidence that don't change the conclusion. When a privacy, security or data loss protection meets all three, never defer it. If it is unclear whether the owner asked for something, say so as a question for the owner.
