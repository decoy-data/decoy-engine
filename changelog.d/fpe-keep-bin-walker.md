### Fixed (nested keep_bin check uses the shared walker, RED-MAIN FPE-WALKER, 2026-12-10)

The plan check that refuses `keep_bin` inside a `nested` column now finds the nested sites through the shared strategy-site walker. It reads the same sites as every other nested check, so each nested form, the `rules` list included, gets the same refusal. A config without a nested `keep_bin` plans as before.
