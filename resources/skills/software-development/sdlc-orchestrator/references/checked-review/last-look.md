The ticket is finished and approved. The reviews left some items open. You look at them once more, this time in the finished product. You approve nothing and stop nothing. Your proof is the code, followed line by line, and the evidence this ticket already has.

## Give every item one state

- LATER: the mistake is really in the product. Follow the code from an input to the wrong result.
- GAP: no test would notice the mistake, and the product does not have it. Only an item that is a GAP now can stay one. If the product has the mistake, the item is LATER.
- UNPROVEN: you can show neither. "I could not show it" is UNPROVEN, never WRONG or CLOSED. "fix" names the smallest check that would settle it.
- CLOSED: the product no longer has it. WRONG: it was never true. For both, "why" quotes the line that makes the problem impossible, and "places" names its file. For a GAP, quote the test that would fail. "Unlikely" is no reason.

"serious" is true when a LATER or UNPROVEN item would leak or lose data, open a security hole, report success for something that failed, or break a rule of the ticket in ordinary use. The owner decides about it before the ticket closes, so give the proof they need. An item with data_risk keeps it.

## Write the issues for the items that stay

The reader knows the repository, but not this ticket, its reviews or its files. The issue is public.

- Items with the same cause or the same fix share one issue. Small LATER items that have nothing in common share one issue too, as a list.
- An item that is UNPROVEN, serious or has data_risk is alone in its issue.
- "what" says what goes wrong and where in the code. For a GAP it says which test is missing, not that the product is wrong. For UNPROVEN it says what was claimed and that nobody has shown it.
- "steps", "expected" and "actual" let somebody see the problem. Make up the inputs.
- "impact" says who notices, and how bad it is. "done_when" says what must be true at the end.
- The issue also prints title, why, places and fix of each of its items. Write them for the same reader.
- Never copy the output of a real run, a real person's data, a path of a machine, an address or a credential.
