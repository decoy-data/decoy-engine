"""Same-named helpers that are not the checked ones: the guard exempts only the exact helper."""


def connect_duckdb(*, temp_dir):
    return temp_dir


def fetch_scalar(cursor):
    return cursor


def opens_unrelated_connect(arena):
    return connect_duckdb(temp_dir=arena)


def drains_unrelated_helper(cursor):
    return fetch_scalar(cursor)
