"""Small helpers for pulling symbol definitions out of KiCad .kicad_sym libraries (text level, paren matching)."""
from __future__ import annotations

import re


def block_at(text: str, start: int) -> str:
    """Return the balanced (...) block that starts at text[start] == '('. Quote aware."""
    depth = 0
    i = start
    in_str = False
    while i < len(text):
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        i += 1
    raise ValueError("unbalanced")


def find_symbol(lib_text: str, name: str) -> str:
    m = re.search(r'\n\t\(symbol "%s"\n' % re.escape(name), lib_text)
    if not m:
        raise KeyError(name)
    return block_at(lib_text, m.start() + 1)


def resolve_symbol(lib_text: str, name: str) -> str:
    """Symbol text with `extends` flattened (base graphics + derived name)."""
    blk = find_symbol(lib_text, name)
    m = re.search(r'\(extends "([^"]+)"\)', blk)
    if not m:
        return blk
    base = resolve_symbol(lib_text, m.group(1))
    # rename base -> derived (outer name and unit sub-symbol names)
    base_name = m.group(1)
    out = base.replace('(symbol "%s"' % base_name, '(symbol "%s"' % name, 1)
    out = re.sub(r'\(symbol "%s_(\d+_\d+)"' % re.escape(base_name), r'(symbol "%s_\1"' % name, out)
    # derived properties (Value, Datasheet, Description, ki_*) override the base
    for pm in re.finditer(r'\n\t\t\(property "([^"]+)" "([^"]*)"', blk):
        key, val = pm.group(1), pm.group(2)
        out = re.sub(r'(\(property "%s" )"[^"]*"' % re.escape(key), lambda mm: mm.group(1) + '"' + val + '"', out, count=1)
    return out


def with_lib_prefix(block: str, lib: str, name: str) -> str:
    """Rename the outer symbol to `lib:name` (unit sub-symbols keep their plain names), as in a schematic's lib_symbols."""
    return block.replace('(symbol "%s"' % name, '(symbol "%s:%s"' % (lib, name), 1)


def pins(block: str) -> list[tuple[str, str, float, float, float]]:
    """(number, name, x, y, angle) for every pin of a symbol block."""
    out = []
    for m in re.finditer(r'\(pin (\w+) (\w+)\s+\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)\s+\(length [-\d.]+\)(?:\s+\(hide yes\))?\s+\(name "([^"]*)".*?\)\s+\(number "([^"]*)"', block, re.S):
        out.append((m.group(7), m.group(6), float(m.group(3)), float(m.group(4)), float(m.group(5))))
    return out
