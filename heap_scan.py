import csv
import ctypes
import re
import time
from ctypes import wintypes

import numpy as np

PROCESS = "tastyplanet.exe"
ENTITYDEFS = r"entitydefs.xml"   # путь к entitydefs.xml из папки игры (нужен только для ручного сканирования памяти, не для работы оверлея)
OUT_FILE = "heap_scan.csv"
TOL = 0.006            # допуск при сравнении цвета
CHUNK = 8 * 1024 * 1024
OVERLAP = 512          # перекрытие кусков (кратно 8)
MAX_ROWS_PER_TYPE = 300


# ---------- цвета существ из entitydefs.xml ----------
def load_colors(path):
    text = open(path, encoding="utf-8", errors="ignore").read()
    by_color = {}
    for m in re.finditer(r"<entitydef\s+([^>]*)>", text):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        if "name" not in attrs or "effectr" not in attrs:
            continue
        col = (float(attrs["effectr"]), float(attrs["effectg"]),
               float(attrs["effectb"]), float(attrs.get("effecta", "1.0")))
        by_color.setdefault(col, []).append(attrs["name"])
    colors = np.array(list(by_color.keys()), dtype=np.float64)
    names = ["|".join(v) for v in by_color.values()]
    return colors, names


# ---------- поиск в массиве чисел ----------
def scan_array(a, base, D, names, tol=TOL):
    """a: float64-массив, base: адрес его первого элемента, D: цвета Kx4.
    Ищет четвёрки (r, g, b, 1.0) рядом с правдоподобной площадью (два числа до цвета)."""
    lo = 12
    hi = len(a) - 13
    count = hi - lo + 1
    if count <= 0:
        return []
    r = a[lo:lo + count]
    g = a[lo + 1:lo + 1 + count]
    b = a[lo + 2:lo + 2 + count]
    al = a[lo + 3:lo + 3 + count]
    area = a[lo - 2:lo - 2 + count]
    with np.errstate(invalid="ignore"):
        mask = (np.abs(al - 1.0) < tol)
        mask &= (r >= 0) & (r <= 1) & (g >= 0) & (g <= 1) & (b >= 0) & (b <= 1)
        mask &= ~((r == 0) & (g == 0) & (b == 0))
        mask &= (area >= 20) & (area <= 5e7)
    idx = np.nonzero(mask)[0] + lo
    out = []
    for s in range(0, len(idx), 20000):
        block = idx[s:s + 20000]
        C = np.stack([a[block], a[block + 1], a[block + 2], a[block + 3]], axis=1)
        d = np.abs(C[:, None, :] - D[None, :, :]).max(axis=2)
        best = d.argmin(axis=1)
        ok = d[np.arange(len(block)), best] < tol
        for j in np.nonzero(ok)[0]:
            i = int(block[j])
            out.append((base + i * 8, names[best[j]], a[i - 12:i + 13].copy()))
    return out


# ---------- чтение памяти процесса ----------
class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", ctypes.c_ulong), ("PartitionId", ctypes.c_ushort),
                ("RegionSize", ctypes.c_size_t), ("State", ctypes.c_ulong),
                ("Protect", ctypes.c_ulong), ("Type", ctypes.c_ulong)]


def main():
    import pymem
    pm = pymem.Pymem(PROCESS)
    handle = pm.process_handle
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                   ctypes.POINTER(MBI), ctypes.c_size_t]
    k32.VirtualQueryEx.restype = ctypes.c_size_t
    k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k32.ReadProcessMemory.restype = wintypes.BOOL

    D, names = load_colors(ENTITYDEFS)
    print("Цветов существ из XML:", len(names))
    print("Сканирую память игры (это займёт несколько секунд)...")

    t0 = time.time()
    found = {}
    scanned = 0
    addr = 0
    limit = 0xFFFFFFFF
    mbi = MBI()
    while addr < limit:
        got = k32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not got:
            break
        base = mbi.BaseAddress or 0
        size = mbi.RegionSize
        if mbi.State == 0x1000 and mbi.Protect in (0x04, 0x40) and size <= 1 << 30:
            pos = 0
            while pos < size:
                n = min(CHUNK, size - pos)
                buf = (ctypes.c_char * n)()
                nread = ctypes.c_size_t(0)
                ok = k32.ReadProcessMemory(handle, ctypes.c_void_p(base + pos), buf, n, ctypes.byref(nread))
                if ok and nread.value >= 64:
                    a = np.frombuffer(buf, dtype="<f8", count=nread.value // 8)
                    for adr, name, ctx in scan_array(a, base + pos, D, names):
                        found[adr] = (name, ctx)
                    scanned += nread.value
                if pos + n >= size:
                    break
                pos += n - OVERLAP
        nxt = base + size
        if nxt <= addr:
            break
        addr = nxt

    print("Просмотрено МБ:", round(scanned / 1048576), "за", round(time.time() - t0, 1), "с")
    print("Найдено совпадений:", len(found))

    per_type = {}
    with open(OUT_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["addr", "names"] + ["d%+d" % (k - 12) for k in range(25)])
        for adr in sorted(found):
            name, ctx = found[adr]
            if per_type.get(name, 0) >= MAX_ROWS_PER_TYPE:
                continue
            per_type[name] = per_type.get(name, 0) + 1
            w.writerow(["0x%08X" % adr, name] + ["%.6g" % v for v in ctx])

    print()
    print("По типам (по цвету):")
    for name, cnt in sorted(per_type.items(), key=lambda t: -t[1]):
        print("  ", name, ":", cnt)
    print()
    print("Примеры (x, y, площадь по предположению о раскладке):")
    shown = {}
    for adr in sorted(found):
        name, ctx = found[adr]
        if shown.get(name, 0) >= 3:
            continue
        shown[name] = shown.get(name, 0) + 1
        print("  %-28s 0x%08X  x=%.1f y=%.1f площадь=%.1f" % (name, adr, ctx[8], ctx[9], ctx[10]))
    print()
    print("Готово. Файл:", OUT_FILE)


if __name__ == "__main__":
    main()
