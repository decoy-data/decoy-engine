"""The generation route as a run record: `quality_metrics["generation_route"]` (GEN-STREAM-ALL S4).

`GenerationResult` knows which route generation took and why a plan kept the whole-table route.
This module turns that into one value-free block, and owns the model that reads the block back.
The block holds the route token, and for each declining column its table name, column name and
registered decline code. It never holds a value, a decline summary or an exception text.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Strict, model_validator

from decoy_engine import reasons

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "GENERATION_ROUTE_KEY",
    "GenerationDecline",
    "GenerationRoute",
    "GenerationRouteBlock",
    "read_generation_route",
    "route_of",
]

GENERATION_ROUTE_KEY = "generation_route"
_LEGACY_PREFIX = "legacy:"


@dataclass(frozen=True)
class GenerationDecline:
    """One column the streamed admission declined: names and a registered code, no value."""

    table: str
    column: str
    code: str


@dataclass(frozen=True)
class GenerationRoute:
    """The route generation took and the declines behind it.

    A `legacy` route always has at least one decline. A `streamed` or `resident` route has them
    only when columns were held.
    """

    route: Literal["streamed", "resident", "legacy"]
    declines: tuple[GenerationDecline, ...] = ()

    def as_block(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "declines": [asdict(d) for d in self.declines],
        }


def route_of(mode: str, reason: str, declines: Sequence[GenerationDecline]) -> GenerationRoute:
    """`legacy` when the result reason is a coded decline, else the mode of the run.

    A run on the streamed core lists its held columns as declines: they ran by their own
    whole-table function inside the core, and the record names each one.
    """
    if reason.startswith(_LEGACY_PREFIX):
        return GenerationRoute("legacy", tuple(declines))
    return GenerationRoute("streamed" if mode == "streamed" else "resident", tuple(declines))


def _registered_decline_code(code: str) -> str:
    if not code.startswith("gen_legacy_") or not reasons.is_registered(code, ("route",)):
        raise ValueError("not a registered generation decline code")
    return code


class _Decline(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    table: Annotated[str, Strict()]
    column: Annotated[str, Strict()]
    code: Annotated[str, Strict(), AfterValidator(_registered_decline_code)]


class GenerationRouteBlock(BaseModel):
    """Reads a stored block. A free-text `route`, a non-string or unregistered `code`, or an
    unknown field is refused."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    route: Literal["streamed", "resident", "legacy"]
    declines: list[_Decline]

    @model_validator(mode="after")
    def _route_matches_declines(self) -> GenerationRouteBlock:
        # The writer reaches `legacy` only through a decline. A core run may list held columns.
        if self.route == "legacy" and not self.declines:
            raise ValueError("the route and its declines disagree")
        return self


def read_generation_route(block: object) -> GenerationRouteBlock:
    return GenerationRouteBlock.model_validate(block, strict=True)
