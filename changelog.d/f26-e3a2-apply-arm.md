### Changed (Scratch arena removal order, F26 E3a-2, 2026-12-01)

A scratch arena is now removed by one routine. It clears the arena except its marker, renames it to a reclaim name, removes the marker, then removes the empty directory. The owner keeps its lock until the name is gone, so another process cannot remove the directory first. A stop at any point leaves a directory that a later cleanup can finish. No output bytes change, and `reclaim` and `remove_tree` report the same values as before.
