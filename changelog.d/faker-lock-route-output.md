### Changed (Faker lock covers the provider route output, FAKER-MIGRATE S1b, 2026-12-01)

The Faker output lock now records what each provider route produces, not only the raw Faker calls. It locks the route cells of every admitted provider and locale pair, the optional-slot cells of `composite_person`, and the default mask pools (10,000 values) in every harness locale. A Faker upgrade that changes masked output now fails the lock with the changed cell named. The per-provider digest tables are replaced by these route cells.
