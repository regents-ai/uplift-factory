# Uplift Factory Formal Verification & Trajectory Conformance

Machine-checked TLA+ models (`FactorySpendLease.tla`) for `SpendJournal` budget caps,
orphan Colab VM reaping, and `OrderBridge` fenced delivery, plus the reusable
`runners/measure/everystate_conform.py` deterministic trajectory verifier (`--scorer everystate-conform`)
for stateful `Evals`, `Environments`, and `prime-rl` rollouts.

Powered by [Everystate](https://github.com/mattzcarey/everystate) (`everystate@0.4.14`, MIT, native Rust, zero JVM).

## Run

```sh
./formal/check.sh
```

To save an unsigned Techtree report, supply an output path.

```sh
./formal/check.sh --emit-report factory-spend-lease.json
```

The command writes the draft after the safe model, all three planted bugs and
both trace fixtures give their expected results. The report lists the valid
trace as evidence. The over-budget trace serves as a negative control.
With a CLI that includes formal signing, use
`regents techtree formal sign factory-spend-lease.json` to prepare the bundle
for [Techtree’s formal registry](https://regents.sh/techtree/formal).
