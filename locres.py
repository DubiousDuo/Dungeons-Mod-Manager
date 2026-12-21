"""The game's text files (.locres, layout version 2): read one, find what a mod changed, combine several, write one.

A text file is a list of namespaces, each holding keys, and each key points at a string. A mod's text file is the
game's own with some strings changed (or keys added), so comparing it with the game's own shows what the mod did.
Standard library only.
"""
import struct


class Unreadable(ValueError):
    """A text file this module does not read, with a reason in words for the player."""


def _fstring(text):
    new = text + "\0"
    wide = not new.isascii()
    return struct.pack("<i", -len(new) if wide else len(new)) + new.encode("utf-16-le" if wide else "ascii")


def parse(data):
    """{namespace: (namespace hash, {key: (key hash, source hash, text)})}, and the 16 bytes the file starts with."""
    at = 16

    def take(layout):
        nonlocal at
        value = struct.unpack_from("<" + layout, data, at)[0]
        at += struct.calcsize("<" + layout)
        return value

    def text():
        nonlocal at
        length = take("i")
        raw = data[at:at + (length if length >= 0 else -length * 2)]
        at += len(raw)
        return raw.decode("latin-1" if length >= 0 else "utf-16-le").rstrip("\0")

    try:
        if len(data) < 29:
            raise Unreadable("it is too short to be a text file")
        version = take("B")
        if version != 2:
            raise Unreadable(f"it is text file layout {version}, and only layout 2 (the game's own) is read")
        strings_at = take("q")
        take("i")                                   # how many keys there are in all
        spaces = []
        for _ in range(take("I")):
            space_hash, space = take("I"), text()
            keys = []
            for _ in range(take("I")):
                key_hash, key, source_hash, index = take("I"), text(), take("I"), take("i")
                keys.append((key, key_hash, source_hash, index))
            spaces.append((space, space_hash, keys))
        if at != strings_at:
            raise Unreadable("its layout is not the one expected")
        strings = []
        for _ in range(take("i")):
            strings.append(text())
            take("i")
        if at != len(data):
            raise Unreadable("its string list is not at the end")
        return ({space: (space_hash, {key: (key_hash, source_hash, strings[index])
                                      for key, key_hash, source_hash, index in keys})
                 for space, space_hash, keys in spaces}, bytes(data[:16]))
    except (struct.error, IndexError, UnicodeDecodeError):
        raise Unreadable("it is damaged")


def changes(stock, mod):
    """What `mod` has that `stock` does not: {(namespace, key): (namespace hash, key hash, source hash, text)}.
    A key the mod leaves out is not counted: a text file that drops keys is not asking for them to be removed."""
    out = {}
    for space, (space_hash, keys) in mod.items():
        known = stock.get(space, (None, {}))[1]
        for key, (key_hash, source_hash, text) in keys.items():
            if key not in known or known[key][2] != text:
                out[space, key] = (space_hash, key_hash, source_hash, text)
    return out


def combine(stock, layers):
    """The game's text with each layer's changes on top, the later layer winning, and where two layers gave the same
    key different words. layers: [(name, {(namespace, key): change})], lowest priority first.
    Returns (table, clashes); a clash is {"namespace", "key", "first": (name, text), "second": (name, text)}."""
    table = {space: (space_hash, dict(keys)) for space, (space_hash, keys) in stock.items()}
    last, clashes = {}, []
    for name, found in layers:
        for (space, key), (space_hash, key_hash, source_hash, text) in found.items():
            before = last.get((space, key))
            if before and before[1] != text:
                clashes.append({"namespace": space, "key": key, "first": before, "second": (name, text)})
            last[space, key] = (name, text)
            table.setdefault(space, (space_hash, {}))[1][key] = (key_hash, source_hash, text)
    return table, clashes


def write(table, magic):
    """A text file (layout 2) holding `table`. Strings that are the same are stored once."""
    strings, counts = {}, {}
    for _, keys in table.values():
        for _, _, text in keys.values():
            strings.setdefault(text, len(strings))
            counts[text] = counts.get(text, 0) + 1
    total = sum(len(keys) for _, keys in table.values())
    out = bytearray(magic) + struct.pack("<B", 2) + b"\0" * 8 + struct.pack("<i", total)
    out += struct.pack("<I", len(table))
    for space, (space_hash, keys) in table.items():
        out += struct.pack("<I", space_hash) + _fstring(space) + struct.pack("<I", len(keys))
        for key, (key_hash, source_hash, text) in keys.items():
            out += struct.pack("<I", key_hash) + _fstring(key) + struct.pack("<Ii", source_hash, strings[text])
    struct.pack_into("<q", out, 17, len(out))
    out += struct.pack("<i", len(strings))
    for text in strings:
        out += _fstring(text) + struct.pack("<i", counts[text])
    return bytes(out)
