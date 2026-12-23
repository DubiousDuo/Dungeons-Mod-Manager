"""Which .pak mods replace the same files. Only each pak's list of files is read; nothing is changed or unpacked."""
import hashlib
import re
import struct
from pathlib import Path

MAGIC = struct.pack("<I", 0x5A6F12E1)


def file_names(path):
    """The files a pak holds, by their path in the game, or None if its list cannot be read (locked, or not 4.22's)."""
    found = file_list(path)
    return None if found is None else [name for name, _ in found]


def file_list(path):
    """The same, each with the fingerprint (SHA-1) the pak keeps of its contents: [(path, fingerprint)]."""
    try:
        with open(path, "rb") as file:
            length = file.seek(0, 2)
            file.seek(max(0, length - 256))
            tail = file.read()
            at = tail.rfind(MAGIC)
            if at < 1:
                return None
            _, version, offset, size = struct.unpack_from("<IiQQ", tail, at)
            if not 3 <= version <= 8 or offset + size > length:
                return None
            file.seek(offset)
            index = file.read(size)
        if hashlib.sha1(index).digest() != tail[at + 24:at + 44]:
            return None                             # locked (or damaged)
        short_method = version == 8 and len(tail) - at - 44 == 4 * 32      # 4.22's own version 8
        here = 0

        def take(layout):
            nonlocal here
            values = struct.unpack_from("<" + layout, index, here)
            here += struct.calcsize("<" + layout)
            return values[0]

        def text():
            nonlocal here
            count = take("i")
            bytes_long = -count * 2 if count < 0 else count
            raw = index[here:here + bytes_long]
            here += bytes_long
            return raw.decode("utf-16-le" if count < 0 else "utf-8", errors="replace").rstrip("\0")

        mount = text()
        found = []
        for _ in range(take("i")):
            name = mount + text()
            here += 24                              # offset, size, size unpacked
            method = take("B" if short_method else "I")
            digest = index[here:here + 20]
            here += 20
            if method:
                blocks = take("I")                  # first: take moves "here" itself
                here += blocks * 16                 # where each compressed block is
            here += 5                               # locked flag, block size
            while name.startswith("../"):
                name = name[3:]
            found.append((name.lstrip("/"), digest))
        return found
    except (OSError, struct.error):
        return None


def priority(name):
    """Sorts paks of one folder the way the game prefers them: a "_P" (patch) name first, then the later name."""
    patch = re.search(r"(?:_(\d+))?_p$", name, re.IGNORECASE)
    return (int(patch[1] or 0) + 1 if patch else 0, name.lower())


def conflicts(folder, names, handled=()):
    """For the .pak mods of these names: each group of paks sharing files, with the one the game should use.
    handled: paths (in lower case) that are dealt with another way, such as text files that are combined.
    A file that is the same in all of them is no conflict: it makes no difference which one the game uses."""
    holders = {}
    for name in names:
        for path, digest in file_list(Path(folder) / (name + ".pak")) or []:
            if path.lower() not in handled:
                _, holding, prints = holders.setdefault(path.lower(), (path, [], set()))       # the game ignores case
                holding.append(name)
                prints.add(digest if any(digest) else name)        # no fingerprint kept: taken to be different
    groups = {}
    for path, paks, prints in holders.values():
        if len(paks) > 1 and len(prints) > 1:
            groups.setdefault(tuple(paks), []).append(path)
    return [{"paks": list(paks), "winner": max(paks, key=priority), "count": len(files), "files": sorted(files)[:100]}
            for paks, files in groups.items()]
