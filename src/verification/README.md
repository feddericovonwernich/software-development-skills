# The external verifier

`src/bin/factory-verify` and this package drive live and offline verification of an installed factory. Never installed. Before planning, running or diagnosing a live verification, load [software-factory-verification](../../.agent/skills/software-factory-verification/SKILL.md).

- The exercise framework (`core`, `exercise`, `live`, `delivery`, `acceptance`, `report`, `controlled`, `harness`) sits at the top.
- Live scenarios, each registered in `exercise.SCENARIOS`, live in `scenarios/`; offline generators of historical predecessor state in `fixtures/`.
- Shared helpers live in `processes.py` (Git, Herdr and other commands), `qualify.py` (checks that a run qualifies) and `reviews.py` (what the originals of a review round decide, by a ruling or by the verdicts, without asking the factory). `delegates.py` checks that each answer of an owner's delegate has a delegation that covers it. A module uses only another module's public names.
