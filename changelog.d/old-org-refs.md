### Changed (old GitHub organization name, CLI-REL-E1, 2026-12-25)

The links that pointed at the former GitHub organization now use `decoy-data`, and the onboarding
tour names private platform documents as plain paths. The trusted login of the self-hosted gate has
one definition, `TRUSTED_ACTOR` in `scripts/dev/gate_tree_proof.py`, and a new sentry checks each
workflow job guard against it. The same sentry holds the remaining uses of the old name, in dated
history and in those guards, to a list that can only shrink.
