"""Which choices of a Python program went both ways while it ran: a comparison with another program says nothing of a choice that never did.

Needs Python 3.14, whose monitor tells the two ways of a jump apart."""
import collections
import dis
import sys

WENT = set()


def codes(c):
    yield c
    for k in c.co_consts:
        if hasattr(k, "co_code") and k.co_name != "__annotate__":
            yield from codes(k)


def watch(functions):
    """Notes in WENT which way each choice of these functions goes, by where it stands."""
    m = sys.monitoring
    if m.get_tool(1):
        return
    m.use_tool_id(1, "both ways")

    def went(c, at, to):
        WENT.add((c.co_filename, c.co_qualname, c.co_firstlineno, at, to))
        return m.DISABLE
    kinds = m.events.BRANCH_LEFT, m.events.BRANCH_RIGHT
    for k in kinds:
        m.register_callback(1, k, went)
    for f in functions:
        for c in codes(f.__code__):
            m.set_local_events(1, c, sum(kinds))


def hidden(before):
    """Whether a jump is Python's own and not a choice in the source: that `any` is still the built-in one, or how a `with` ends on an error."""
    return any(i.opname == "WITH_EXCEPT_START" for i in before[-2:]) or len(before) > 1 and before[-1].opname == "IS_OP" and before[-2].opname == "LOAD_COMMON_CONSTANT"


def one_way(went, functions, never):
    """The lines with choices that didn't go both ways. `never` has those that can't, by line: how many there are in it, and why."""
    ways = collections.defaultdict(set)
    for *where, to in went:
        ways[tuple(where)].add(to)
    out = collections.Counter()
    for f in functions:
        source = open(f.__code__.co_filename, encoding="utf-8").read().split("\n")
        for c in codes(f.__code__):
            jumps = [i for i in dis.get_instructions(c) if i.opname != "CACHE"]
            for k, i in enumerate(jumps):
                if "POP_JUMP" in i.opname and len(ways[c.co_filename, c.co_qualname, c.co_firstlineno, i.offset]) < 2 and not hidden(jumps[:k]):
                    out[f.__code__.co_filename.rsplit("/", 1)[-1], i.positions.lineno, source[i.positions.lineno - 1].strip()] += 1
    return [f"{f}:{n}: {line} ({count} of its choices)" for (f, n, line), count in sorted(out.items()) if count > never.get(line, (0,))[0]]
