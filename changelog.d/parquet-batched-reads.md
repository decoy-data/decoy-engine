### Fixed (Parquet read in parts, KEY-STREAM, 2027-01-01)

A job that reads Parquet in parts no longer holds the read columns of the whole file in memory.
With PyArrow 25 or later, the key check of linked tables held every key column whole, so its
memory grew with the rows. The engine now requires PyArrow below 27.
