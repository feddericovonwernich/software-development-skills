# ADR-026: Closure accepts the approved tests committed over the reviewed revision

## Status

Accepted

## Date

2026-12-17

## Context

A retained verification (ADR-022) proves a slice with no product edit. Its GREEN binding's `revision` equals its `baseline_revision`, the approved commit of the previous slice. The approved test of the verified slice is a staged ADR-018 test artifact, so it is in no reviewed revision, and no implementation commits it.

The live VF-126 run on 6fb1603 reached a deadlock:
- The `cumulative` review must approve the last GREEN revision exactly (`gate/model/sequence.py`: "Cumulative review must independently approve the last GREEN candidate"). It approved 574f8f, the slice-01 commit that slice 02 retained.
- The coordinator then committed the approved test unchanged: 4b9379, a child of 574f8f that adds only `test_generators.py`.
- Closure (`cli/closure.py` `_delivery`) required the final revision to equal both the reviewed revision and HEAD. 4b9379 failed with "Final commit does not match review and checkout HEAD". Reviewing 4b9379 instead failed the cumulative rule.

The live VF-127 run on 6fb1603 showed the other side of the same gap. `closure check` passed with HEAD at the GREEN 98c1252 while the approved slice-02 test was untracked: `_delivery` checked only `git diff --quiet HEAD --`, which ignores untracked files. The coordinator committed the test (0414bbd) after closure, so the closed revision did not contain the approved tests.

Two decisions disagreed about one commit: the gate sequence requires the reviewed GREEN, and the delivery needs a commit holding the approved tests. Neither decision asked whether the final commit holds the approved tests.

## Options

- **A: Closure accepts a test checkpoint over the reviewed revision.**
  - Pros: the gate sequence stays strict, and the coordinator needs no new step. The cumulative review still approves the exact candidate that the GREEN evidence observed. The only bytes closure admits beyond the review are bytes an earlier review already approved, each compared with its approved state. Closure can also require the approved tests in every final commit, which refuses VF-127's untracked test.
  - Cons: the closure revision can differ from the reviewed revision, so the manifest's `revision` (HEAD) and its rounds' `revision` (as reviewed) differ. The closure's setup and behavior checks cite evidence observed on the reviewed revision with the approved tests in the worktree, not a run on the checkpoint commit itself.
- **B: The cumulative review may approve the checkpoint.**
  - Pros: closure keeps "final revision == reviewed == HEAD".
  - Cons: it relaxes the gate rule that the cumulative review approves the last GREEN candidate. The checkpoint has no GREEN of its own: the slice's GREEN evidence was observed on the retained revision. The rule would need an exception that knows about test artifacts, in the gate sequence, for a fact closure already gathers.
- **C: The verification commits the approved tests.**
  - Pros: the GREEN revision would contain the tests.
  - Cons: ADR-022 forbids it. A verification's `COMPLETE` needs no product or approved-test change; a commit of the tests is an approved-test change by a writer the review must be independent of, and the verification would no longer prove the unchanged retained candidate.

## Decision

A. TicketDelivery owns the decision in `delivery/ticket/model/checkpoint.py`. It is pure; `cli/_final_commit.py` gathers the Git observations, as closure already gathered the snapshot checkpoint's.

- `approved_test_decisions(current)` lists the verified test decisions whose tests the final commit must hold: `tests/ticket`, or each `tests/slice-N` in the approved plan's order. `tests/plan` approves no test bytes.
- `approved_tests(states)` merges their states in that order. A later slice's tests are approved on the candidate the earlier slices left, so its state of a path replaces theirs.
- The CLI derives each decision's approved state `{path: (mode, sha256) | None}` (`approved_state`):
  - a snapshot maps its paths to their retained artifacts;
  - a test patch (`technical_artifact` that `git apply` accepts) is applied in a temporary index to the revision the tests were approved on, and every path it changes takes the resulting blob, or None for a deletion;
  - an older retained test file names the paths whose committed blob holds its bytes in the approved revisions, as dispatch protection does.
- `final_commit(reviewed, revision, head, approved, clean, descends, changed, committed)` refuses, in order:
  - a final revision that is not HEAD ("Final commit does not match review and checkout HEAD");
  - tracked changes against HEAD ("Checkout has uncommitted changes to tracked files");
  - when HEAD is not the reviewed revision: a HEAD that does not descend from it ("Final commit H is neither the reviewed revision R nor a test checkpoint over it"); a changed path that is not an approved test ("Test checkpoint changes a path that is not an approved test: P"); and an approved path committed in other bytes or mode ("Test checkpoint differs from the approved tests: P");
  - on every final commit, the reviewed revision included: an approved test that is missing ("Approved tests are not committed in the final commit: P", which covers an untracked or ignored file at that path) or differs ("Final commit differs from the approved tests: P").

  It returns `{checkpoint}`.
- `closure_manifest` binds the checkout HEAD as `revision` for a reviewed commit, so `closure prepare` binds the checkpoint; a snapshot keeps its reviewed identity. Rounds keep their reviewed `revision`.
- `cli/closure.py` asks `final_commit` for the final implementation decision on the commit path. A separate documentation decision's commit is still compared exactly. The snapshot path is unchanged: it still accepts the approved snapshot or its content-preserving checkpoint.
- The gate sequence does not change. When the cumulative review binds another revision than the last GREEN, its refusal now names that GREEN and the route: "Cumulative review must independently approve the last GREEN candidate G, not R; commit the approved tests after the cumulative review". An independence refusal keeps its message.

## Consequences

- Positive: the VF-126 deadlock closes without a product edit, a relaxed gate or rewritten history. VF-128 (`tests/delivery/test_test_checkpoint.py`) verifies a retained candidate, approves the slice and cumulative reviews on the GREEN revision, commits the approved test unchanged, and closes. It fails on 6fb1603 with "Final commit does not match review and checkout HEAD".
- Positive: a closed revision always holds the approved tests. VF-127's closure with the approved test untracked at the GREEN is refused; it passed on 6fb1603. A checkpoint that also changes a product file, changes a test byte, adds an unapproved file, or does not descend from the GREEN is refused (VF-128's negatives). `tests/decisions/test_final_commit_decision.py` varies one fact at a time.
- Negative: closure reads every approved test decision's patch and the final commit's blobs, and applies each patch in a temporary index.
- Negative: a closure whose approved tests are absent from the final commit, which an earlier release closed, is now refused. Commit the approved tests unchanged and prepare the closure again.
- Limit: the checks of a checkpoint closure cite evidence observed on the reviewed revision. The checkpoint adds only bytes the verification ran with, but it is not run again.
- Limit: an older retained test file that is neither a patch nor a snapshot names no path when its bytes are in no approved revision; such a decision constrains nothing here.
