# Contributing

Run from the root:

```bash
python -m unittest discover -s tests -v
python evals/run.py
python -m faultgraft core start --case merge
```

Propose changes in a branch and explain the incident, invariant, intended system behavior and actual measured evidence. Keep failed candidate traces. Changes to evaluator expectations require independent justification. Do not modify the oracle merely to make a candidate pass.

New fixture actions must define a closed parameter contract and trusted source template. Add negative tests for disallowed proposals, budget or authority boundaries, and verification failures. Update architecture/ADR and capability claims with implementation changes.

Do not add real private repositories, credentials, personal infrastructure settings or unlicensed assets. Do not execute arbitrary model-authored code. Contributions are under Apache-2.0; confirm you have rights to submit them.
