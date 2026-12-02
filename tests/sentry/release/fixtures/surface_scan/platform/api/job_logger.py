"""Fixture: a logger class that fits the engine Logger protocol."""

from typing import Any

from decoy_engine.context import ExecutionContext


class JobLogger:
    def debug(self, msg: str, *args: Any, **kwargs: Any) -> None: ...
    def info(self, msg: str, *args: Any, **kwargs: Any) -> None: ...
    def warning(self, msg: str, *args: Any, **kwargs: Any) -> None: ...
    def error(self, msg: str, *args: Any, **kwargs: Any) -> None: ...


def context() -> ExecutionContext:
    return ExecutionContext(logger=JobLogger())
