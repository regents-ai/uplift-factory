# Uplift Factory Formal Verification & Trajectory Conformance

Machine-checked TLA+ models (`FactorySpendLease.tla`) for `SpendJournal` budget caps,
orphan Colab VM reaping, and `OrderBridge` fenced delivery, plus the reusable
`runners/measure/everystate_conform.py` deterministic trajectory verifier (`--scorer everystate-conform`)
for stateful `Evals`, `Environments`, and `prime-rl` rollouts.

Powered by [Everystate](https://github.com/mattzcarey/everystate) (`everystate@0.4.4`, MIT, native Rust, zero JVM).

## Run

```sh
./formal/check.sh
```
