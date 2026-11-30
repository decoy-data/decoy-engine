### Added (composite person sex and age, 24p E3, 2026-11-30)

`composite_person` can emit `sex` and `age` when a generation group asks for them. `sex` is `F` or `M`, drawn from the row's own derive, and the first name then comes from the matching female or male pool (new registry names `person_first_name_female` and `person_first_name_male`). `age` is whole years from the row's `dob` to the fixed anchor date, with the birthday rule; it reads no clock. A group that asks for neither field gives the same output as before.
