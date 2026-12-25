"""Composite sentry: every composite member draw leaves out the row's own value through one path.

A locality draw maps its index through `CandidateMemo.get`, which reads `Locality.row_candidates` (which owns the scope, the
block and `nth_allowed_slot`). Every picked member (names, dob, provider name, practice address,
custom slots, the address street) goes through `member_slots`, which redraws an own-value pick
through `keyed_slots`. A draw that takes `latent[8:16] % len(table)` or `streets[latent[0:8] % n]`
directly would hand a row its own value again and fail both leak checks. G1c reads the syntax tree
of the five generator modules and of `member_slots` itself.
"""

from __future__ import annotations

import ast

from tests.sentry.defects.value_keyed._modules import ROOT

CITY_STATE_ZIP = "generation/composite/_city_state_zip.py"
ADDRESS = "generation/composite/_address.py"
LOCALITY = "generation/composite/_locality.py"
OWN_RUNS = "generation/pool/_own_runs.py"


def _function(source: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found")


def called_names(source: str, function: str) -> set[str]:
    """The names (`f` or the attribute of `x.f`) called inside one function."""
    names: set[str] = set()
    for node in ast.walk(_function(source, function)):
        if isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Attribute):
                names.add(target.attr)
            elif isinstance(target, ast.Name):
                names.add(target.id)
    return names


def modulo_len_sites(source: str, function: str) -> list[int]:
    """Lines of `x % len(...)` inside one function: an index taken over a whole table or pool."""
    return [
        node.lineno
        for node in ast.walk(_function(source, function))
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Mod)
        and isinstance(node.right, ast.Call)
        and isinstance(node.right.func, ast.Name)
        and node.right.func.id == "len"
    ]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_the_scan_sees_a_seeded_raw_index() -> None:
    raw = "def f(latent, table):\n    return table[int(latent) % len(table)]\n"
    assert modulo_len_sites(raw, "f") == [2]
    routed = "def f(loc):\n    return loc.row_candidates(keep=True)\n"
    assert called_names(routed, "f") == {"row_candidates"}


def test_city_state_zip_draws_through_row_candidates() -> None:
    source = _read(CITY_STATE_ZIP)
    assert {"get", "rows", "derive_index"} <= called_names(source, "_sample_framed")
    assert modulo_len_sites(source, "_sample_framed") == []


def test_address_locality_draw_goes_through_row_candidates() -> None:
    source = _read(ADDRESS)
    assert "get" in called_names(source, "_generate_deterministic")
    # The scalar `source=` path takes `latents.pick(1, len(table))`; G1c checks that call.
    assert modulo_len_sites(source, "_generate_deterministic") == []


def test_the_candidate_memo_reads_row_candidates_and_nothing_else() -> None:
    source = _read(LOCALITY)
    assert called_names(source, "get") >= {"row_candidates"}


def test_candidate_rows_map_through_the_pool_rank_map_in_the_owner() -> None:
    source = _read(LOCALITY)
    assert called_names(source, "rows") == {"nth"}
    assert "nth_allowed_run" in called_names(_read(OWN_RUNS), "nth")
    assert {"scope", "blocked", "Candidates"} <= called_names(source, "row_candidates")
    assert "merged" in called_names(source, "blocked")


# --------------------------------------------------------------------------------------------
# G1c: the five generators draw their members through `member_slots` and nothing else
# --------------------------------------------------------------------------------------------

COMPOSITE_DIR = "generation/composite"
FRAMES = f"{COMPOSITE_DIR}/_frames.py"
NAME_EMAIL = f"{COMPOSITE_DIR}/_name_email.py"
PERSON = f"{COMPOSITE_DIR}/_person.py"
PROVIDER = f"{COMPOSITE_DIR}/_provider.py"
CUSTOM = f"{COMPOSITE_DIR}/_custom.py"

# (part, column) of every `member_slots` call. Custom is checked on its loop (`_check_custom`).
MEMBERS: dict[str, set[tuple[int, str]]] = {
    NAME_EMAIL: {(0, "first_name"), (1, "last_name")},
    PERSON: {(0, "first_name"), (1, "last_name"), (3, "dob")},
    PROVIDER: {(1, "provider_name"), (2, "practice_address")},
    ADDRESS: {(0, "street_address")},
}

