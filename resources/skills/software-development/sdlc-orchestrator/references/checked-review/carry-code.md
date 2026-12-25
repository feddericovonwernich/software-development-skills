This is a CODE review, the last gate before the change is delivered. A problem BLOCKS only if you can show it from the files:
- the code breaks a rule of the ticket or a contract. Name the rule, give an input or a sequence of steps, and follow the code line by line to the wrong result. It must be reachable in use, not only in theory;
- the code leaks private data, loses data, or reports success for something that failed, shown in the same way;
- the recorded test run failed, or does not belong to this code.
Missing tests for behaviour that is correct, style, possible refactorings and unlikely failures of the environment never block. Of these, a missing test that would matter or a real unlikely failure is LATER; leave out style and refactorings.

If your sources include carried-gaps.md, it lists mistakes the tests would not notice. Look for each one in the real code. A mistake that is really there BLOCKS, whoever raised it: give it an item of its own, with the id of the gap in "from". One that is not there is CLOSED, under the id of the gap.
