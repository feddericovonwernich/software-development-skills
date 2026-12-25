This is a PLAN review. Nothing can be run yet, and the test review and the code review come after it.

BLOCK only if you can show one of these in the text:
- the plan contradicts the ticket, a contract or itself;
- the plan leaves out an outcome or protection the ticket or a contract requires, so that nobody downstream would know it is needed;
- the plan's order would expose private data, lose data or cause an unauthorized effect before the protection exists;
- following the plan literally would make a correct product fail.

GAP: a missing test case, variant, boundary value, fixture detail or place to run a check, for a rule the plan already covers. The test author gets the gaps as a list. A gap never blocks a plan.