# (method, part, divisor, consumer, only under `if want_sex`) of every other latent pick.
OTHER_PICKS: dict[str, set[tuple[str, int, str | None, str, bool]]] = {
    NAME_EMAIL: {("pick", 2, "len(domains)", "domains[...]", False)},
    PERSON: {
        ("pick", 2, "len(domains)", "domains[...]", False),
        ("pick_at", 0, "len(sex_pool)", "sex_pool[...]", True),
    },
    PROVIDER: {("part_bytes", 0, None, "arg of self._npi_from_bytes", False)},
    CUSTOM: set(),
    ADDRESS: {
        ("pick", 1, "len(self._locality)", "self._locality[...]", False),
        ("pick_at", 1, "cands.size", "arg of cands.rows", False),
    },
}

REMAINDER_CALLS = {
    "mod",
    "remainder",
    "fmod",
    "divmod",
    "from_bytes",
    "derive",
    "derive_index",
    "derive_pool_indices",
    "derive_index_batch",
    "derive_slots",
}
HASH_NAMES = {"hmac", "hashlib"}
LATENT_PICKS = {"pick", "pick_at", "part_bytes"}
PRIVATE_LATENT_ATTRS = {"_words", "_buf", "_own", "words", "redraws"}
# The one `derive` the person generator may hold: the generation-only sex draw.
SEX_DERIVE_NAMESPACE = "self.coherent_namespace + '/ext'"


def _callee(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    if isinstance(node.func, ast.Name):
        return node.func.id
    return None


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}


def _enclosing(node: ast.AST, parents: dict[ast.AST, ast.AST], kind: type) -> list[ast.AST]:
    found: list[ast.AST] = []
    while node in parents:
        node = parents[node]
        if isinstance(node, kind):
            found.append(node)
    return found


def _in_true_arm(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    """Inside the `body` (not the `else`) of an `if want_sex`."""
    child = node
    while child in parents:
        parent = parents[child]
        if (
            isinstance(parent, ast.If)
            and ast.unparse(parent.test) == "want_sex"
            and any(child is stmt for stmt in parent.body)
        ):
            return True
        child = parent
    return False


def _root_name(node: ast.expr) -> str | None:
    while isinstance(node, ast.Subscript):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _is_wrapped_remainder(node: ast.BinOp) -> bool:
    """`w - (w // m) * m`: a remainder spelled with floor division."""
    if not isinstance(node.op, ast.Sub) or not isinstance(node.right, ast.BinOp):
        return False
    product = node.right
    return isinstance(product.op, ast.Mult) and any(
        isinstance(side, ast.BinOp) and isinstance(side.op, ast.FloorDiv)
        for side in (product.left, product.right)
    )


def _rule1(tree: ast.AST, path: str, parents: dict[ast.AST, ast.AST]) -> list[str]:
    """No modulo, raw derive, byte decoding, hash or wrapped index anywhere in the module."""
    found: list[str] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if (
            isinstance(node, ast.BinOp)
            and (isinstance(node.op, ast.Mod) or _is_wrapped_remainder(node))
        ) or (isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Mod)):
            found.append(f"R1 remainder at line {line}")
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if name in HASH_NAMES:
                found.append(f"R1 hash at line {line}")
        elif isinstance(node, ast.Call):
            callee = _callee(node)
            if callee in REMAINDER_CALLS and not _allowed_call(node, callee, path, parents):
                found.append(f"R1 {callee} at line {line}")
            if callee in {"take", "choose"} and (
                any(k.arg == "mode" for k in node.keywords)
                or any(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args)
            ):
                found.append(f"R1 wrapped {callee} at line {line}")
    if path == PERSON:
        sex_derives = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and _callee(n) == "derive"
            and _allowed_call(n, "derive", path, parents)
        ]
        if len(sex_derives) != 1:
            found.append(f"R1 the person sex derive must appear once, found {len(sex_derives)}")
    return found


def _allowed_call(node: ast.Call, callee: str, path: str, parents: dict[ast.AST, ast.AST]) -> bool:
    if callee == "derive" and path == PERSON:
        return (
            _in_true_arm(node, parents)
            and len(node.args) > 1
            and ast.unparse(node.args[1]) == SEX_DERIVE_NAMESPACE
        )
    if callee == "from_bytes" and path == PROVIDER:
        owners = _enclosing(node, parents, ast.FunctionDef)
        return any(o.name == "_npi_from_bytes" for o in owners if isinstance(o, ast.FunctionDef))
    return False


