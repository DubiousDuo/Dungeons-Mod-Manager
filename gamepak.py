"""Read files out of Unreal .pak files, and write a plain one. No key is kept in this file.

Standard library only: AES comes from Windows itself (bcrypt.dll). Reads Unreal .pak versions 3 to 8.
The game's own paks are locked with a key the player enters; mod paks are not locked.
"""
import ctypes
import hashlib
import struct
import zlib
from pathlib import Path

MAGIC = 0x5A6F12E1
WRONG_KEY = "That key does not open the game's files. Check that it was copied whole."


def parse_key(text):
    """The 32 bytes of a key written as 64 hex digits, with or without 0x."""
    text = "".join(str(text).split()).strip("\"'")
    if text[:2].lower() == "0x":
        text = text[2:]
    try:
        key = bytes.fromhex(text)
    except ValueError:
        key = b""
    if len(key) != 32:
        raise ValueError("The key should be 64 characters, 0-9 and A-F, often written with 0x in front.")
    return key


class Aes:
    """AES-256 in ECB mode, which is how Unreal locks its paks."""

    def __init__(self, key):
        from ctypes import wintypes as W
        self.dll = ctypes.WinDLL("bcrypt")
        self.algorithm, self.key = W.HANDLE(), W.HANDLE()
        self.ok(self.dll.BCryptOpenAlgorithmProvider(ctypes.byref(self.algorithm), "AES", None, 0))
        mode = ctypes.create_unicode_buffer("ChainingModeECB")
        self.ok(self.dll.BCryptSetProperty(self.algorithm, "ChainingMode", mode, ctypes.sizeof(mode), 0))
        self.ok(self.dll.BCryptGenerateSymmetricKey(self.algorithm, ctypes.byref(self.key), None, 0, key, len(key), 0))

    def ok(self, status):
        if status:
            raise OSError(f"Windows refused to decrypt (status {status & 0xFFFFFFFF:08X})")

    def run(self, data, encrypt=False):
        work = self.dll.BCryptEncrypt if encrypt else self.dll.BCryptDecrypt
        out, done = ctypes.create_string_buffer(len(data)), ctypes.c_ulong()
        self.ok(work(self.key, data, len(data), None, None, 0, out, len(data), ctypes.byref(done), 0))
        return out.raw[:done.value]


def aligned(size):
    return (size + 15) & ~15


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, layout):
        values = struct.unpack_from("<" + layout, self.data, self.at)
        self.at += struct.calcsize("<" + layout)
        return values if len(values) > 1 else values[0]

    def text(self):
        length = self.take("i")
        wide = length < 0
        size = -length * 2 if wide else length
        raw = self.data[self.at:self.at + size]
        self.at += size
        return raw.decode("utf-16-le" if wide else "utf-8", errors="replace").rstrip("\0")


def read_entry(r, version, short_method, methods):
    offset, size, unpacked = r.take("qqq")
    number = r.take("B" if short_method else "I")
    r.take("20s")
    blocks = []
    if number:
        blocks = [r.take("qq") for _ in range(r.take("I"))]
    locked, block_size = r.take("BI")
    if not number:
        method = None
    elif version >= 8:
        method = methods[number - 1].lower()
    else:
        method = "zlib" if number == 1 else f"method {number}"
    return {"offset": offset, "size": size, "unpacked": unpacked, "method": method, "blocks": blocks,
            "locked": bool(locked), "block_size": block_size}


def read_index(path, key):
    """(entries by name, version). key may be None for a pak that is not locked."""
    with open(path, "rb") as file:
        length = file.seek(0, 2)
        file.seek(max(0, length - 256))
        tail = file.read()
        at = tail.rfind(struct.pack("<I", MAGIC))
        if at < 1:
            raise ValueError(f"{Path(path).name} is not a pak this kit can read")
        _, version, offset, size = struct.unpack_from("<IiQQ", tail, at)
        digest = tail[at + 24:at + 44]
        if not 3 <= version <= 8:
            raise ValueError(f"{Path(path).name} is pak version {version}, which this kit does not read")
        rest = tail[at + 44:]
        methods = [rest[i:i + 32].split(b"\0")[0].decode("ascii", "replace") for i in range(0, len(rest), 32)]
        locked = version >= 4 and tail[at - 1] == 1
        file.seek(offset)
        index = file.read(aligned(size) if locked else size)
    if locked:
        if not key:
            raise ValueError("The game's files are locked: a key is needed.")
        index = Aes(key).run(index)[:size]
    if hashlib.sha1(index).digest() != digest:
        raise ValueError(WRONG_KEY if locked else f"{Path(path).name} is damaged")
    r = Reader(index)
    mount = r.text()
    short_method = version == 8 and len(methods) == 4
    entries = {}
    for _ in range(r.take("I")):
        name = r.text()
        entries[mount + name] = read_entry(r, version, short_method, methods)
    return entries, (version, short_method, methods)


def read_data(file, entry, shape, aes):
    """One file's bytes. Each is stored behind a second copy of its index record."""
    version, short_method, methods = shape
    file.seek(entry["offset"])
    head = Reader(file.read(64 + 16 * len(entry["blocks"])))
    read_entry(head, version, short_method, methods)

    def piece(at, size):
        file.seek(at)
        raw = file.read(aligned(size) if entry["locked"] else size)
        return aes.run(raw)[:size] if entry["locked"] else raw

    if not entry["method"]:
        data = piece(entry["offset"] + head.at, entry["size"])
    elif entry["method"] == "zlib":
        base = entry["offset"] if version >= 5 else 0
        data = b"".join(zlib.decompress(piece(base + start, end - start)) for start, end in entry["blocks"])
    else:
        raise ValueError(f"packed with {entry['method']}, which this kit does not read")
    if len(data) != entry["unpacked"]:
        raise ValueError("came out the wrong size")
    return data


def find_paks(folder):
    """The game's own paks, from the game's folder or any folder above them. Mods are left out."""
    folder = Path(folder)
    for paks in (folder, folder / "Dungeons" / "Content" / "Paks", folder / "Content" / "Paks"):
        found = sorted(paks.glob("pakchunk*.pak"), key=lambda p: (p.stem.endswith("_P"), p.name))
        if found:
            return found
    raise ValueError(f"No game files (pakchunk*.pak) in {folder}")


def write_pak(path, files):
    """An uncompressed, unencrypted version 3 .pak, the kind Dungeons loads from its ~mods folder.

    files: {"Dungeons/Content/...": bytes}
    """
    def text(value):
        raw = value.encode("utf-8") + b"\0"
        return struct.pack("<i", len(raw)) + raw

    def record(offset, content):
        # offset, size, size unpacked, compression, hash, encrypted, compression block size
        return struct.pack("<qqqi20sBI", offset, len(content), len(content), 0, hashlib.sha1(content).digest(), 0, 0)

    body, index = bytearray(), bytearray(text("../../../") + struct.pack("<i", len(files)))
    for name, content in files.items():
        index += text(name) + record(len(body), content)
        body += record(0, content) + content
    footer = struct.pack("<IiQQ20s", 0x5A6F12E1, 3, len(body), len(index), hashlib.sha1(index).digest())
    fresh = Path(str(path) + ".tmp")
    fresh.write_bytes(bytes(body + index) + footer)
    fresh.replace(path)
