"""Чтение списка существ Tasty Planet из памяти (общий модуль)."""
import ctypes
import struct
from ctypes import wintypes

import numpy as np
import pymem

import heap_scan as hs

LEVEL_VTABLE = 0x00599F9C
PLAYER_VTABLE = 0x005990D8
EXE_PREFERRED_BASE = 0x400000


def set_delta(delta):
    """Windows может загрузить exe не по 0x400000 (ASLR): сдвигаем адреса vtable на эту разницу."""
    global LEVEL_VTABLE, PLAYER_VTABLE
    LEVEL_VTABLE = 0x00599F9C + delta
    PLAYER_VTABLE = 0x005990D8 + delta
    global CUR_DELTA
    CUR_DELTA = delta

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                               ctypes.POINTER(hs.MBI), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.ReadProcessMemory.restype = wintypes.BOOL


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def client_area(hwnd):
    r = RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    o = POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(o))
    return o.x, o.y, r.right - r.left, r.bottom - r.top


def ok(p):
    return 0x10000 < p < 0x7FFF0000


def rd(pm, a, n):
    try:
        return pm.read_bytes(a, n)
    except Exception:
        return None


def walk_list(pm, manager, limit=2000):
    """Возвращает список адресов объектов из списка менеджера или None."""
    b = rd(pm, manager + 4, 4)
    if not b:
        return None
    sent = struct.unpack("<I", b)[0]
    b = rd(pm, sent, 4) if ok(sent) else None
    if not b:
        return None
    node = struct.unpack("<I", b)[0]
    out, seen = [], set()
    while ok(node) and node != sent and node not in seen and len(out) < limit:
        seen.add(node)
        nb = rd(pm, node, 12)
        if not nb:
            return None
        nxt, _prv, val = struct.unpack("<3I", nb)
        out.append(val)
        node = nxt
    return out if node == sent else None


def valid_manager(pm, manager):
    items = walk_list(pm, manager)
    if not items:
        return False
    b = rd(pm, items[0], 4)
    return bool(b) and struct.unpack("<I", b)[0] == PLAYER_VTABLE


def find_manager(pm):
    """Ищет объект уровня по его vtable, берёт Level+0x1A4 (менеджер существ)."""
    handle = pm.process_handle
    addr = 0
    mbi = hs.MBI()
    while addr < 0xFFFFFFFF:
        got = k32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not got:
            break
        base = mbi.BaseAddress or 0
        size = mbi.RegionSize
        if mbi.State == 0x1000 and mbi.Protect in (0x04, 0x40) and size <= 1 << 30:
            buf = (ctypes.c_char * size)()
            nr = ctypes.c_size_t(0)
            if k32.ReadProcessMemory(handle, ctypes.c_void_p(base), buf, size, ctypes.byref(nr)) \
                    and nr.value == size:
                u = np.frombuffer(buf, dtype="<u4", count=size // 4)
                for i in np.nonzero(u == LEVEL_VTABLE)[0]:
                    level = base + int(i) * 4
                    b = rd(pm, level + 0x1A4, 4)
                    if not b:
                        continue
                    m = struct.unpack("<I", b)[0]
                    if ok(m) and valid_manager(pm, m):
                        return m
        nxt = base + size
        if nxt <= addr:
            break
        addr = nxt
    return None


def read_entities(pm, manager):
    """Список словарей: addr, vtable, x, y, area, r, g, b."""
    items = walk_list(pm, manager)
    if items is None:
        return None
    res = []
    for val in items:
        b = rd(pm, val, 0x120)
        if not b:
            continue
        vt = struct.unpack_from("<I", b, 0)[0]
        d = struct.unpack("<%dd" % (len(b) // 8), b)
        res.append({"addr": val, "vt": vt, "x": d[0x28 // 8], "y": d[0x30 // 8],
                    "area": d[0xF8 // 8], "r": d[0xC0 // 8], "g": d[0xC8 // 8],
                    "b": d[0xD0 // 8], "player": vt == PLAYER_VTABLE})
    return res


def diagnose(pm):
    """Для отладки на чужом компьютере: сколько раз в памяти встречаются vtable уровня и игрока и почему менеджер не принят."""
    handle = pm.process_handle
    addr = 0
    mbi = hs.MBI()
    regions = 0
    mb = 0.0
    lvl_hits = 0
    ply_hits = 0
    reasons = []
    vt_hi = {}
    while addr < 0xFFFFFFFF:
        got = k32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not got:
            break
        base = mbi.BaseAddress or 0
        size = mbi.RegionSize
        if mbi.State == 0x1000 and mbi.Protect in (0x04, 0x40) and size <= 1 << 30:
            regions += 1
            buf = (ctypes.c_char * size)()
            nr = ctypes.c_size_t(0)
            good = k32.ReadProcessMemory(handle, ctypes.c_void_p(base), buf, size, ctypes.byref(nr))
            if good and nr.value == size:
                mb += size / 1048576.0
                u = np.frombuffer(buf, dtype="<u4", count=size // 4)
                idx = np.nonzero(u == LEVEL_VTABLE)[0]
                lvl_hits += len(idx)
                ply_hits += int((u == PLAYER_VTABLE).sum())
                for i in idx[:3]:
                    level = base + int(i) * 4
                    b = rd(pm, level + 0x1A4, 4)
                    if not b:
                        reasons.append("level@%x: нет чтения +0x1A4" % level)
                        continue
                    m = struct.unpack("<I", b)[0]
                    reasons.append("level@%x mgr=%x ok=%s valid=%s" % (level, m, ok(m), ok(m) and valid_manager(pm, m)))
            else:
                reasons.append("регион %x размер %d: чтение не удалось" % (base, size))
        nxt = base + size
        if nxt <= addr:
            break
        addr = nxt
    return "регионов=%d, МБ=%.0f, vtable уровня: %d, vtable игрока: %d | %s" % (regions, mb, lvl_hits, ply_hits, "; ".join(reasons[:4]))


CUR_DELTA = 0


def auto_delta(pm):
    """Ищет сдвиг адресов exe по самой памяти: vtable уровня и игрока должны встречаться парой (одинаковый сдвиг, кратный 0x10000)."""
    handle = pm.process_handle
    addr = 0
    mbi = hs.MBI()
    lvl, ply = {}, {}
    while addr < 0xFFFFFFFF:
        got = k32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not got:
            break
        base = mbi.BaseAddress or 0
        size = mbi.RegionSize
        if mbi.State == 0x1000 and mbi.Protect in (0x04, 0x40) and size <= 1 << 30:
            buf = (ctypes.c_char * size)()
            nr = ctypes.c_size_t(0)
            if k32.ReadProcessMemory(handle, ctypes.c_void_p(base), buf, size, ctypes.byref(nr)) and nr.value == size:
                u = np.frombuffer(buf, dtype="<u4", count=size // 4)
                for low, store, ref in ((0x9F9C, lvl, 0x00599F9C), (0x90D8, ply, 0x005990D8)):
                    vs = u[(u & 0xFFFF) == low]
                    if len(vs):
                        for v, c in zip(*np.unique(vs, return_counts=True)):
                            d = int(v) - ref
                            if d % 0x10000 == 0 and -0x300000 <= d <= 0x7F000000:
                                store[d] = store.get(d, 0) + int(c)
        nxt = base + size
        if nxt <= addr:
            break
        addr = nxt
    best = None
    for d, c in lvl.items():
        if d in ply:
            sc = min(c, ply[d])
            if best is None or sc > best[0]:
                best = (sc, d)
    return best[1] if best else None, lvl, ply
