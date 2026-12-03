### Changed (pandas is not the oracle, OS-1, 2026-12-02)

The docs now define correct output by a written rule per mask strategy (`strategies.md`,
"Output rules"), not by the pandas route. Byte parity with pandas is a metric. The
compatibility contract gained section 4.7 with the change classes and the rule for
disagreements with pandas. Docs only: no code, output or route changed. A regression check
(`tests/sentry/defects/oracle/test_oracle_doc_claims.py`) keeps the retired sentences out of the docs.