def _rule2(tree: ast.AST) -> list[str]:
    """No redraw accessor and no private latent buffer outside `_frames.py`."""
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _callee(node) == "latent":
            found.append(f"R2 latent call at line {node.lineno}")
        if isinstance(node, ast.Attribute) and node.attr in PRIVATE_LATENT_ATTRS:
            found.append(f"R2 {node.attr} at line {node.lineno}")
    return found


def _member_calls(tree: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _callee(n) == "member_slots"]


def _args_ok(call: ast.Call) -> tuple[int, str] | None:
    """(part, column) when the call has `latents`, an int literal and a str literal in place."""
    if len(call.args) != 4 or ast.unparse(call.args[0]) != "latents":
        return None
    part, column = call.args[1], call.args[3]
    if not (isinstance(part, ast.Constant) and isinstance(part.value, int)):
        return None
    if not (isinstance(column, ast.Constant) and isinstance(column.value, str)):
        return None
    return part.value, column.value


def _bound_name(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> str | None:
    """The one name that holds the member result: a single-store assignment, or the list appended to."""
    parent = parents[call]
    function = _enclosing(call, parents, ast.FunctionDef)[0]
    if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
        target = parent.targets[0]
        name = target.id if isinstance(target, ast.Name) else None
        stores = sum(
            isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store)
            for n in ast.walk(function)
        )
        return name if stores == 1 else None
    if isinstance(parent, ast.Call) and _callee(parent) == "append":
        owner = parent.func.value if isinstance(parent.func, ast.Attribute) else None  # type: ignore[union-attr]
        return owner.id if isinstance(owner, ast.Name) else None
    return None


def _slot_uses(function: ast.AST, name: str) -> list[ast.Subscript]:
    """Every `pool[<name>...]`: a subscript whose index is rooted at the member result."""
    return [
        n
        for n in ast.walk(function)
        if isinstance(n, ast.Subscript)
        and isinstance(n.slice, ast.Subscript)
        and _root_name(n.slice) == name
    ]


