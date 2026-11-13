# Synthetic policy prose

Human-readable policy and SOP text for a fictional company, used for retrieval (ADR-0010).
These documents **explain** rules; the structured policies in `config/policies.yaml` (seeded into
`business_policies`) are the only authority. `test_retrieval.py::test_prose_numbers_match_policies`
fails if a number stated here drifts from the structured value.

Front matter: `slug`, `version`, `title`, `domain`, `trust_level`
(`reviewed_internal` | `unreviewed`). Not ingested: this README.
