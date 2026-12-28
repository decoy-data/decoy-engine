# Docs index

Status: current

One owner page for each topic. Read the owner. Other pages may link to it. They should not repeat it.
If two pages disagree, the owner is right and the other page is a bug.

The product roadmap and the shipped log are in the [CLI repository](https://github.com/decoy-data/decoy/tree/main/docs).

| Topic | Owner |
|---|---|
| Install | [quickstart.md](quickstart.md); the CLI install page for the bundle |
| First run | [quickstart.md](quickstart.md) and [recipes.md](recipes.md) |
| Strategies and options | [strategies.md](strategies.md); the list is [capability-matrix.md](capability-matrix.md) (generated) |
| Relationships | [relationships.md](relationships.md) |
| Sources and types | [declared-casting.md](declared-casting.md) |
| Determinism | [determinism.md](determinism.md) |
| Limits of the checks | [what-we-cannot-prove.md](what-we-cannot-prove.md) |
| Reason codes and events | [reasons.md](reasons.md) |
| Compatibility | [compatibility-contract.md](compatibility-contract.md) and [frozen-surfaces.md](frozen-surfaces.md) |
| Routes | [execution-backends.md](execution-backends.md) |
| Measured speed and memory | [benchmarks.md](benchmarks.md) |
| Supported platforms | [native/supported-matrix.md](native/supported-matrix.md) |
| Release steps | `scripts/release/` in this repo; the CLI release runbook for the bundle |
| Testing and contributing | [CONTRIBUTING](../CONTRIBUTING.md) |
| QA | [qa/](qa/README.md) |
| Roadmap | the [CLI roadmap](https://github.com/decoy-data/decoy/blob/main/docs/ROADMAP.md) |
| Decisions | [decisions/](decisions/) |
| Security | [SECURITY.md](../SECURITY.md) for reports, [security/](security/) for behavior |
| Repo layout | [CODEMAP.md](../CODEMAP.md) |
| Old plans and records | [history.md](history.md) |

## Rules

- A plan names an open roadmap row. The pull request that finishes the row deletes the plan.
- A finished plan or record is not kept in the main tree. It is behind the history tag. [history.md](history.md) lists it.
- A new page at the top of `docs/` is added to the table above. `scripts/dev/check_docs_growth.py` checks this.
- A code comment gives the reason. It does not name a plan.
