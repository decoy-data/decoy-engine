### Added (rule files for `decoy init`: the model and its load-time check, INIT-RULES-E1, 2026-12-11)

A rule file is a new format, `decoy-rules/v1`: `kind: decoy-rules/v1` and a list of the existing
`PolicyRule` entries (at most 200). A selector in a rule file may use only `table`, `column` and
`classification`, because a scan has no tag, declared type or relationship role to match. The format
is pre-GA and may still change.

New names, all experimental and additive: `config.policy.pick_rule` and `config.policy.RulePick`
(rank the rules that match one column with the same ranking `expand_policy` uses, and report every match, the winning decision or the two rules
in conflict), `validation.parse_rule_set` and `validation.RuleSet`. `parse_rule_set(area, files)`
checks each rule against the strategy catalog with the review's own `column_entry`, so a rule can set
exactly what a reviewer can write by hand for a column. It refuses an unknown or not offered
strategy, an unknown option, a wrong value, a missing required option and a reserved namespace,
and an id used twice in one area. It reports the problems of all files together as one error. The error
names the area and the file and rule positions (0-based) and never a file name, rule id, key or value
from the file. A file whose structure is wrong is reported before its
rules are checked against the catalog.

`FieldFacts` and `selector_level` are now also exported from `decoy_engine.config.policy`. The
ranking inside `expand_policy` moved into one private function that `pick_rule` also calls; the
result of `expand_policy` does not change.
