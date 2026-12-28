### Fixed (the deadline of a Postgres session, PG-DEADLINE, 2026-12-28)

- Ending a Postgres session never waits for the thread of its deadline.