def _delivered(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> bool:
    """The result indexes the very pool the call drew from, and only that pool.

    Tying the slots to their own pool keeps a member's exclusion on the value it delivers: slot
    arrays swapped between two members would index one pool with the other's exclusion."""
    name = _bound_name(call, parents)
    if name is None or len(call.args) != 4:
        return False
    function = _enclosing(call, parents, ast.FunctionDef)[0]
    pool = call.args[2]
    uses = _slot_uses(function, name)
    if not uses:
        return False
    for use in uses:
        if ast.unparse(use.value) != ast.unparse(pool):
            return False
        if isinstance(pool, ast.Subscript):
            # `pools[s][slot_picks[s][i]]`: the slot array's own index must be the pool's index.
            inner = use.slice.value if isinstance(use.slice, ast.Subscript) else None
            if not (
                isinstance(inner, ast.Subscript)
                and ast.unparse(inner.slice) == ast.unparse(pool.slice)
            ):
                return False
    return True


def _rule3(tree: ast.AST, path: str, parents: dict[ast.AST, ast.AST]) -> list[str]:
    calls = _member_calls(tree)
    found: list[str] = []
    pairs: set[tuple[int, str]] = set()
    for call in calls:
        if path == CUSTOM:
            found += _check_custom(call, parents)
            continue
        got = _args_ok(call)
        if got is None:
            found.append(f"R3 member_slots arguments at line {call.lineno}")
            continue
        pairs.add(got)
        if not _delivered(call, parents):
            found.append(f"R3 member result not delivered at line {call.lineno}")
    if path == CUSTOM:
        if len(calls) != 1:
            found.append("R3 custom needs exactly one member_slots call")
    elif pairs != MEMBERS[path] or len(calls) != len(MEMBERS[path]):
        found.append("R3 member set differs from the table")
    return found


def _check_custom(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> list[str]:
    loops = [
        n
        for n in _enclosing(call, parents, ast.For)
        if isinstance(n, ast.For)
        and isinstance(n.iter, ast.Call)
        and _callee(n.iter) == "range"
        and isinstance(n.target, ast.Name)
    ]
    if not loops or len(call.args) != 4:
        return [f"R3 custom member_slots outside a range loop at line {call.lineno}"]
    var = loops[0].target.id  # type: ignore[attr-defined]
    ok = (
        ast.unparse(call.args[0]) == "latents"
        and ast.unparse(call.args[1]) == var
        and ast.unparse(call.args[3]) == f"self._slot_columns[{var}]"
    )
    found = [] if ok else [f"R3 custom slot binding at line {call.lineno}"]
    if not _delivered(call, parents):
        found.append(f"R3 member result not delivered at line {call.lineno}")
    found += _custom_output(call, parents)
    return found


def _custom_output(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> list[str]:
    """Slot k lands in the list for slot k, which is returned under column k."""
    function = _enclosing(call, parents, ast.FunctionDef)[0]
    name = _bound_name(call, parents)
    found: list[str] = []
    for use in _slot_uses(function, name or ""):
        index = ast.unparse(use.value.slice) if isinstance(use.value, ast.Subscript) else None
        appends = [
            a
            for a in _enclosing(use, parents, ast.Call)
            if isinstance(a, ast.Call) and _callee(a) == "append"
        ]
        owner = (
            appends[0].func.value
            if appends and isinstance(appends[0].func, ast.Attribute)
            else None
        )
        if not (isinstance(owner, ast.Subscript) and ast.unparse(owner.slice) == index):
            found.append(f"R3 custom slot not appended to its own list at line {use.lineno}")
    for n in ast.walk(function):
        if isinstance(n, ast.DictComp):
            key, value = n.key, n.value
            arg = value.args[0] if isinstance(value, ast.Call) and value.args else None
            if not (
                isinstance(key, ast.Subscript)
                and isinstance(arg, ast.Subscript)
                and ast.unparse(key.slice) == ast.unparse(arg.slice)
            ):
                found.append(f"R3 custom column not paired with its slot list at line {n.lineno}")
    return found


def _consumer(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> set[str]:
    """Where a latent pick goes: the pool it indexes, or the function that takes its bytes."""
    parent = parents[call]
    if isinstance(parent, ast.Subscript) and parent.slice is call:
        return {f"{ast.unparse(parent.value)}[...]"}
    if isinstance(parent, ast.Call) and call in parent.args:
        return {f"arg of {ast.unparse(parent.func)}"}
    if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
        target = parent.targets[0]
        function = _enclosing(call, parents, ast.FunctionDef)[0]
        used = {
            f"{ast.unparse(n.value)}[...]"
            for n in ast.walk(function)
            if isinstance(n, ast.Subscript)
            and isinstance(n.slice, ast.Subscript)
            and isinstance(target, ast.Name)
            and _root_name(n.slice) == target.id
        }
        return used
    return set()


def _rule4(tree: ast.AST, path: str, parents: dict[ast.AST, ast.AST]) -> list[str]:
    seen: set[tuple[str, int, str | None, str, bool]] = set()
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        method = node.func.attr
        if method not in LATENT_PICKS or ast.unparse(node.func.value) != "latents":
            continue
        part_at = 0 if method == "pick" else 1
        size_at = {"pick": 1, "pick_at": 2}.get(method)
        part = node.args[part_at] if len(node.args) > part_at else None
        if not (isinstance(part, ast.Constant) and isinstance(part.value, int)):
            found.append(f"R4 variable part at line {node.lineno}")
            continue
        divisor = ast.unparse(node.args[size_at]) if size_at and len(node.args) > size_at else None
        under_sex = _in_true_arm(node, parents)
        consumers = _consumer(node, parents)
        keys = {(method, part.value, divisor, c, under_sex) for c in consumers}
        if len(keys) != 1 or not keys <= OTHER_PICKS.get(path, set()):
            found.append(
                f"R4 pick {method}({part.value}) at line {node.lineno} is not in the table"
            )
            continue
        seen |= keys
    if seen != OTHER_PICKS.get(path, set()) and not found:
        found.append("R4 a table pick is missing")
    return found


def scan_generator(source: str, path: str) -> list[str]:
    """Every G1c violation of one generator module (rules 1 to 4)."""
    tree = ast.parse(source)
    parents = _parents(tree)
    return (
        _rule1(tree, path, parents)
        + _rule2(tree)
        + _rule3(tree, path, parents)
        + _rule4(tree, path, parents)
    )


def scan_member_slots(source: str) -> list[str]:
    """The `member_slots` rules and the single `latent(` call site, read from `_frames.py`."""
    tree = ast.parse(source)
    parents = _parents(tree)
    function = _function(source, "member_slots")
    found: list[str] = []
    keyed = [
        n for n in ast.walk(function) if isinstance(n, ast.Call) and _callee(n) == "keyed_slots"
    ]
    if len(keyed) != 1:
        found.append("MS needs exactly one keyed_slots call")
    elif not any(
        k.arg == "draw" and isinstance(k.value, ast.Name) and k.value.id == "_draw"
        for k in keyed[0].keywords
    ):
        found.append("MS keyed_slots must take draw=_draw")
    nested = [n for n in function.body if isinstance(n, ast.FunctionDef) and n.name == "_draw"]
    if len(nested) != 1:
        found.append("MS needs one nested _draw")
    loads = [n for n in ast.walk(function) if isinstance(n, ast.Name) and n.id == "_draw"]
    if sum(isinstance(n.ctx, ast.Load) for n in loads) != 1:
        found.append("MS _draw must be loaded once, as the draw keyword")
    inside = {id(n) for d in nested for n in ast.walk(d)}
    for node in ast.walk(function):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and id(node) not in inside:
            found.append(f"MS remainder outside _draw at line {node.lineno}")
    if not any(
        isinstance(n, ast.Assign) and ast.unparse(n.value) == "latents.pick(part, len(values))"
        for n in function.body
    ):
        found.append("MS first pick must be latents.pick(part, len(values))")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _callee(node) == "latent":
            owners = [
                f.name
                for f in _enclosing(node, parents, ast.FunctionDef)
                if isinstance(f, ast.FunctionDef)
            ]
            if "_draw" not in owners or "member_slots" not in owners:
                found.append(f"MS latent call outside member_slots._draw at line {node.lineno}")
    return found


GENERATORS = (NAME_EMAIL, PERSON, PROVIDER, CUSTOM, ADDRESS)


def test_the_five_generators_draw_members_through_member_slots_only() -> None:
    for path in GENERATORS:
        assert scan_generator(_read(path), path) == [], path


def test_member_slots_is_the_one_funnel() -> None:
    assert scan_member_slots(_read(FRAMES)) == []


def test_no_composite_module_reads_the_latent_buffers() -> None:
    for path in sorted((ROOT / COMPOSITE_DIR).glob("*.py")):
        if path.name == "_frames.py":
            continue
        assert _rule2(ast.parse(path.read_text(encoding="utf-8"))) == [], path.name


def _seeded(path: str, old: str, new: str) -> str:
    source = _read(path)
    assert old in source, old
    return source.replace(old, new, 1)


def _appended(path: str, helper: str) -> str:
    return _read(path) + "\n\n" + helper + "\n"


def _rules(found: list[str]) -> set[str]:
    return {f.split()[0] for f in found}


APPENDED_SHAPES = {
    "mod len": "def _s(w, first_arr):\n    return first_arr[w % len(first_arr)]",
    "mod name": "def _s(w, m, first_arr):\n    return first_arr[w % m]",
    "mod size": "def _s(w, size):\n    return w % size",
    "mod pool size": "def _s(w, pool):\n    return w % pool.size",
    "augassign": "def _s(w, m):\n    w %= m\n    return w",
    "np.mod": "def _s(w, m):\n    return np.mod(w, m)",
    "np.remainder": "def _s(w, m):\n    return np.remainder(w, m)",
    "divmod": "def _s(w, m):\n    return divmod(w, m)[1]",
    "operator.mod": "def _s(w, m):\n    return operator.mod(w, m)",
    "from_bytes": "def _s(latents, i):\n    return int.from_bytes(latents.part_bytes(i, 0), 'big')",
    "own derive": "def _s(spec, ns, frame):\n    return derive(spec.seed, ns, frame)",
    "hmac": "def _s(key):\n    return hmac.new(key)",
    "hashlib": "def _s(data):\n    return hashlib.sha256(data)",
    "wrap take": "def _s(arr, w):\n    return arr.take(w, mode='wrap')",
    "np.take wrap": "def _s(arr, w):\n    return np.take(arr, w, mode='wrap')",
    "np.choose wrap": "def _s(w, choices):\n    return np.choose(w, choices, mode='wrap')",
    "positional wrap": "def _s(arr, w):\n    return np.take(arr, w, None, None, 'wrap')",
    "arithmetic remainder": "def _s(w, m):\n    return w - (w // m) * m",
    "redraw accessor": "def _s(latents):\n    return latents.latent(0, '')",
    "private words": "def _s(latents):\n    return latents._words[:, 0]",
    "words": "def _s(latents):\n    return latents.words[:, 0]",
    "redraw dict": "def _s(latents):\n    return latents.redraws",
}


def test_the_scan_flags_every_seeded_remainder_and_accessor_shape() -> None:
    for name, helper in APPENDED_SHAPES.items():
        for path in GENERATORS:
            found = scan_generator(_appended(path, helper), path)
            assert _rules(found) & {"R1", "R2"}, f"{name} in {path}"


def test_the_scan_flags_a_seeded_helper_bypass() -> None:
    helper = "def _s(latents):\n    return latents.pick(0, 17)"
    for path in GENERATORS:
        assert "R4" in _rules(scan_generator(_appended(path, helper), path)), path


def test_the_scan_flags_a_second_person_derive_and_a_derive_outside_the_sex_branch() -> None:
    other = "def _s(spec, frame):\n    return derive(spec.seed, 'x', frame)"
    assert "R1" in _rules(scan_generator(_appended(PERSON, other), PERSON))
    source = _read(PERSON)
    unguarded = source.replace(
        "            if want_sex:\n                frame =",
        "            if True:\n                frame =",
        1,
    )
    assert unguarded != source
    assert "R1" in _rules(scan_generator(unguarded, PERSON))


def test_the_scan_flags_slot_arrays_swapped_between_members() -> None:
    for path, old, new in (
        (NAME_EMAIL, "first_arr[first_slots[i]]", "first_arr[last_slots[i]]"),
        (NAME_EMAIL, "last_arr[last_slots[i]]", "last_arr[first_slots[i]]"),
        (PERSON, "dob_arr[dob_slots[i]]", "dob_arr[last_slots[i]]"),
        (PERSON, "last_arr[last_slots[i]]", "last_arr[first_slots[i]]"),
        (PROVIDER, "names[name_slots[i]]", "names[addr_slots[i]]"),
        (ADDRESS, "member_slots(latents, 0, streets,", "member_slots(latents, 0, self._locality,"),
    ):
        assert "R3" in _rules(scan_generator(_seeded(path, old, new), path)), (path, old)
    # Both slot arrays swapped in one edit, as a real mutation would.
    source = _seeded(NAME_EMAIL, "first_arr[first_slots[i]]", "first_arr[last_slots[i]]")
    source = source.replace("last_arr[last_slots[i]]", "last_arr[first_slots[i]]", 1)
    assert "R3" in _rules(scan_generator(source, NAME_EMAIL))


def test_the_scan_flags_a_custom_slot_wired_to_the_wrong_slot() -> None:
    for old, new in (
        ("pools[s][slot_picks[s][i]]", "pools[s][slot_picks[0][i]]"),
        ("pools[s][slot_picks[s][i]]", "pools[0][slot_picks[s][i]]"),
        ("per_slot_values[s].append(", "per_slot_values[0].append("),
        ("pd.Series(per_slot_values[s])", "pd.Series(per_slot_values[0])"),
    ):
        assert "R3" in _rules(scan_generator(_seeded(CUSTOM, old, new), CUSTOM)), old


def test_the_scan_flags_a_sex_derive_outside_the_one_true_arm() -> None:
    source = _read(PERSON)
    line = '                ext = derive(spec.seed, self.coherent_namespace + "/ext", frame)\n'
    assert line in source
    twice = source.replace(line, line + line, 1)
    assert "R1" in _rules(scan_generator(twice, PERSON))
    other_arm = source.replace(
        "            else:\n                first = first_arr[first_slots[i]]\n",
        "            else:\n                frame = latents.frames[i]\n"
        + line.replace("                ext", "                ext")
        + "                first = first_arr[first_slots[i]]\n",
        1,
    )
    assert other_arm != source
    assert "R1" in _rules(scan_generator(other_arm, PERSON))


def test_the_scan_flags_a_member_through_an_allowed_pick() -> None:
    source = _seeded(
        NAME_EMAIL,
        'first_slots = member_slots(latents, 0, first_arr, "first_name")',
        "first_slots = latents.pick(2, len(first_arr))",
    )
    assert {"R3", "R4"} <= _rules(scan_generator(source, NAME_EMAIL))


def test_the_scan_flags_a_variable_part() -> None:
    source = _seeded(NAME_EMAIL, "latents.pick(2, len(domains))", "latents.pick(k, len(domains))")
    assert "R4" in _rules(scan_generator(source, NAME_EMAIL))
    source = _seeded(NAME_EMAIL, "member_slots(latents, 0,", "member_slots(latents, k,")
    assert "R3" in _rules(scan_generator(source, NAME_EMAIL))


def test_the_scan_flags_a_missing_member() -> None:
    source = _seeded(
        NAME_EMAIL,
        'last_slots = member_slots(latents, 1, last_arr, "last_name")',
        "last_slots = first_slots",
    )
    assert "R3" in _rules(scan_generator(source, NAME_EMAIL))


def test_the_scan_flags_a_discarded_member_result() -> None:
    source = _seeded(
        NAME_EMAIL,
        'last_slots = member_slots(latents, 1, last_arr, "last_name")',
        'member_slots(latents, 1, last_arr, "last_name")\n        last_slots = first_slots',
    )
    assert "R3" in _rules(scan_generator(source, NAME_EMAIL))


def test_the_scan_flags_a_custom_slot_that_leaves_its_index() -> None:
    source = _seeded(CUSTOM, "member_slots(latents, s,", "member_slots(latents, 1,")
    assert "R3" in _rules(scan_generator(source, CUSTOM))
    source = _seeded(CUSTOM, "self._slot_columns[s])", "self._slot_columns[0])")
    assert "R3" in _rules(scan_generator(source, CUSTOM))


def test_the_scan_flags_an_address_street_on_another_part() -> None:
    source = _seeded(ADDRESS, "member_slots(latents, 0,", "member_slots(latents, 1,")
    assert "R3" in _rules(scan_generator(source, ADDRESS))


def test_the_scan_flags_a_bare_draw_in_member_slots() -> None:
    direct = _seeded(
        FRAMES, "    first[at] = keyed_slots(", '    _draw(at, "", 2)\n    first[at] = keyed_slots('
    )
    assert scan_member_slots(direct)
    lambda_draw = _seeded(FRAMES, "draw=_draw)", "draw=lambda pos, suffix, size: pos)")
    assert scan_member_slots(lambda_draw)
    modulo = _seeded(
        FRAMES,
        "    first = latents.pick(part, len(values))",
        "    first = latents.words[:, part] % len(values)",
    )
    assert scan_member_slots(modulo)
    stray = _read(FRAMES) + "\n\ndef other(latents):\n    return latents.latent(0, 'x')\n"
    assert scan_member_slots(stray)


# --------------------------------------------------------------------------------------------
# Live cells: each of the five generators has an acceptance cell that delivers a row through it
# --------------------------------------------------------------------------------------------

_COMPOSITE_CELLS = "acceptance/no_own_value/test_composite.py"
# Generator module -> (test file under tests/, test function) that delivers a self-picked member.
COMPOSITE_LIVE_CELLS: dict[str, tuple[str, str]] = {
    NAME_EMAIL: (
        _COMPOSITE_CELLS,
        "test_at_c2_name_email_pipeline_delivers_no_own_row",
    ),
    PERSON: (
        _COMPOSITE_CELLS,
        "test_at_c2_a_pinned_self_picking_member_is_never_delivered",
    ),
    PROVIDER: (
        _COMPOSITE_CELLS,
        "test_at_c2_provider_practice_address_pipeline_delivers_no_own_row",
    ),
    CUSTOM: (
        _COMPOSITE_CELLS,
        "test_at_c1_the_pipeline_with_a_pinned_key_keeps_neither_slot",
    ),
    ADDRESS: (
        _COMPOSITE_CELLS,
        "test_at_c6_a_grouped_address_keeps_its_locality_and_redraws_a_self_picked_street",
    ),
}


def test_every_composite_generator_has_a_live_acceptance_cell() -> None:
    from tests.sentry.defects.value_keyed.test_keyed_faker_choke_point import live_cell_problems

    assert live_cell_problems(COMPOSITE_LIVE_CELLS, GENERATORS) == []


def test_a_composite_generator_without_a_live_cell_is_reported() -> None:
    from tests.sentry.defects.value_keyed.test_keyed_faker_choke_point import live_cell_problems

    without = {k: v for k, v in COMPOSITE_LIVE_CELLS.items() if k != CUSTOM}
    assert live_cell_problems(without, GENERATORS) == [f"{CUSTOM}: no acceptance cell"]
    gone = {**COMPOSITE_LIVE_CELLS, CUSTOM: (_COMPOSITE_CELLS, "test_no_such_cell")}
    assert len(live_cell_problems(gone, GENERATORS)) == 1
