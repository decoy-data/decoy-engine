Breaking: a value-keyed `faker` rule with no written namespace takes the kind scope `kind/<provider>/<locale>/<pool_size>/<config digest>` instead of `<table>.<column>`, and its shared pool builds from a mask-key seed, so pooled output changes once

### Changed (link by kind of data, MASK-VALUE-KEYED S1b, 2026-12-14)

Columns of one faker provider that use the same locale, build settings and pool size now give one source value one fake, in every table. Before, each column had its own scope. To keep two columns apart, write `namespace:` on them. A `namespaces:` block or a relationship binding still wins over the default.

The shared pool of a value-keyed faker rule is now built from a seed derived from the mask key, not from `global_settings.seed`. Changing only `global_settings.seed` no longer changes masked output. Output of pooled `reuse` rules changes once, including rules that write or bind a namespace.
