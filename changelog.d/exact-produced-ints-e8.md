### Fixed (a nullable integer source column reaches masking exact, EXACT-PRODUCED-INTS E8, 2026-12-22)

An integer source column with a null was read into the masking frame as `float64`, so a value above 2**53 was rounded before any expression ran (`9007199254740993` read as `9007199254740992.0`). Every scalar integer column with a null is now read through its own nullable dtype (`Int8` to `Int64`, `UInt8` to `UInt64`), named by a relationship or not. A null-free integer column, a float column and a stored index field are read as before.
