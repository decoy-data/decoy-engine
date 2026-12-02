"""Fixture: same method names as the Logger protocol, incompatible parameters."""

from decoy_engine.context import ExecutionContext


class NearLogger:
    def debug(self) -> None: ...
    def info(self) -> None: ...
    def warning(self) -> None: ...
    def error(self) -> None: ...


def context() -> ExecutionContext:
    return ExecutionContext(logger=NearLogger())  # type: ignore[arg-type]
