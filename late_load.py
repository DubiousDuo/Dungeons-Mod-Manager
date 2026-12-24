"""Load UE4SS.dll into Minecraft Dungeons after it has had time to reach the menu.

usage: late_load.py <path to UE4SS.dll> [seconds to wait] [--early | --when-names | --when-level] [--on-key] [--map-fix] [--world-fix] [--keep-alive] [--undo-hooks] [--at-lobby] [--at-menu]
  --at-lobby    load when the lobby (camp) has loaded, instead of after a time; F8 still loads it by hand
  --at-menu     the same, but load as soon as the main menu is there
  --undo-hooks  test mode: after UE4SS starts, put the game code back as it was

With --map-fix it first adds one missing check to the running game (the files on disk
are not touched): during a map load the game reads LocalPlayerController->CameraManager
even when there is no player controller yet, and crashes (exe+0xB9CFFB).
"""
import ctypes as C, ctypes.wintypes as W, os, shutil, struct, subprocess, sys, threading, time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))   # -I leaves this folder out
from notice import Notice, game_window, responds  # noqa: E402

SETTLE = 1.0    # seconds the game must have been running the level before UE4SS goes in

EXE = "Dungeons-Win64-Shipping.exe"

# mov rbx,[rax+3C8h] - reads the camera manager from the controller held in rax
FIX_AT = 0xB9CFFB
ORIGINAL = bytes.fromhex("488B98C8030000")
# the bytes just after it, checked too so a changed game version is left alone
FOLLOWING = bytes.fromhex("4885DB7430")


def jump(src, dst):
    return b"\xE9" + struct.pack("<i", dst - (src + 5))


# --world-fix: after a level load the game asks the game instance for "the current world".
# With UE4SS in, the game instance can come up with no link to a world (crash exe+0x2364E26).
# At both places that ask, the new world is in rsi and its game instance in rbx. The stub
# remembers the last healthy pair and repairs a broken one before the question is asked.
WORLD_SITES = (0x2370416, 0x237333A)                  # UWorld::SetGameMode, seamless travel
WORLD_ORIGINAL = bytes.fromhex("488BD0488BCB")        # mov rdx,rax / mov rcx,rbx
WORLD_FOLLOWING = bytes.fromhex("FF97F0020000")       # call [rdi+2F0h] (create game mode)
COUNTERS = ("level loads", "world was empty", "world was a different one",
            "no world context", "context restored", "game instance swapped")
FIELDS = ("instance", "context", "world", "vtable", "class", "name", "flags")
STUB_SPACING, DATA_AT, DATA_SIZE = 0x200, 0x400, 0x140
# data layout: counters at 0, healthy instance/context/vtable at 20h/28h/30h,
# then the last four level loads, 40h bytes each, from 40h


def build_world_stub(at, back, data):
    """Code placed at address `at`, returning to `back`, using the block at `data`."""
    code, labels, jumps = bytearray(), {}, []

    def emit(text):
        code.extend(bytes.fromhex(text))

    def branch(opcode, label):  # short jump, filled in once the label is known
        emit(opcode + "00")
        jumps.append((len(code), label))

    def label(name):
        labels[name] = len(code)

    emit("49BB")                         # mov r11, data
    code.extend(struct.pack("<Q", data))
    emit("F041FF03")                     # lock inc dword [r11]     level loads
    emit("458B13 41FFCA 4183E203")       # r10 = (loads - 1) & 3
    emit("49C1E206 4D01DA 4983C240")     # r10 = data + 40h + r10 * 40h
    emit("49891A")                       # record: instance
    emit("488B4B30 49894A08")            # context (kept in rcx)
    emit("49897210")                     # world
    emit("488B13 49895218")              # vtable
    emit("488B5310 49895220")            # class
    emit("488B5318 49895228")            # name
    emit("488B5308 49895230")            # flags and index
    emit("4885C9")                       # test rcx,rcx
    branch("74", "broken")
    emit("49895B20 49894B28")            # healthy: remember instance, context
    emit("488B13 49895330")              # and its vtable
    branch("EB", "set_world")

    label("broken")
    emit("F041FF430C")                   # no world context
    emit("498B5320 4885D2")              # rdx = healthy instance
    branch("74", "done")
    emit("4D8B4B30 4C390A")              # still the same kind of object?
    branch("75", "done")
    emit("498B4B28")                     # rcx = healthy context
    emit("4839D3")                       # is it this very instance?
    branch("74", "same")
    emit("48899660010000")               # no: world->OwningGameInstance = healthy one
    emit("4889D3 488B3B")                # rbx = it, rdi = its vtable
    emit("F041FF4314")                   # game instance swapped
    branch("EB", "give")
    label("same")
    emit("F041FF4310")                   # context restored
    label("give")
    emit("48894B30")                     # instance->WorldContext = context

    label("set_world")
    emit("4839B168020000")               # cmp [rcx+268h],rsi       already the new world?
    branch("74", "done")
    emit("4883B96802000000")             # cmp qword [rcx+268h],0
    branch("74", "empty")
    emit("F041FF4308")                   # world was a different one
    branch("EB", "write")
    label("empty")
    emit("F041FF4304")                   # world was empty
    label("write")
    emit("4889B168020000")               # mov [rcx+268h],rsi

    label("done")
    code.extend(WORLD_ORIGINAL)
    code.extend(jump(at + len(code), back))

    for end, name in jumps:
        offset = labels[name] - end
        assert 0 <= offset < 128, name
        code[end - 1] = offset
    return bytes(code)


