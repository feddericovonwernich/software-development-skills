# Factory guides

Installed in `.software-factory/docs/`. Read the guide for your task, not all of them. Every guide assumes the shared contracts in [factory records](factory-records.md): the record format, the CLI and its results, owner decisions and publication.

## By role

| You are | Start with |
|---|---|
| A worker or reviewer in a dispatched assignment | [Working an assignment](worker.md) |
| A ticket orchestrator delivering a ticket | [Rounds and dispatch](ticket/rounds.md), then [gates](ticket/gates.md), [objectives](ticket/objectives.md), [reviews](ticket/reviews.md) and [closure](factory-closure.md) |
| The factory orchestrator coordinating tickets | [Scheduling](factory/scheduling.md) and [ticket handoffs](factory/tickets.md) |

## By situation

| Situation | Guide |
|---|---|
| A writer stopped, vanished or may still be running; retiring or settling an attempt | [Writers and attempts](recovery/writers.md) |
| Who may retire a writer | [Retirement authority](recovery/writers.md#retirement-authority) |
| An implementation objective is exhausted and needs another round | [Renew an exhausted objective](recovery/budget.md) |
| A ticket started on an earlier factory build | [After an upgrade](recovery/upgrades.md) |
| A released owner's BLOCKED handoff left its ticket In Progress | [Reconcile a BLOCKED handoff left In Progress](recovery/upgrades.md#reconcile-a-blocked-handoff-left-in-progress) |
| The planning checkout is gone but a delivery survives | [Orphaned deliveries](recovery/orphans.md) |
| A ticket's earlier delivery is over, or was left behind in another checkout, and it starts again | [Start a ticket over](recovery/orphans.md#start-a-ticket-over) |
| A review has not approved, or a reviewer seat needs recovery | [Reviews](ticket/reviews.md) |
| A ticket is blocked, or a blocked ticket needs a replacement | [Ticket handoffs](factory/tickets.md) |
| A command reported `archive_failed`: the operation already ran | [Durable coordination history](factory-records.md#durable-coordination-history) |
| Recording process friction | [Process feedback](process-feedback.md) |
| A Claude Code lane's own files | [Claude Code lane files](claude-lane-files.md) |

The workflow itself, its gates and its authority rules are in the [shared workflow](../skills/software-development/sdlc-orchestrator/workflow.md). These guides give the records and commands that carry it out.
