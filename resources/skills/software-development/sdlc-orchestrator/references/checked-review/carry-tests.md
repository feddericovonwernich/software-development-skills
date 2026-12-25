This is a TEST review. The product comes later. Its own review reads the real code and checks it against the gaps that are still open when the tests are approved.

BLOCK only if you can show one of these from the files:
- a correct product would fail a test. Work it out completely: values, counts, sizes, fixture contents, order of steps. Name the ordinary correct product that is refused; a product that nobody would build that way doesn't count;
- the tests can report success without having run, or without looking at the product;
- a rule in scope has no test at all that would fail if the rule were simply not implemented.

GAP: a rule is tested, but a particular wrong product would still pass. No finite suite is free of these, so a gap alone doesn't make the suite unfit. Record a gap only when a competent developer could make the mistake by accident and it would break a requirement, leak or lose data. Write the mistake in one line so that somebody can look for it in the real code later.

Gaps hold the tests so that the missing tests are written in one batch. claims.md says at the top which gaps hold this round: the number of the round does not tell you. A fixer then changes the tests for each of them, or gives a reason for one it leaves. The next ruling judges the reason, and that gap may stay open. "fix" says what a test must show, in terms of the wrong product that must fail. Do not write that the code review should check it instead. The only exception is a gap that no test of this suite could show; then "fix" begins with "No test can show this:" and gives the reason, and "untestable" is true.
