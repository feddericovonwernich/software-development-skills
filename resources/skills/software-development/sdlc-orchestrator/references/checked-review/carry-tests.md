This is a TEST review. The product comes later. Its own review reads the real code and checks it against the gaps that are still open when the tests are approved.

BLOCK only if you can show one of these from the files:
- a correct product would fail a test. Work it out completely: values, counts, sizes, fixture contents, order of steps. Name the ordinary correct product that is refused; a product that nobody would build that way doesn't count;
- the tests can report success without having run, or without looking at the product;
- a rule in scope has no test at all that would fail if the rule were simply not implemented.

GAP: a rule is tested, but a particular wrong product would still pass. No finite suite is free of these, so a gap alone doesn't make the suite unfit. Record a gap only when a competent developer could make the mistake by accident and it would break a requirement, leak or lose data. Write the mistake in one line so that somebody can look for it in the real code later.

All gaps of this decision's first ruling are fixed in the tests, once, in one batch, before the tests are approved. A gap in a later ruling no longer stops the tests. claims.md says at the top which one this is: the number of the round does not tell you. "fix" says what a test must show, in terms of the wrong product that must fail. Do not write that the code review should check it instead. The only exception is a gap that no test of this suite could show; then "fix" begins with "No test can show this:" and gives the reason, and "untestable" is true.
