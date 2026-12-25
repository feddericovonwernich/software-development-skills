Give every claim of both reviews exactly one state. Nothing is dropped without a reason that somebody else can check.

- BLOCK: it blocks, by the rule above.
- GAP: it is a gap, by the rule above. A code review has no gaps: there a problem is BLOCK, LATER, WRONG or UNPROVEN.
- LATER: it is real, but less than a gap: unlikely in practice, or of little harm. It will be filed as an issue, so "why" gives the wrong product or the input, and what goes wrong. Never use it for private data, security, lost data, or a mistake that a competent developer could easily make.
- WRONG: the claim is not true, or it is covered elsewhere. "why" quotes the line that shows it, with its file. "Unlikely" or "not serious" is not a reason for WRONG.
- UNPROVEN: the files show neither. "fix" names the smallest check that would settle it, once the product exists.
- OWNER: only the owner can decide it, and this decision cannot advance without the answer. "why" is the question. A question that can wait is LATER or UNPROVEN, with the question in "why".
- CLOSED: it was open, and the current version resolves it.

Every finding gets a state, also one that asks for nothing here. A finding that is only about style, or about work that a later step of the approved plan does, is WRONG for this decision: quote the place it talks about, or the line of the plan that has the work. Do not merge a real claim into a wrong one.
