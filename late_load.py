"""Load UE4SS.dll into Minecraft Dungeons after it has had time to reach the menu.

usage: late_load.py <path to UE4SS.dll> [seconds to wait] [--on-key] [--map-fix] [--world-fix] [--keep-alive] [--undo-hooks] [--at-lobby] [--at-menu]
  --at-lobby    load when the lobby (camp) has loaded, instead of after a time; F8 still loads it by hand
  --at-menu     the same, but load as soon as the main menu is there
  --undo-hooks  test mode: after UE4SS starts, put the game code back as it was

With --map-fix it first adds one missing check to the running game (the files on disk
are not touched): during a map load the game reads LocalPlayerController->CameraManager
even when there is no player controller yet, and crashes (exe+0xB9CFFB).
"""
import ctypes as C, ctypes.wintypes as W, os, struct, subprocess, sys, threading, time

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
                       capture_output=True, text=True)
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


def private_memory(h):
    """Ordinary readable and writable memory: where the name table and the game's objects live."""
    return memory(h, 0x10000, 0x7FFFFFFF0000, 0x20000, (0x04,))


def pointer_like(value):
    return value % 8 == 0 and 0x10000 < value < 0x7FFFFFFF0000


def name_indices(h, texts):
    """{word: the numbers the game's name table gives it (either case of its first letter)}.

    A name entry in this game (seen in its memory) is 8-byte aligned: a pointer, number * 2, then the text."""
    words = {(w + "\0").encode(): text for text in texts for w in (text, text.lower())}
    found = {text: set() for text in texts}
    for _, block in private_memory(h):
        for word, text in words.items():
            at = block.find(word, 12)
            while at >= 0:
                if at % 8 == 4:
                    after, number = struct.unpack_from("<QI", block, at - 12)
                    if number and not number & 1 and (after == 0 or pointer_like(after)):
                        found[text].add(number >> 1)
                at = block.find(word, at + 1)
    return found


def find_object(h, names, classes):
    """Address of an object called one of `names` whose class is called one of `classes`, or None.

    A game object holds its class at 10h and its name at 18h."""
    patterns = [struct.pack("<II", n, 0) for n in names]
    for address, block in private_memory(h):
        for pattern in patterns:
            at = block.find(pattern, 0x18)
            while at >= 0:
                if at % 8 == 0:
                    kind = struct.unpack_from("<Q", block, at - 8)[0]
                    name = read(h, kind + 0x18, 4) if pointer_like(kind) else None
                    if name and struct.unpack("<I", name)[0] in classes:
                        return address + at - 0x18
                at = block.find(pattern, at + 1)


def module_pointers(h, value, module=EXE):
    """Places in the game's own data that hold this address. The engine's "current world" is one of them."""
    spots, wanted = [], struct.pack("<Q", value)
    for name, base, size in module_list(h):
        if name.lower() != module.lower():
            continue
        for address, block in memory(h, base, base + size, 0x1000000, (0x04, 0x08, 0x40, 0x80)):
            at = block.find(wanted)
            while at >= 0:
                if at % 8 == 0 and address + at not in spots:
                    spots.append(address + at)
                at = block.find(wanted, at + 1)
    return spots[:64]


def number_at(h, address):
    raw = read(h, address, 4)
    return struct.unpack("<I", raw)[0] if raw else None


def is_level(h, world, names, classes):
    """Is this address a level (a "World") with one of these names?"""
    if not world or not pointer_like(world) or number_at(h, world + 0x18) not in names:
        return False
    kind = read(h, world + 0x10, 8)
    return bool(kind) and number_at(h, struct.unpack("<Q", kind)[0] + 0x18) in classes


def still_running(h):
    code = W.DWORD()
    get = proto("GetExitCodeProcess", W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
    return bool(get(h, C.byref(code))) and code.value == 259


def wait_for_lobby(h, at_menu=False):
    """Wait until the lobby's level has loaded, or F8. Only reads: changing the game's code this early crashes it.

    Searching all of memory is slow, so it is done until the main menu's level turns up. After that only the places
    in the game that point to it are watched, and a full search is just a safety net."""
    key_down = C.WinDLL("user32").GetAsyncKeyState
    key_down(0x77)  # forget any earlier press
    priority = proto("SetPriorityClass", W.BOOL, W.HANDLE, W.DWORD)
    me = proto("GetCurrentProcess", W.HANDLE)()
    priority(me, 0x4000)  # below normal: the game comes first
    goal = "on the main menu" if at_menu else "in the camp"
    print(f"game found. UE4SS loads by itself once you are {goal} (or press F8).", flush=True)
    names, spots, next_search = {}, [], time.time() + 20
    try:
        while True:
            if not still_running(h):
                sys.exit("game closed before UE4SS was loaded")
            if key_down(0x77) & 0x8001:  # held now, or pressed since we last asked
                print("F8 pressed - loading UE4SS", flush=True)
                return
            found = None
            for spot in spots:
                pointer = read(h, spot, 8)
                if pointer and is_level(h, struct.unpack("<Q", pointer)[0], names["Lobby"], names["World"]):
                    found = spot
                    break
            if not found and time.time() >= next_search:
                began = time.time()
                if not all(names.get(k) for k in ("Lobby", "Menu", "World")):
                    names = name_indices(h, ("Lobby", "Menu", "World"))
                    for word in ("Lobby", "Menu"):  # the low numbers are the engine's own: a match there is chance
                        names[word] = {n for n in names[word] if n > 1000}
                levels = names["Lobby"] | names["Menu"]
                where = find_object(h, levels, names["World"]) if levels and names["World"] else None
                if where and (at_menu or number_at(h, where + 0x18) in names["Lobby"]):
                    found = where
                else:
                    if where and not spots and names["Lobby"]:
                        spots = module_pointers(h, where)
                    print(time.strftime("%H:%M:%S"), f"not {goal} yet (looked for {time.time() - began:.1f}s)"
                          + (f", now watching {len(spots)} places" if spots else ""), flush=True)
                    next_search = time.time() + (90 if spots else 10)
            if found:
                print(time.strftime("%H:%M:%S"), "level loaded - loading UE4SS", flush=True)
                return
            time.sleep(0.5)
    finally:
        priority(me, 0x20)  # normal again


def open_game(pid):
    h = OpenProcess(0x0C3A, False, pid)  # thread create, VM operation/read/write, query, suspend
    if not h:
        fail("OpenProcess")
    return h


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
    h = None
    if flags & {"--at-lobby", "--at-menu"}:
        watcher = OpenProcess(0x0410, False, pid)  # query and read only
        if not watcher:
            fail("OpenProcess")
        wait_for_lobby(watcher, "--at-menu" in flags)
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
        self.streams = streams

    def write(self, text):
        for s in self.streams:
            s.write(text)
            s.flush()

    def flush(self):
        for s in self.streams:
            s.flush()


if __name__ == "__main__":
    record = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader.log"), "w", encoding="utf-8")
    sys.stdout = sys.stderr = Tee(sys.stdout, record)
    print("started", time.strftime("%H:%M:%S"), " ".join(sys.argv[1:]))
    main()
