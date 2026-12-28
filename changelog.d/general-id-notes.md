### Changed (starter note for account and customer ids, ID-NOTE-WORDS, 2026-12-28)

`starter_config` calls an `mrn` match an identifier in a column note when the column name speaks of
an account, customer, client, employee or member (`acct`, `account`, `cust_id`, `customer_id`,
`client_id`, `emp_id`, `employee_id`, `member_num`) and of no medical record: the short note reads
`found identifier`. A column named for a medical record or a patient keeps `found mrn`. The
detector id, the suggested rule, the PII score, the config and masked output are the same.