def build_patch(site, cave):
    """Return (code for the cave, replacement for the original instruction)."""
    back = site + len(ORIGINAL)
    code = bytes.fromhex("4885C0")            # test rax,rax
    code += bytes([0x74, len(ORIGINAL) + 5])  # jz empty
    code += ORIGINAL                          # mov rbx,[rax+3C8h]
    code += jump(cave + len(code), back)
    code += bytes.fromhex("31DB")             # empty: xor ebx,ebx
    code += jump(cave + len(code), back)
    return code, jump(site, cave) + b"\x90" * (len(ORIGINAL) - 5)


k = C.WinDLL("kernel32", use_last_error=True)
ntdll = C.WinDLL("ntdll")


def proto(name, res, *args):
    f = getattr(k, name)
    f.restype, f.argtypes = res, list(args)
    return f


OpenProcess = proto("OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
Alloc = proto("VirtualAllocEx", C.c_void_p, W.HANDLE, C.c_void_p, C.c_size_t, W.DWORD, W.DWORD)
Protect = proto("VirtualProtectEx", W.BOOL, W.HANDLE, C.c_void_p, C.c_size_t, W.DWORD, C.POINTER(W.DWORD))
Read = proto("ReadProcessMemory", W.BOOL, W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p)
Write = proto("WriteProcessMemory", W.BOOL, W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p)
Flush = proto("FlushInstructionCache", W.BOOL, W.HANDLE, C.c_void_p, C.c_size_t)
Modules = proto("K32EnumProcessModulesEx", W.BOOL, W.HANDLE, C.POINTER(C.c_void_p), W.DWORD, C.POINTER(W.DWORD), W.DWORD)
Thread = proto("CreateRemoteThread", W.HANDLE, W.HANDLE, C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p, W.DWORD, C.c_void_p)
Module = proto("GetModuleHandleW", C.c_void_p, W.LPCWSTR)
Proc = proto("GetProcAddress", C.c_void_p, C.c_void_p, C.c_char_p)
Wait = proto("WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
ExitThread = proto("GetExitCodeThread", W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
for name in ("NtSuspendProcess", "NtResumeProcess"):
    getattr(ntdll, name).argtypes = [W.HANDLE]


def find_pid():
    r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE}", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True, errors="replace",
                       creationflags=subprocess.CREATE_NO_WINDOW)
    for line in r.stdout.splitlines():
        parts = line.strip('"').split('","')
        if parts[0].lower() == EXE.lower():
            return int(parts[1])


def fail(what):
    sys.exit(f"{what} failed, Windows error {C.get_last_error()}")


def read(h, addr, size):
    buf = (C.c_ubyte * size)()
    return bytes(buf) if Read(h, addr, buf, size, None) else None


def alloc_near(h, target, size):
    """Executable memory within reach of a 32-bit jump from target."""
    for step in range(1, 0x4000):
        for hint in (target - step * 0x10000, target + step * 0x10000):
            p = Alloc(h, hint & ~0xFFFF, size, 0x3000, 0x40)
            if p:
                return p


def apply_fix(h):
    mods = (C.c_void_p * 1)()
    need = W.DWORD()
    if not Modules(h, mods, C.sizeof(mods), C.byref(need), 3):
        return "not applied: could not find the game module"
    site = mods[0] + FIX_AT
    found = read(h, site, len(ORIGINAL) + len(FOLLOWING))
    if found != ORIGINAL + FOLLOWING:
        return "not applied: the game code there is not what was expected"
    cave = alloc_near(h, site, 0x1000)
    if not cave:
        return "not applied: no free memory near the game code"
    code, patch = build_patch(site, cave)
    if not Write(h, cave, code, len(code), None):
        return "not applied: could not write the new code"
    old = W.DWORD()
    ntdll.NtSuspendProcess(h)  # nothing may run the instruction while it changes
    try:
        if not Protect(h, site, len(patch), 0x40, C.byref(old)):
            return f"not applied: the game code is protected (error {C.get_last_error()})"
        ok = Write(h, site, patch, len(patch), None)
        Protect(h, site, len(patch), old.value, C.byref(old))
        Flush(h, site, len(patch))
    finally:
        ntdll.NtResumeProcess(h)
    return "applied" if ok and read(h, site, len(patch)) == patch else "not applied: write failed"


def apply_world_fix(h):
    """Return (message, address of the counters or None)."""
    mods = (C.c_void_p * 1)()
    need = W.DWORD()
    if not Modules(h, mods, C.sizeof(mods), C.byref(need), 3):
        return "not applied: could not find the game module", None
    sites = [mods[0] + rva for rva in WORLD_SITES]
    for site in sites:  # check every place before changing any
        if read(h, site, 12) != WORLD_ORIGINAL + WORLD_FOLLOWING:
            return "not applied: the game code there is not what was expected", None
    cave = alloc_near(h, sites[0], 0x1000)
    if not cave:
        return "not applied: no free memory near the game code", None
    patches = []
    for n, site in enumerate(sites):
        at = cave + STUB_SPACING * n
        code = build_world_stub(at, site + len(WORLD_ORIGINAL), cave + DATA_AT)
        if not Write(h, at, code, len(code), None):
            return "not applied: could not write the new code", None
        patches.append((site, jump(site, at) + b"\x90"))
    ok = True
    ntdll.NtSuspendProcess(h)
    try:
        for site, patch in patches:
            old = W.DWORD()
            done = Protect(h, site, len(patch), 0x40, C.byref(old)) and Write(h, site, patch, len(patch), None)
            if done:
                Protect(h, site, len(patch), old.value, C.byref(old))
                Flush(h, site, len(patch))
            ok = ok and bool(done)
    finally:
        ntdll.NtResumeProcess(h)
    if not ok or any(read(h, site, len(patch)) != patch for site, patch in patches):
        return "not applied: write failed", None
    return "applied", cave + DATA_AT


def report_shutdown(h, data, printed):
    raw = read(h, data, SHUT_SIZE + 4)
    if not raw:
        return printed
    if struct.unpack_from("<I", raw, SHUT_SIZE)[0]:
        print(time.strftime("%H:%M:%S"), "the game is quitting - its shutdown was let through", flush=True)
        Write(h, data + SHUT_SIZE, bytes(4), 4, None)
    calls = struct.unpack_from("<I", raw)[0]
    if calls > printed:
        obj, used = struct.unpack_from("<2Q", raw, 8)
        stack = struct.unpack_from(f"<{min(used, STACK_SLOTS)}Q", raw, 0x18)
        print(time.strftime("%H:%M:%S"), f"BLOCKED a game instance shutdown (call {calls}, object {obj:X}), called from:")
        for line in describe_callers(h, stack):
            print("    ", line)
        sys.stdout.flush()
    return calls


def report_world_fix(h, data, shutdown=None):
    """Print what the stubs saw, until the game closes."""
    printed, blocked = 0, 0
    print("watching level loads until the game closes...", flush=True)
    while raw := read(h, data, DATA_SIZE):  # reading fails once the game is gone
        if shutdown:
            blocked = report_shutdown(h, shutdown, blocked)
        counts = struct.unpack_from("<6I", raw)
        if counts[0] > printed:
            now = time.strftime("%H:%M:%S")
            for n in range(max(printed, counts[0] - 4), counts[0]):
                record = struct.unpack_from("<7Q", raw, 0x40 + 0x40 * (n & 3))
                print(now, f"load {n + 1}:", ", ".join(f"{k} {v:X}" for k, v in zip(FIELDS, record)))
            print(now, ", ".join(f"{k}: {v}" for k, v in zip(COUNTERS, counts)), flush=True)
            printed = counts[0]
        time.sleep(0.25)
    print("game closed", time.strftime("%H:%M:%S"), flush=True)


# --keep-alive: with UE4SS in, something shuts the game instance down during a level load.
# That removes the local player and wipes the world link (black screen, or the crashes above).
# UDungeonsGameInstance::Shutdown is made to record who called it and do nothing - except when the call is the
# engine's own, made as the game quits: blocking that one crashed the game on the way out.
QUIT_RETURN = 0x1F5A901                                # where that call returns to
QUIT_CALL = bytes.fromhex("FF9060020000")              # call [rax+260h], just before it
SHUTDOWN_AT = 0x782D60
SHUTDOWN_ORIGINAL = bytes.fromhex("48894C2408")        # mov [rsp+8],rcx
SHUTDOWN_FOLLOWING = bytes.fromhex("56574881ECD8010000")
SHUT_DATA_AT = 0x100                                   # calls, object, then a copy of the stack
STACK_SLOTS = 128
SHUT_SIZE = 0x18 + 8 * STACK_SLOTS


def build_shutdown_stub(data, at, site, quit_return):
    """Goes in front of the function, at address `at`. A call that returns to `quit_return` is counted and carried
    out; any other is noted with its stack, and returns without doing anything."""
    allow = bytes.fromhex("49BB") + struct.pack("<Q", data + SHUT_SIZE)   # mov r11, the quit counter
    allow += bytes.fromhex("F041FF03")                       # lock inc dword [r11]
    allow += SHUTDOWN_ORIGINAL                               # mov [rsp+8],rcx
    code = bytes.fromhex("48B8") + struct.pack("<Q", quit_return)         # mov rax, quit_return
    code += bytes.fromhex("48390424")                        # cmp [rsp],rax
    code += bytes([0x75, len(allow) + 5])                    # jne block
    code += allow
    code += jump(at + len(code), site + len(SHUTDOWN_ORIGINAL))
    code += bytes.fromhex("49BB") + struct.pack("<Q", data)  # block: mov r11, data
    code += bytes.fromhex("49894B08")                        # mov [r11+8],rcx
    code += bytes.fromhex("654C8B0C2508000000")              # mov r9,gs:[8]     top of this stack
    code += bytes.fromhex("4531D2")                          # xor r10d,r10d
    loop = bytes.fromhex("4A8D04D4"                          # lea rax,[rsp+r10*8]
                         "4C39C8"                            # cmp rax,r9
                         "7311"                              # jae stop
                         "488B00"                            # mov rax,[rax]
                         "4B8944D318"                        # mov [r11+r10*8+18h],rax
                         "41FFC2"                            # inc r10d
                         "4183FA7F")                         # cmp r10d,127
    code += loop + bytes([0x7E, (-(len(loop) + 2)) & 0xFF])  # jle loop
    code += bytes.fromhex("4D895310")                        # stop: mov [r11+10h],r10
    code += bytes.fromhex("F041FF03")                        # lock inc dword [r11]
    code += bytes.fromhex("31C0C3")                          # xor eax,eax / ret
    return code


def apply_keep_alive(h):
    """Return (message, address of the record or None)."""
    mods = (C.c_void_p * 1)()
    need = W.DWORD()
    if not Modules(h, mods, C.sizeof(mods), C.byref(need), 3):
        return "not applied: could not find the game module", None
    site = mods[0] + SHUTDOWN_AT
    if read(h, site, 14) != SHUTDOWN_ORIGINAL + SHUTDOWN_FOLLOWING:
        return "not applied: the game code there is not what was expected", None
    cave = alloc_near(h, site, 0x1000)
    if not cave:
        return "not applied: no free memory near the game code", None
    quit_return = mods[0] + QUIT_RETURN
    if read(h, quit_return - len(QUIT_CALL), len(QUIT_CALL)) != QUIT_CALL:
        quit_return = 0  # not the build this was read from: block every call, as before
    code = build_shutdown_stub(cave + SHUT_DATA_AT, cave, site, quit_return)
    assert len(code) <= SHUT_DATA_AT
    if not Write(h, cave, code, len(code), None):
        return "not applied: could not write the new code", None
    patch = jump(site, cave)
    old = W.DWORD()
    ntdll.NtSuspendProcess(h)
    try:
        ok = Protect(h, site, len(patch), 0x40, C.byref(old)) and Write(h, site, patch, len(patch), None)
        if ok:
            Protect(h, site, len(patch), old.value, C.byref(old))
            Flush(h, site, len(patch))
    finally:
        ntdll.NtResumeProcess(h)
    if not ok or read(h, site, len(patch)) != patch:
        return "not applied: write failed", None
    return "applied", cave + SHUT_DATA_AT


def module_list(h):
    """(name, base, size) of every module in the game."""
    psapi = C.WinDLL("psapi")
    mods = (C.c_void_p * 512)()
    need = W.DWORD()
    if not psapi.EnumProcessModulesEx(W.HANDLE(h), mods, C.sizeof(mods), C.byref(need), 3):
        return []

    class Info(C.Structure):
        _fields_ = [("base", C.c_void_p), ("size", W.DWORD), ("entry", C.c_void_p)]

    out = []
    for i in range(min(need.value // C.sizeof(C.c_void_p), 512)):
        name, info = C.create_unicode_buffer(260), Info()
        psapi.GetModuleBaseNameW(W.HANDLE(h), C.c_void_p(mods[i]), name, 260)
        if psapi.GetModuleInformation(W.HANDLE(h), C.c_void_p(mods[i]), C.byref(info), C.sizeof(info)):
            out.append((name.value, mods[i], info.size))
    return out


def follows_call(h, address):
    """True if the instruction ending just before this address is a call."""
    raw = read(h, address - 7, 7)
    if not raw:
        return False
    if raw[2] == 0xE8:                                  # call rel32
        return True
    for length in (2, 3, 6, 7):                         # call through a register or memory
        first, modrm = raw[7 - length], raw[8 - length]
        if first == 0xFF and modrm >> 3 & 7 == 2:
            return True
    return False


def describe_callers(h, stack):
    modules = module_list(h)
    lines = []
    for value in stack:
        for name, base, size in modules:
            if base <= value < base + size and follows_call(h, value):
                lines.append(f"{name}+0x{value - base:X}")
                break
    return lines


def game_code(h):
    """Address and current bytes of the game's main code section."""
    mods = (C.c_void_p * 1)()
    need = W.DWORD()
    if not Modules(h, mods, C.sizeof(mods), C.byref(need), 3):
        fail("finding the game module")
    base = mods[0]
    header = read(h, base, 0x1000)
    pe = struct.unpack_from("<I", header, 0x3C)[0]
    first = pe + 24 + struct.unpack_from("<H", header, pe + 20)[0]
    size, va = struct.unpack_from("<II", header, first + 8)
    chunks = [read(h, base + va + o, min(0x10000, size - o)) for o in range(0, size, 0x10000)]
    if None in chunks:
        fail("reading the game code")
    return base + va, b"".join(chunks)


def changed_ranges(a, b):
    ranges = []
    for chunk in range(0, len(a), 0x1000):
        if a[chunk : chunk + 0x1000] == b[chunk : chunk + 0x1000]:
            continue
        for i in range(chunk, min(chunk + 0x1000, len(a))):
            if a[i] != b[i]:
                if ranges and i - ranges[-1][1] <= 8:
                    ranges[-1][1] = i + 1
                else:
                    ranges.append([i, i + 1])
    return ranges


def undo_hooks(h, start, original):
    ranges = changed_ranges(original, game_code(h)[1])
    print(f"UE4SS changed {len(ranges)} places in the game code", flush=True)
    ntdll.NtSuspendProcess(h)
    try:
        for a, b in ranges:
            if b - a > 64:
                print(f"  left alone (large change) at +0x{a:X}, {b - a} bytes")
                continue
            old = W.DWORD()
            done = Protect(h, start + a, b - a, 0x40, C.byref(old)) and Write(h, start + a, original[a:b], b - a, None)
            if done:
                Protect(h, start + a, b - a, old.value, C.byref(old))
                Flush(h, start + a, b - a)
            print(f"  {'restored' if done else 'COULD NOT restore'} +0x{a:X}, {b - a} bytes")
    finally:
        ntdll.NtResumeProcess(h)
    print("game code put back - safe to load a map now", flush=True)


class Region(C.Structure):
    _fields_ = [("base", C.c_void_p), ("allocation", C.c_void_p), ("allocation_protect", W.DWORD),
                ("partition", W.WORD), ("size", C.c_size_t), ("state", W.DWORD), ("protect", W.DWORD),
                ("type", W.DWORD)]


def memory(h, start, end, kind, protects):
    """(address, bytes) of the game's committed memory of one kind, a piece at a time."""
    Query = proto("VirtualQueryEx", C.c_size_t, W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t)
    address, region = start, Region()
    while address < end and Query(h, address, C.byref(region), C.sizeof(region)):
        base, size = region.base or 0, region.size
        if region.state == 0x1000 and region.type == kind and region.protect in protects:
            for offset in range(0, size, 0x1000000):
                block = read(h, base + offset, min(0x1000000 + 32, size - offset))
                if block:
                    yield base + offset, block
        address = base + size


def pointer_like(value):
    return value % 8 == 0 and 0x10000 < value < 0x7FFFFFFF0000


def number_at(h, address, kind="<Q"):
    raw = read(h, address, struct.calcsize(kind))
    return struct.unpack(kind, raw)[0] if raw else 0


def game_pointers(h):
    """(where, value) for every pointer to ordinary memory kept in the game's own data. It is small: a fraction of
    a second to read, against half a minute for all of the game's memory."""
    out = []
    for name, base, size in module_list(h):
        if name.lower() != EXE.lower():
            continue
        for address, block in memory(h, base, base + size, 0x1000000, (0x04, 0x08, 0x40, 0x80)):
            view = memoryview(block)[: min(len(block), 0x1000000) & ~7].cast("Q")
            out += [(address + i * 8, v) for i, v in enumerate(view) if 0x10000 < v < 0x7FF000000000 and not v & 7]
    return out


def entry_text(h, entry):
    """The text of a name entry: a pointer, number * 2, then the text."""
    return (read(h, entry + 12, 64) or b"").split(b"\0")[0]


def find_names(h, pointers):
    """The engine's list of names: a table of pieces, each holding 16384 entries. It starts None, ByteProperty."""
    for _, table in pointers:
        piece = number_at(h, table)
        if pointer_like(piece):
            first = number_at(h, piece)
            if pointer_like(first) and entry_text(h, first) == b"None" \
                    and entry_text(h, number_at(h, piece + 8)) == b"ByteProperty":
                return table


def name_of(h, names, number):
    if not 0 <= number < 4_000_000:
        return b""
    piece = number_at(h, names + number // 16384 * 8)
    entry = number_at(h, piece + number % 16384 * 8) if pointer_like(piece) else 0
    return entry_text(h, entry) if pointer_like(entry) else b""


def level_name(h, names, world):
    """The name of the level at this address, or None if it is not a level. An object holds its class at 10h and
    its name at 18h."""
    if not pointer_like(world):
        return None
    kind = number_at(h, world + 0x10)
    if not pointer_like(kind) or name_of(h, names, number_at(h, kind + 0x18, "<I")) != b"World":
        return None
    return name_of(h, names, number_at(h, world + 0x18, "<I")).decode("ascii", "replace")


def find_levels(h, names, pointers):
    """Places in the game's data that point to a level. The engine's "current level" is one of them."""
    seen, spots = {}, []
    for spot, value in pointers:
        kind = number_at(h, value + 0x10)
        if not pointer_like(kind):
            continue
        if kind not in seen:
            seen[kind] = name_of(h, names, number_at(h, kind + 0x18, "<I")) == b"World"
        if seen[kind]:
            spots.append(spot)
    return spots[:64]


def still_running(h):
    code = W.DWORD()
    get = proto("GetExitCodeProcess", W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
    return bool(get(h, C.byref(code))) and code.value == 259


def wait_for_lobby(h, pid, at_menu=False):
    """Wait until the lobby's level (or with at_menu, the main menu's) is up, or F8.

    Only reads: changing the game's code while it starts crashes it."""
    key_down = C.WinDLL("user32").GetAsyncKeyState
    key_down(0x77)  # forget any earlier press
    goals = {"Menu", "Lobby"} if at_menu else {"Lobby"}
    goal = "on the main menu" if at_menu else "in the camp"
    print(f"game found. UE4SS loads by itself once you are {goal} (or press F8).", flush=True)
    names, spots, next_scan, ready, shown = None, [], 0, None, None
    while True:
        if not still_running(h):
            sys.exit("game closed before UE4SS was loaded")
        if key_down(0x77) & 0x8001:  # held now, or pressed since we last asked
            print("F8 pressed - loading UE4SS", flush=True)
            return
        levels = {level_name(h, names, number_at(h, spot)) for spot in spots} - {None}
        if levels != shown and levels:
            shown = levels
            print(time.strftime("%H:%M:%S"), "level:", ", ".join(sorted(levels)), flush=True)
        if levels & goals:
            # a level is named before it has finished loading: wait for the game to be running it
            window = game_window(pid)
            if window and responds(window):
                ready = ready or time.time()
                if time.time() - ready >= SETTLE:
                    print(time.strftime("%H:%M:%S"), "level loaded - loading UE4SS", flush=True)
                    return
            else:
                ready = None
        else:
            ready = None
            if time.time() >= next_scan:
                pointers = game_pointers(h)
                names = names or find_names(h, pointers)
                if names:
                    spots = find_levels(h, names, pointers)
                next_scan = time.time() + (5 if spots else 1)
        time.sleep(0.25)


def wait_for_state(h, kind, extra, limit=None):
    """UE4SS goes in `extra` seconds after a stage of the game's start. kind "names": the engine's name table exists.
    kind "level": the first level has been named. Only reads, and says when each stage arrives, counted from when the
    game's process was found. True once it is time; False if `limit` seconds pass without the stage."""
    began = time.time()
    names, ready, seen, next_scan = None, None, set(), 0.0

    def stamp(text):
        print(time.strftime("%H:%M:%S"), f"+{time.time() - began:.1f}s", text, flush=True)

    while True:
        if not still_running(h):
            sys.exit("game closed before UE4SS could be loaded")
        if ready is None and time.time() >= next_scan:
            next_scan = time.time() + 0.5
            try:
                pointers = game_pointers(h)
                if pointers and "data" not in seen:
                    seen.add("data")
                    stamp("the game's data can be read")
                names = names or (find_names(h, pointers) if pointers else None)
                if names and "names" not in seen:
                    seen.add("names")
                    stamp("the engine's name table exists")
                    if kind == "names":
                        ready = time.time()
                if names and kind == "level" and ready is None:
                    spots = find_levels(h, names, pointers)
                    levels = {level_name(h, names, number_at(h, spot)) for spot in spots} - {None}
                    if levels:
                        stamp("a level is named: " + ", ".join(sorted(levels)))
                        ready = time.time()
            except Exception as problem:  # the game is still starting up: look again
                if "problem" not in seen:
                    seen.add("problem")
                    stamp(f"could not read yet ({type(problem).__name__}); trying again")
        if ready is not None and time.time() - ready >= extra:
            return True
        if ready is None and limit and time.time() - began > limit:
            return False
        time.sleep(0.1)


EARLY_LIMIT = 60    # seconds to wait for the stage that early loading waits for, before using the main menu instead


def open_game(pid):
    h = OpenProcess(0x0C3A, False, pid)  # thread create, VM operation/read/write, query, suspend
    if not h:
        fail("OpenProcess")
    return h


# Where the game looks up whether an enchantment is Powerful: mov rax,[table] / movzx ecx,cl / mov rcx,[rax+rcx*8] /
# movzx eax,byte [rcx+2] / ret. The table has one entry per enchantment; in it, byte 2 is 1 for Powerful and byte 3
# is the enchantment's own number.
RARITY_AT = 0xA62A60
RARITY_CODE = (bytes.fromhex("488B05"), bytes.fromhex("0FB6C9488B0CC80FB64102C3"))
RARITIES = {"common": 0, "powerful": 1}


# Where the price of an enchantment's level is worked out: the level, and one point more if it is Powerful. The ten
# bytes that decide the "one more" (xor ecx,ecx / cmp byte [rsp+22h],1 / sete cl) become a jump to our own version,
# which adds a number for each enchantment on top. [rsp+22h] is its rarity there and [rsp+23h] its number.
PRICE_AT = 0xA6356D
PRICE_ORIGINAL = bytes.fromhex("33C9807C2422010F94C1")
PRICE_BEFORE = bytes.fromhex("488B14C2")                # nine bytes before, ahead of a call
PRICE_AFTER = bytes.fromhex("03CF03D9488D4C2420")
PRICE_TABLE = 0x40                                      # the extra points, one byte each, this far into our code


def price_stub(cave, site):
    code = bytes.fromhex("0FB64C2423")                                          # movzx ecx,byte [rsp+23h]
    code += bytes.fromhex("488D05") + struct.pack("<i", PRICE_TABLE - 12)       # lea rax,[table]
    code += bytes.fromhex("0FB60C08" "807C242201" "7502" "FFC1")                # ecx=table[ecx]; +1 if Powerful
    return code + jump(cave + len(code), site + len(PRICE_ORIGINAL))


def apply_prices(h, base, extra):
    """Charge more for each level of some enchantments. extra is {enchantment number: points}."""
    site = base + PRICE_AT
    found = read(h, site, len(PRICE_ORIGINAL))
    if read(h, site - 9, 4) != PRICE_BEFORE or read(h, site + 10, 9) != PRICE_AFTER or not found:
        return "prices skipped: the game code there is not what was expected"
    table = bytes(extra.get(number, 0) for number in range(256))
    if found[:1] == b"\xE9" and found[5:] == b"\x90" * 5:      # changed earlier in this run of the game
        cave = site + 5 + struct.unpack("<i", found[1:5])[0]
        if read(h, cave, 5) != price_stub(cave, site)[:5] or not Write(h, cave + PRICE_TABLE, table, len(table), None):
            return "prices skipped: the game code there is not what was expected"
        return "prices updated"
    if found != PRICE_ORIGINAL:
        return "prices skipped: the game code there is not what was expected"
    if not any(table):
        return "prices as the game has them"
    cave = alloc_near(h, site, 0x1000)
    if not cave:
        return "prices skipped: no free memory near the game code"
    code = price_stub(cave, site).ljust(PRICE_TABLE, b"\xCC") + table
    patch = jump(site, cave) + b"\x90" * 5
    if not Write(h, cave, code, len(code), None):
        return "prices skipped: could not write the new code"
    old = W.DWORD()
    ntdll.NtSuspendProcess(h)  # nothing may run these bytes while they change
    try:
        if not Protect(h, site, len(patch), 0x40, C.byref(old)):
            return "prices skipped: the game code is protected"
        Write(h, site, patch, len(patch), None)
        Protect(h, site, len(patch), old.value, C.byref(old))
        Flush(h, site, len(patch))
    finally:
        ntdll.NtResumeProcess(h)
    return "prices changed" if read(h, site, len(patch)) == patch else "prices skipped: write failed"


# The three places that call a level III enchantment finished ("is it maxed", "can it be upgraded" and the upgrade
# itself). Each is cmp dword [enchantments + slot*8 + 4], 3: the slot's level. Only that last byte is changed.
LEVEL_CHECKS = ((0xAF8CAF, "837CD004"), (0xAEB965, "837CE804"), (0xAEF3EE, "837CF004"))
MOST_LEVELS = 10


def apply_max_level(h, base, level):
    """Let enchantments be upgraded as far as this level."""
    spots = []
    for at, start in LEVEL_CHECKS:
        code = read(h, base + at, 5)
        if not code or code[:4] != bytes.fromhex(start) or not 3 <= code[4] <= MOST_LEVELS:
            return "top level skipped: the game code there is not what was expected"
        spots.append((base + at + 4, code[4]))
    for spot, now in spots:
        if now != level:
            old = W.DWORD()
            if not Protect(h, spot, 1, 0x40, C.byref(old)) or not Write(h, spot, bytes([level]), 1, None):
                return "top level skipped: the game code could not be written"
            Protect(h, spot, 1, old.value, C.byref(old))
            Flush(h, spot, 1)
    return f"enchantments go up to level {level}"


def mod_files(mods, name):
    """The file of this name in every Lua mod that is switched on."""
    listed = {}
    try:
        for line in open(os.path.join(mods, "mods.txt"), encoding="utf-8-sig", errors="replace"):
            mod, colon, on = line.split(";")[0].partition(":")
            if colon:
                listed[mod.strip().lower()] = on.strip() == "1"
    except OSError:
        pass
    for mod in sorted(os.listdir(mods)) if os.path.isdir(mods) else []:
        folder = os.path.join(mods, mod)
        file = os.path.join(folder, name)
        if os.path.isfile(file) and (os.path.exists(os.path.join(folder, "enabled.txt")) or listed.get(mod.lower())):
            yield file


def read_max_level(mods):
    """The highest level asked for by a maxlevel.txt (a line with just the number), or None."""
    asked = []
    for file in mod_files(mods, "maxlevel.txt"):
        for line in open(file, encoding="utf-8-sig", errors="replace"):
            word = line.split("#")[0].strip()
            if word.isdigit() and 3 <= int(word) <= MOST_LEVELS:
                asked.append(int(word))
    return max(asked, default=None)


def read_rarities(mods):
    """{enchantment number: (0 or 1 for Powerful, extra points a level)} from the rarity.txt of every Lua mod that
    is switched on."""
    wanted = {}
    for file in mod_files(mods, "rarity.txt"):
        for line in open(file, encoding="utf-8-sig", errors="replace"):
            words = line.split("#")[0].lower().split()
            if len(words) in (2, 3) and words[0].isdigit() and words[1] in RARITIES and int(words[0]) < 256:
                extra = words[2].lstrip("+") if len(words) == 3 else "0"
                if extra.isdigit() and int(extra) <= 20:
                    wanted[int(words[0])] = (RARITIES[words[1]], int(extra))
    return wanted


def apply_rarities(h, wanted):
    """Change the game's list of enchantments as asked. Nothing is written unless it looks exactly as expected."""
    base = next((b for name, b, size in module_list(h) if name.lower() == EXE.lower()), None)
    code = base and read(h, base + RARITY_AT, 19)
    if not code or code[:3] != RARITY_CODE[0] or code[7:] != RARITY_CODE[1]:
        return "skipped: this is not the game version it was made for"
    table = number_at(h, base + RARITY_AT + 7 + struct.unpack("<i", code[3:7])[0])
    changed = 0
    for number, (rarity, _) in wanted.items():
        entry = number_at(h, table + number * 8) if pointer_like(table) else 0
        now = read(h, entry + 2, 2) if pointer_like(entry) else None
        if not now or now[0] > 1 or now[1] != number:
            return f"skipped: enchantment {number} was not where expected"
        if now[0] != rarity:
            if not Write(h, entry + 2, bytes([rarity]), 1, None):
                return f"failed for enchantment {number}"
            changed += 1
    prices = apply_prices(h, base, {number: extra for number, (_, extra) in wanted.items()})
    return f"{changed} changed, {len(wanted) - changed} already as asked; {prices}"


def announce(notice, log, started, loaded):
    """Tell the player when the mods are running. UE4SS starts every Lua mod, then writes "Event loop start"."""
    while loaded and time.time() - started < 90:
        if os.path.exists(log) and os.path.getmtime(log) >= started - 2:
            if "Event loop start" in open(log, encoding="utf-8", errors="replace").read():
                time.sleep(2)  # the mods hook into the game in their first moments
                print(time.strftime("%H:%M:%S"), "mods loaded", flush=True)
                notice.say("Mods loaded", 4)
                break
        time.sleep(0.5)
    else:
        notice.say("Mods did not load. See loader.log", 8)
    notice.finish()


def main():
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    args = [a for a in sys.argv[1:] if a not in flags]
    dll = os.path.abspath(args[0])
    wait = float(args[1]) if len(args) > 1 else 60.0
    log = os.path.join(os.path.dirname(dll), "UE4SS.log")

    deadline = time.time() + 1700
    while not (pid := find_pid()):
        if time.time() > deadline:
            sys.exit("gave up: game never started")
        time.sleep(1)
    h = notice = None
    if flags & {"--at-lobby", "--at-menu"}:
        watcher = OpenProcess(0x0410, False, pid)  # query and read only
        if not watcher:
            fail("OpenProcess")
        C.WinDLL("user32").SetProcessDPIAware()  # so the banner lands where the game's window really is
        notice = Notice(pid)
        notice.say("Loading mods - don't press Play yet")
        wait_for_lobby(watcher, pid, "--at-menu" in flags)
    elif flags & {"--when-names", "--when-level"}:
        watcher = OpenProcess(0x0410, False, pid)  # query and read only
        if not watcher:
            fail("OpenProcess")
        C.WinDLL("user32").SetProcessDPIAware()
        notice = Notice(pid)
        notice.say("Loading mods - don't press Play yet")
        kind = "names" if "--when-names" in flags else "level"
        print(time.strftime("%H:%M:%S"), f"game pid {pid} found; loading UE4SS {wait:g} s after the {kind} stage", flush=True)
        if wait_for_state(watcher, kind, wait, EARLY_LIMIT):
            print(time.strftime("%H:%M:%S"), "loading UE4SS now", flush=True)
        else:  # the stage never showed: do what is done without early loading
            print(time.strftime("%H:%M:%S"), f"the {kind} stage was not seen in {EARLY_LIMIT} s: loading on the main menu instead", flush=True)
            wait_for_lobby(watcher, pid, True)
    elif "--early" in flags:
        # an experiment: load UE4SS a set time after the game's process appears, not when the main menu is up
        watcher = OpenProcess(0x0410, False, pid)
        if not watcher:
            fail("OpenProcess")
        C.WinDLL("user32").SetProcessDPIAware()
        notice = Notice(pid)
        notice.say("Loading mods - don't press Play yet")
        print(time.strftime("%H:%M:%S"), f"game pid {pid} found; loading UE4SS in {wait:g} seconds", flush=True)
        time.sleep(wait)
        print(time.strftime("%H:%M:%S"), "loading UE4SS now", flush=True)
    elif "--on-key" in flags:
        print("game found. Press F8 once you are inside the map you want to mod.", flush=True)
        key_down = C.WinDLL("user32").GetAsyncKeyState
        key_down(0x77)  # forget any earlier press
        while not key_down(0x77) & 0x8000:
            if find_pid() != pid:
                sys.exit("game closed before F8 was pressed")
            time.sleep(0.05)
        print("F8 pressed - loading UE4SS", flush=True)
    else:
        print("game pid", pid, "- waiting", wait, "seconds", flush=True)
        time.sleep(wait)
    if find_pid() != pid:
        sys.exit("game closed before UE4SS could be loaded")

    h = h or open_game(pid)
    try:
        wanted = read_rarities(os.path.join(os.path.dirname(dll), "Mods"))
        if wanted:
            print("enchantment rarity:", apply_rarities(h, wanted), flush=True)
        top = read_max_level(os.path.join(os.path.dirname(dll), "Mods"))
        if top:
            base = next((b for name, b, size in module_list(h) if name.lower() == EXE.lower()), None)
            print("enchantment levels:", apply_max_level(h, base, top) if base else "skipped", flush=True)
    except OSError as problem:
        print("enchantment rarity: could not read the mods:", problem, flush=True)
    if "--map-fix" in flags:
        print("map load fix:", apply_fix(h), flush=True)
    counters = None
    if "--world-fix" in flags:
        message, counters = apply_world_fix(h)
        print("missing world fix:", message, flush=True)
    shutdown = None
    if "--keep-alive" in flags:
        message, shutdown = apply_keep_alive(h)
        print("shutdown block:", message, flush=True)
    before = game_code(h) if "--undo-hooks" in flags else None

    data = (dll + "\0").encode("utf-16le")
    mem = Alloc(h, None, len(data), 0x3000, 0x04)
    if not mem:
        fail("VirtualAllocEx")
    if not Write(h, mem, data, len(data), None):
        fail("WriteProcessMemory")
    loader = Proc(Module("kernel32.dll"), b"LoadLibraryW")
    started = time.time()
    t = Thread(h, None, 0, loader, mem, 0, None)
    if not t:
        fail("CreateRemoteThread")
    Wait(t, 30000)
    code = W.DWORD()
    ExitThread(t, C.byref(code))
    print("load thread result 0x%X (0 means the DLL did not load)" % code.value, flush=True)

    if notice:
        announce(notice, log, started, code.value)

    reporter = None
    if counters:  # report from the start, so a quick crash loses nothing
        reporter = threading.Thread(target=report_world_fix, args=(h, counters, shutdown))
        reporter.start()

    if before:
        while time.time() - started < 90:
            if os.path.exists(log) and os.path.getmtime(log) >= started - 2:
                if "Event loop start" in open(log, encoding="utf-8", errors="replace").read():
                    break
            time.sleep(1)
        time.sleep(10)
        undo_hooks(h, *before)

    for after in (15, 30, 60):
        time.sleep(max(0, started + after - time.time()))
        alive = find_pid() == pid
        print(f"+{after}s game {'still running' if alive else 'CLOSED'}", flush=True)
        if not alive:
            break
    if os.path.exists(log) and os.path.getmtime(log) >= started - 2:
        lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
        print("log lines:", len(lines))
        for line in lines:
            if "PS scan successful" in line or "Event loop start" in line or "[Error" in line or "Fatal" in line:
                print(line)
        print("last:", lines[-1] if lines else "")
    else:
        print("UE4SS wrote no new log")
    if reporter:
        reporter.join()  # until the game closes


class Tee:
    """Show output in the window and keep a copy in loader.log."""

    def __init__(self, *streams):
        self.streams = [s for s in streams if s]     # the windowed .exe has no console to write to

    def write(self, text):
        for s in self.streams:
            s.write(text)
            s.flush()

    def flush(self):
        for s in self.streams:
            s.flush()


KEPT_LOGS = 30


def keep_old_logs(folder, ue4ss_log):
    """Copy the last launch's logs into folder\\logs before this launch writes over them. The newest few of each
    stay, named by when they were last written."""
    try:
        logs = os.path.join(folder, "logs")
        os.makedirs(logs, exist_ok=True)
        for file in (os.path.join(folder, "loader.log"), ue4ss_log):
            if os.path.isfile(file):
                when = time.strftime("%Y-%m-%d %H%M%S", time.localtime(os.path.getmtime(file)))
                shutil.copy2(file, os.path.join(logs, f"{when} {os.path.basename(file)}"))
        for name in ("loader.log", "UE4SS.log"):
            for old in sorted(n for n in os.listdir(logs) if n.endswith(name))[:-KEPT_LOGS]:
                os.remove(os.path.join(logs, old))
    except OSError:
        pass  # never stop a launch over a log


def take_out_loading_clip(folder):
    """After the game has closed: put back the splash movie and Game.ini that the loading clip replaced."""
    try:
        if find_pid():
            print("loading clip: the game is still running, so it stays in until the manager next starts", flush=True)
            return
        if not getattr(sys, "frozen", False):
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # python -I does not
        import intro
        time.sleep(1)                                  # the game's last writes to Game.ini
        print("loading clip:", intro.restore(folder) or "nothing to take out", flush=True)
    except Exception as problem:
        print("loading clip: could not be taken out:", problem, flush=True)


def run():
    """main(), with a copy of what it prints kept in loader.log beside the program."""
    program = sys.executable if getattr(sys, "frozen", False) else __file__
    folder = os.path.dirname(os.path.abspath(program))
    dll = next((a for a in sys.argv[1:] if not a.startswith("--")), "")
    keep_old_logs(folder, os.path.join(os.path.dirname(os.path.abspath(dll)), "UE4SS.log"))
    record = open(os.path.join(folder, "loader.log"), "w", encoding="utf-8")
    sys.stdout = sys.stderr = Tee(sys.stdout, record)
    print("started", time.strftime("%H:%M:%S"), " ".join(sys.argv[1:]))
    try:
        main()
    finally:
        if "--restore-intro" in sys.argv:
            take_out_loading_clip(folder)


if __name__ == "__main__":
    run()
