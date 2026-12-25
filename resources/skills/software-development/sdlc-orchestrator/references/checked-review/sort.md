Give every claim of both reviews exactly one state. Nothing is dropped without a reason that somebody else can check.

- BLOCK: it blocks, by the rule above.
- GAP: it is a gap, by the rule above. A code review has no gaps: there a problem is BLOCK, LATER, WRONG or UNPROVEN.
- LATER: it is real, but less than a gap: unlikely in practice, or of little harm. It will be filed as an issue, so "why" gives the wrong product or the input, and what goes wrong. Never use it for private data, security, lost data, or a mistake that a competent developer could easily make.
- WRONG: the claim is not true, or it is covered elsewhere. "why" quotes the line that shows it, with its file. "Unlikely" or "not serious" is not a reason for WRONG.
- UNPROVEN: the files show neither. "fix" names the smallest check that would settle it, once the product exists.
- OWNER: only the owner can decide it, and this decision cannot advance without the answer. "why" is the question. A question that can wait is LATER or UNPROVEN, with the question in "why".
- CLOSED: it was open, and the current version resolves it.

Leave out only praise, statements of what was checked, and notes about work that belongs to a later step by the approved plan. Do not merge a real claim into a wrong one.
