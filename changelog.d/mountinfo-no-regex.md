### Fixed (mountinfo escape decoding without a regex, ENGINE-MAIN-HOTFIX-MOUNTINFO, 2026-11-30)

The mountinfo reader decodes the kernel's `\ooo` octal escapes with a plain character scan instead of a regex, so the locator-grammar sentry passes on main again. The decoded paths do not change.
