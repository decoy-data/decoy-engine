import hashlib
from decoy_engine.execution.native import _determinism_protocol as p
from decoy_engine.execution.native._determinism_protocol import provider_for
import sys; sys.path.insert(0,'.')
d=lambda v: hashlib.sha256(repr(v).encode()).hexdigest()
print("CAT", d(p.DRAW_SITES)); print("ENT", d(p.DRAW_SITES[-1]), len(p.DRAW_SITES), p.DRAW_SITES[-1].draw_site_id)
from tests.native.test_draw_site_providers_golden import _digest
print("GOLD", _digest(provider_for("gen.composite_member_draw").draw(bytes.fromhex("1122334455667788"), "col/demo", b"cfg")))
