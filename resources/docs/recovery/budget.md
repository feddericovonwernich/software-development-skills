# Renew an exhausted objective

For the scheduling owner, with the human owner's decision. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

A reset renews the ordinary attempts, strategy and capability reservation for **one** exhausted implementation prerequisite. The scheduling owner must first accept and reconcile the current managed `BLOCKED` handoff, establish writer inactivity and clear uncertain effects. Keep scheduling ownership for the decision. From the planning checkout:

```sh
"$F" --root "$PLANNING" retry reset-request "$RECORD" "$PREREQUISITE" --reason "$REASON_FILE" --recovery-plan "$PLAN_FILE"
# Present data.form through the coordinator's native ask (see factory-records.md, Owner decisions). Only after affirmative approval:
"$F" --root "$PLANNING" retry reset-apply "$RECORD" "$PREREQUISITE" --request "$REQUEST"
```

Use short plain-text files. The request digest binds the specific delivery, product, ledger, plan and owner session. A chat reply, edited prompt, denial, cancellation or command-line flag is not approval. If state changes, reconcile before proposing another round. After an uncertain apply, inspect the ledger and repeat only the identical apply; it cannot grant another round. The local native session and Herdr are trusted records, not an isolation boundary against another process with the same OS privileges.

`retry inspect` reports `round`, `roundStalls`, `strategiesUsed` and `upgradesUsed` separately from `totalStalls`, `historicalStrategies` and `historicalUpgrades`. Earlier ledgers begin in round 1. A retained model at the policy ceiling can use the capability slot for a fresh diagnosis without another model increase, and so can a lane whose seat already runs its harness's upgrade target, in any round: reserve it as `retained` with its `--seat`. A capability reservation no dispatch has taken can be withdrawn with `retry record --disposition withdrawn --reason TEXT` for its assignment and attempt; the slot comes back, and the next reservation names another attempt. Recheck scheduling and use [blocked replacement](../factory/tickets.md#blocked-replacement); never relaunch a closed assignment or change pins, tests, gate requirements or external authority.
