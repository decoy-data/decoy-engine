### Changed (column names are read the same in every spelling, HINT-NAME-FORMS, 2026-12-28)

The scan now finds columns by name in camel case, with a hyphen, a dot or a space, as it does in
snake case: `PatientId`, `patientID`, `patient-id`, `patient.id` and `Patient Id` read as
`patient_id`, `FirstName` as `first_name` and `IPAddress` as `ip_address`. This holds for the
built-in detectors, the name hints you add and the hints of a custom detector, and so for a scan,
`fit`, `starter_config`, the check before a run and the post-scan. A name that matched before still
matches.

A broad word hints in the same way: `ProductName` gets the same hint as `product_name`, and
`ProductPhotoID` the same as `product_photo_id`. A scan of tables with such names can report more
columns, and `starter_config` can choose another strategy for them.
