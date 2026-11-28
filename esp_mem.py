"""ESP для Tasty Planet по данным из памяти. Выход: клавиша F8.
Масштаб камеры подбирается автоматически по картинке; F5/F6 - ручная поправка."""
import ctypes
import os
import math
import struct
import sys
import time
import tkinter as tk

import mss
import numpy as np
import pymem

import heap_scan as hs
import tpmem as tm

TITLE = "Tasty Planet"
EDIBLE_MARGIN = 1.0           # съедобно, если площадь строго меньше площади слизи
CALIB_PERIOD = 0.5            # как часто подбирать масштаб, с

sys.setswitchinterval(0.0005)     # потоки быстрее передают друг другу GIL: чтение памяти не голодает
user32 = tm.user32
if getattr(sys, "frozen", False):                  # собранный .exe: рабочая папка - рядом с exe, вывод - в esp_log.txt
    os.chdir(os.path.dirname(sys.executable))
    sys.stdout = sys.stderr = open("esp_log.txt", "w", encoding="utf-8", buffering=1)
while True:                                        # ждём запуск игры, потом подключаемся сами
    try:
        pm = pymem.Pymem("tastyplanet.exe")
        break
    except Exception:
        time.sleep(2.0)
sct = mss.MSS()
EXPECTED_EXE_SIZE = 2032128                          # tastyplanet.exe из Steam, на которой настроен чит
try:
    import pymem.process as _pp
    _mod = _pp.module_from_name(pm.process_handle, "tastyplanet.exe")
    EXE_SIZE = os.path.getsize(_mod.filename)
    EXE_BASE = hex(_mod.lpBaseOfDll)
    tm.set_delta(int(_mod.lpBaseOfDll) - 0x400000)
except Exception:
    EXE_SIZE, EXE_BASE = 0, "?"
print("tastyplanet.exe: размер %d (ожидается %d), база %s (ожидается 0x400000)" % (EXE_SIZE, EXPECTED_EXE_SIZE, EXE_BASE))

root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.attributes("-transparentcolor", "black")
root.configure(bg="black")
canvas = tk.Canvas(root, bg="black", highlightthickness=0)
canvas.pack(fill="both", expand=True)
root.geometry("200x100+0+0")
root.update()

GWL_EXSTYLE = -20
hwnd_ov = root.winfo_id()
parent = user32.GetParent(hwnd_ov)
if parent:
    hwnd_ov = parent
style = user32.GetWindowLongW(hwnd_ov, GWL_EXSTYLE)
user32.SetWindowLongW(hwnd_ov, GWL_EXSTYLE, style | 0x80000 | 0x20 | 0x80 | 0x08000000)
VISIBLE = "--hidden" not in sys.argv       # по умолчанию оверлей виден на скриншотах; --hidden прячет его от снимков (на части систем из-за этого кружки отстают)
EXCLUDED = False if VISIBLE else bool(user32.SetWindowDisplayAffinity(hwnd_ov, 0x11))

state = {"manager": None, "size": (1400.0, 1200.0), "geom": None, "last_find": 0.0,
         "frames": 0, "t0": time.time(), "info": "", "zoom": 1.5, "mission": None, "mode": "auto", "hud_counter": False, "f9": False, "camc": None, "camupd": 0.0, "camfirst": 0.0, "camaddr": None, "camtry": 0.0, "camban": set(), "camchk": None, "zstill": False, "zsince": 0.0, "off": (0.0, 0.0), "adj": 1.0, "lat": 0.03, "dead": set(), "G": 0.1, "gsum": 0.0, "esum": 0.0, "raw": None, "last_change": 0.0,
         "last_cal": 0.0, "conf": 0.0}


def clamp(v, lim):
    return max(-lim, min(lim, v))


def camera(player, s, cw, ch):
    L, H = state["size"]
    limx = max(0.0, L / 2 - (cw / 2) / s)
    limy = 243.0 * (H / 1200.0)              # измерено по кадрам: не зависит от масштаба
    return clamp(player["x"], limx), clamp(player["y"], limy)


def reattach():
    """Игру перезапустили: подключаемся к новому процессу."""
    global pm
    try:
        npm = pymem.Pymem("tastyplanet.exe")
        if npm.process_id != pm.process_id:
            pm = npm
            state["camaddr"] = None
            state["camlock"] = None
            state["camc"] = None
            state["dead"].clear()
            state["G"], state["gsum"], state["esum"] = 0.1, 0.0, 0.0
            print("Игра перезапущена: подключился к новому процессу.")
    except Exception:
        pass


# цвета существ, которые съедают слизь (из entitydefs.xml, reaction greygoo effect=eat); белый не берём: у облаков/звёзд такой же
EATER_COLORS = [(1.0, 1.0, 1.0), (0.35, 0.45, 0.21), (0.73, 0.74, 0.29), (0.7, 0.46, 0.64), (0.16, 0.53, 0.07), (0.09, 0.32, 0.73), (0.54, 0.54, 0.54), (0.8, 0.97, 1.0), (0.97, 0.44, 0.18), (0.87, 1.0, 0.18), (0.47, 0.49, 0.72), (0.35, 0.15, 0.09), (0.79, 0.75, 0.63), (0.45, 0.55, 0.66), (0.25, 0.48, 0.73), (1.0, 1.0, 0.0), (0.67, 0.88, 0.6), (0.9, 0.69, 0.9), (0.85, 0.82, 0.65), (0.74, 0.87, 0.9), (1.0, 0.3, 0.3), (0.94, 0.0, 0.0), (0.9, 0.9, 0.9), (0.3, 0.3, 0.3), (0.27, 0.44, 0.54), (0.37, 0.5, 0.31), (0.82, 0.9, 0.85), (0.47, 0.56, 0.29), (0.67, 0.0, 0.42), (0.31, 0.38, 0.49), (0.87, 0.87, 0.96), (0.18, 0.18, 0.85), (0.41, 0.47, 0.25)]
# (все существа с reaction eat на слизь/default из entitydefs.xml: рыбы, акулы, дельфины, танк, амёбы, бактерии, звёзды,
#  планеты-гиганты, солнце, энергия, туманности, галактики, скопления, чёрная дыра)
TABLE_VICS = {17300, 56100, 29000, 46000, 54500}


# сквозные для слизи (в entitydefs.xml у greygoo reaction effect="none" при размере >= слизи): листья, воздушный змей, ткань,
# "time", пыль галактик. Деревья, дома, здания, планеты, астероиды - НЕ сквозные (slide: упираешься).
# Облака (белые) и спутник/станция совпадают по цвету с другими существами, поэтому не включены.
PASSIVE_COLORS = [(0.39, 0.53, 0.31), (0.42, 0.51, 0.28), (0.88, 0.56, 0.08), (0.1, 0.1, 0.1), (0.0, 0.0, 0.0), (0.18, 0.21, 0.5)]


SKY_VICS = {22501, 40001, 62501, 80278, 79102, 122501}     # облака есть только на уровнях Sky


def is_passive(e):
    try:
        c = (e["r"], e["g"], e["b"])
        if c[0] > 0.98 and c[1] > 0.98 and c[2] > 0.98:     # белое: облако (сквозное) на Sky, звезда (нет) в космосе
            return state.get("vic") in SKY_VICS
        return any(abs(c[0] - q[0]) < 0.012 and abs(c[1] - q[1]) < 0.012 and abs(c[2] - q[2]) < 0.012 for q in PASSIVE_COLORS)
    except Exception:
        return False


def is_eater(e):
    try:
        c = (e["r"], e["g"], e["b"])
        if not any(abs(c[0] - q[0]) < 0.03 and abs(c[1] - q[1]) < 0.03 and abs(c[2] - q[2]) < 0.03 for q in EATER_COLORS):
            return False
        v = state.get("vic")
        if c[0] > 0.98 and c[1] > 0.98 and c[2] > 0.98:           # белое: звезда/лейкоцит, но не облако Sky
            return v is not None and v not in SKY_VICS
        if abs(c[0] - 0.9) < 0.03 and abs(c[1] - 0.9) < 0.03 and abs(c[2] - 0.9) < 0.03:   # 0.9 серое: шаровое скопление, но не кубик/мяч
            return v in (34300, 35000)
        return True
    except Exception:
        return True


def is_projectile(e):
    """Цвета снарядов с уроном (bullet/tankbullet серые 0.5, laser красный) из entitydefs.xml."""
    try:
        r, g, b = e["r"], e["g"], e["b"]
        return (abs(r - 0.5) < 0.012 and abs(g - 0.5) < 0.012 and abs(b - 0.5) < 0.012) or \
               (abs(r - 0.94) < 0.015 and abs(g - 0.22) < 0.015 and abs(b - 0.22) < 0.015)
    except Exception:
        return False


def glabel(gain):
    if not O("gain"):
        return ""
    v = state.get("vic")
    return ("+%.1f%%" % (100.0 * gain / v)) if v else ("+%.0f" % gain)


VICS = {3500, 9950, 10000, 11100, 11500, 12100, 12450, 12600, 13000, 17300, 17900, 19600, 20000, 20400, 20600, 22100, 22500, 22501, 24000, 24800, 25600, 29000, 29400, 32400, 33100, 34300, 34500, 35000, 37001, 40001, 44300, 45500, 45501, 46000, 47601, 54500, 56100, 61001, 62500, 62501, 64801, 74701, 79102, 80278, 90001, 100000, 122501, 312490}


def read_victory(m):
    """Размер для победы: лежит в объектах, на которые ссылается Level (нашли зондом)."""
    try:
        level = struct.unpack("<I", pm.read_bytes(m, 4))[0]
        for po, o in ((0x190, 0x1C0), (0x21C, 0x138)):
            p = struct.unpack("<I", pm.read_bytes(level + po, 4))[0]
            if 0x10000 < p < 0x7FFF0000:
                v = struct.unpack("<d", pm.read_bytes(p + o, 8))[0]
                if v == v and round(v) in VICS and abs(v - round(v)) < 1e-6:
                    return float(v)
    except Exception:
        pass
    return None


def setup_manager():
    m = tm.find_manager(pm)
    state["manager"] = m
    state["last_find"] = time.time()
    if not m:
        return
    level = struct.unpack("<I", pm.read_bytes(m, 4))[0]
    b = tm.rd(pm, level + 0x1D8, 16)
    if b:
        w, h = struct.unpack("<2d", b)
        if 100 < w < 20000 and 100 < h < 20000:
            state["size"] = (w, h)


def sprite_mask(cx, cy, cw, ch):
    """Маска «не вода»: спрайты существ светлее и менее насыщены, чем фон. Половинное разрешение."""
    shot = sct.grab({"left": cx, "top": cy, "width": cw, "height": ch})
    a = np.asarray(shot)[::2, ::2, :3].astype(np.int16)       # BGR
    bch, gch, rch = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1)
    m = ((sat < 0.5) & (mx > 70)) | ((rch > bch * 0.9) & (mx > 60))
    m[:40, :] = False                                           # HUD сверху
    return m.astype(np.float32)


def fit_zoom(mask, ents, player, cw, ch):
    """Ищет масштаб, при котором центры существ чаще попадают на спрайты."""
    hh, ww = mask.shape
    ii = np.pad(mask, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    r = 3
    pts = np.array([[e["x"], e["y"]] for e in ents[1:] if e["area"] > 1])
    if len(pts) < 3:
        return None

    def score(s):
        camx, camy = camera(player, s, cw, ch)
        sx = ((pts[:, 0] - camx) * s + cw / 2) / 2
        sy = ((pts[:, 1] - camy) * s + ch / 2) / 2
        ok = (sx > r + 1) & (sx < ww - r - 2) & (sy > 25) & (sy < hh - r - 2)
        if ok.sum() < 3:
            return 0.0
        x = sx[ok].astype(int)
        y = sy[ok].astype(int)
        tot = (ii[y + r + 1, x + r + 1] - ii[y - r, x + r + 1]
               - ii[y + r + 1, x - r] + ii[y - r, x - r])
        return float(tot.mean() / ((2 * r + 1) ** 2))

    grid = np.arange(1.1, 2.8, 0.01)
    sc = np.array([score(s) for s in grid])
    i = int(sc.argmax())
    fine = np.arange(grid[i] - 0.012, grid[i] + 0.0121, 0.002)
    fs = np.array([score(s) for s in fine])
    j = int(fs.argmax())
    base = float(np.median(sc))
    conf = fs[j] / (base + 1e-3)
    return float(fine[j]), conf


def fit_free(mask, ents, player, cw, ch):
    """Подбирает масштаб И смещение камеры (относительно расчётной) по картинке."""
    hh, ww = mask.shape
    ii = np.pad(mask, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    r = 3
    pts = np.array([[e["x"], e["y"]] for e in ents[1:] if e["area"] > 1])
    if len(pts) < 4:
        return None

    def score(s, ox, oy):
        px, py = camera(player, s, cw, ch)
        sx = ((pts[:, 0] - px - ox) * s + cw / 2) / 2
        sy = ((pts[:, 1] - py - oy) * s + ch / 2) / 2
        ok = (sx > r + 1) & (sx < ww - r - 2) & (sy > 25) & (sy < hh - r - 2)
        if ok.sum() < 4:
            return 0.0
        x = sx[ok].astype(int)
        y = sy[ok].astype(int)
        tot = (ii[y + r + 1, x + r + 1] - ii[y - r, x + r + 1]
               - ii[y + r + 1, x - r] + ii[y - r, x - r])
        return float(tot.mean() / ((2 * r + 1) ** 2)) * min(ok.sum(), 8)

    s0 = state["zoom"]
    ox0, oy0 = state["off"]
    best = (score(s0, ox0, oy0), s0, ox0, oy0)
    for rng_s, rng_o, st_s, st_o in ((0.12, 40, 0.02, 8), (0.02, 8, 0.004, 2)):
        c = best
        for s in np.arange(c[1] - rng_s, c[1] + rng_s + 1e-9, st_s):
            for ox in np.arange(c[2] - rng_o, c[2] + rng_o + 1e-9, st_o):
                for oy in np.arange(c[3] - rng_o, c[3] + rng_o + 1e-9, st_o):
                    v = score(s, ox, oy)
                    if v > best[0]:
                        best = (v, s, ox, oy)
    base = score(s0 + 0.3, 0, 0) + 0.3
    return best[1], best[2], best[3], best[0] / base


import heapq
import threading

CELL = 25.0
MAXC = 40        # сколько существ рассматриваем как цели
C0 = 120.0       # постоянные затраты времени: делает длинные цепочки выгоднее одиночной цели
DEPTH = 7        # сколько целей подряд планируем
BEAM = 40        # ширина лучевого поиска
SWITCH = 1.6     # во сколько раз новая цепочка должна быть выгоднее текущей, чтобы сменить цель
PSPEED = 550.0   # примерная скорость слизи (ед/с): по ней считаем упреждение для летящих целей

# настройки, которые пользователь меняет в меню мышкой: (ключ, подпись, мин, макс, шаг, по умолчанию)
SETTINGS = [
    ("reach_near", "Хищник: дальность предупреждения при сближении", 80, 500, 10, 230),
    ("reach_away", "Хищник: дальность, когда ты отплываешь", 30, 300, 10, 90),
    ("reach_static", "Неподвижные убийцы: дальность предупреждения", 60, 400, 10, 150),
    ("early_t", "Предупреждать о хищнике заранее, секунд", 1.0, 6.0, 0.5, 3.0),
    ("edge_dist", "Хищник из-за края: слизь не дальше от края", 100, 900, 25, 400),
    ("avoid_pred", "Маршрут: запас от хищников", 0, 200, 10, 70),
    ("avoid_static", "Маршрут: запас от неподвижных убийц", 0, 120, 5, 30),
    ("switch", "Стабильность маршрута (выше - реже меняет цель)", 1.0, 3.0, 0.1, 1.6),
    ("chain_n", "Сколько следующих целей показывать", 0, 3, 1, 2),
    ("line_w", "Толщина линии маршрута", 1, 8, 1, 3),
    ("lat", "Задержка, мс (если кружки отстают от моделей)", 0, 100, 1, 30),
]
state.setdefault("val", {})


def V(k):
    d = state["val"].get(k)
    if d is not None:
        return d
    for kk, _l, _a, _b, _c, dflt in SETTINGS:
        if kk == k:
            return dflt
    return 0


# настройки из файла esp_config.json (создаётся при первом запуске): правь числа без изменения кода
try:
    import json as _json
    import os as _os
    _defaults = {"MAXC": MAXC, "C0": C0, "DEPTH": DEPTH, "BEAM": BEAM, "SWITCH": SWITCH, "PSPEED": PSPEED, "LAT": 0.03, "CAMLAT": 0.0}
    if _os.path.exists("esp_config.json"):
        _cfg = _json.load(open("esp_config.json", encoding="utf-8"))
    else:
        _cfg = dict(_defaults)
        _json.dump(_cfg, open("esp_config.json", "w", encoding="utf-8"), indent=2)
    MAXC = int(_cfg.get("MAXC", MAXC))
    C0 = float(_cfg.get("C0", C0))
    DEPTH = int(_cfg.get("DEPTH", DEPTH))
    BEAM = int(_cfg.get("BEAM", BEAM))
    SWITCH = float(_cfg.get("SWITCH", SWITCH))
    PSPEED = float(_cfg.get("PSPEED", PSPEED))
    state["lat"] = float(_cfg.get("LAT", state["lat"]))
    state["camlat"] = float(_cfg.get("CAMLAT", 0.0))
    state["opt"] = dict(_cfg.get("OPT", {}))
    state["val"] = dict(_cfg.get("VAL", {}))
    if "switch" in state["val"]:
        SWITCH = float(state["val"]["switch"])
    if "lat" in state["val"]:
        state["lat"] = float(state["val"]["lat"]) / 1000.0
except Exception as _ex:
    print("esp_config.json не прочитан:", _ex)


def plan(ents, player, area_p, size):
    """Дейкстра по сетке (обход несъедобных) + лучевой поиск цепочки целей с учётом роста слизи."""
    L, H = size
    gx, gy = int(L / CELL) + 1, int(H / CELL) + 1
    ox, oy = -L / 2, -H / 2
    pr = math.sqrt(area_p / math.pi)
    xs = (np.arange(gx) * CELL + ox + CELL / 2)[:, None]
    ys = (np.arange(gy) * CELL + oy + CELL / 2)[None, :]
    block = np.zeros((gx, gy), dtype=np.float32)
    for e in ents[1:]:
        a = e["area"]
        dang = e.get("danger", False)
        if a <= 1 or abs(e["x"]) > L or abs(e["y"]) > H or (a < area_p and not dang) or is_passive(e):
            continue
        r = math.sqrt(a / math.pi) + pr + (25.0 if dang else 0.0)
        pts_ = [(e["x"], e["y"])]
        vx_, vy_ = e.get("vx", 0.0), e.get("vy", 0.0)
        if a >= area_p and math.hypot(vx_, vy_) > 20.0 and is_eater(e):
            r += V("avoid_pred")                          # хищник (больше нас и плывёт): держим большую дистанцию
        elif a >= area_p and is_eater(e):
            r += V("avoid_static")                        # неподвижный убийца (звезда, скопление...): запас от касания
        if math.hypot(vx_, vy_) > 20.0:                 # движущееся препятствие: блокируем и где будет в ближайшие 1.5 с
            pts_ += [(e["x"] + vx_ * tt, e["y"] + vy_ * tt) for tt in (0.3, 0.6, 0.9, 1.2, 1.5)]
        for qx, qy in pts_:
            d = np.hypot(xs - qx, ys - qy)
            block = np.maximum(block, np.where(d < r, 1e6, np.where(d < r + 60, (r + 60 - d) * 2.0, 0.0)))

    def cell(x, y):
        return (min(gx - 1, max(0, int((x - ox) / CELL))), min(gy - 1, max(0, int((y - oy) / CELL))))

    sx, sy = cell(player["x"], player["y"])
    block[sx, sy] = 0.0
    dist = np.full((gx, gy), np.inf)
    prev = {}
    dist[sx, sy] = 0.0
    pq = [(0.0, sx, sy)]
    nb = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
          (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]
    while pq:
        d, x, y = heapq.heappop(pq)
        if d > dist[x, y]:
            continue
        for dx, dy, w in nb:
            nx, ny = x + dx, y + dy
            if 0 <= nx < gx and 0 <= ny < gy and block[nx, ny] < 1e5:
                nd = d + w * CELL + block[nx, ny]
                if nd < dist[nx, ny]:
                    dist[nx, ny] = nd
                    prev[(nx, ny)] = (x, y)
                    heapq.heappush(pq, (nd, nx, ny))

    # кандидаты: всё, что можно съесть сейчас или после роста (до x25 площади), по ценности на расстояние
    pool = [e for e in ents[1:] if not e.get("danger") and 1 < e["area"] < area_p * 25 and abs(e["x"]) <= L and abs(e["y"]) <= H]
    pool.sort(key=lambda e: -(state["G"] * e["area"]) / (math.hypot(e["x"] - player["x"], e["y"] - player["y"]) + 100.0))
    # крупные (пока не съедобные) цели не должны вытеснять съедобные сейчас: иначе на уровнях с пылью/кучей больших объектов нет маршрута
    _now = [e for e in pool if e["area"] < area_p]
    _later = [e for e in pool if e["area"] >= area_p]
    _k = max(4, MAXC // 5)
    pool = _now[:MAXC - _k] + _later[:_k] + _now[MAXC - _k:] + _later[_k:]
    obst = [(o["x"], o["y"], math.sqrt(o["area"] / math.pi) + ((pr + 110.0) if math.hypot(o.get("vx", 0.0), o.get("vy", 0.0)) > 20.0 else 0.0), o["addr"])
            for o in ents[1:] if o["area"] >= area_p and not is_passive(o)]
    spd = max(PSPEED, state.get("pspeed", 0.0) * 0.9)
    cand = []
    for e in pool[:MAXC * 2]:
        e = dict(e)
        vx, vy = e.get("vx", 0.0), e.get("vy", 0.0)
        if math.hypot(vx, vy) > 20.0:               # летящая цель: точное упреждение (точка встречи)
            dx, dy = e["x"] - player["x"], e["y"] - player["y"]
            qa = vx * vx + vy * vy - spd * spd
            qb = 2.0 * (dx * vx + dy * vy)
            qc = dx * dx + dy * dy
            t = None
            if abs(qa) < 1e-6:
                if abs(qb) > 1e-9 and -qc / qb > 0:
                    t = -qc / qb
            else:
                disc = qb * qb - 4.0 * qa * qc
                if disc >= 0:
                    r1 = (-qb - math.sqrt(disc)) / (2.0 * qa)
                    r2 = (-qb + math.sqrt(disc)) / (2.0 * qa)
                    ts = [r for r in (r1, r2) if r > 0]
                    if ts:
                        t = min(ts)
            if t is None or t > 8.0:
                continue                            # не догнать (уходит быстрее нас / слишком далеко)
            e["x"], e["y"] = e["x"] + vx * t, e["y"] + vy * t
        if abs(e["x"]) > L / 2 or abs(e["y"]) > H / 2:
            continue                                # к моменту встречи уже за границей карты
        if any(math.hypot(e["x"] - ox_, e["y"] - oy_) < orr and oa_ != e["addr"] for ox_, oy_, orr, oa_ in obst):
            continue                                # внутри несъедобного: физически недоступна
        cand.append(e)
        if len(cand) >= MAXC:
            break
    n = len(cand)
    if n == 0:
        return None
    ex = np.array([e["x"] for e in cand])
    ey = np.array([e["y"] for e in cand])
    ea = np.array([e["area"] for e in cand])

    first = np.full(n, np.inf)
    first_cell = [None] * n
    for j in range(n):
        rr = math.sqrt(ea[j] / math.pi) + (pr if ea[j] >= area_p else 0.0) + 2 * CELL
        d = np.hypot(xs - ex[j], ys - ey[j])
        dd = np.where(d < rr, dist, np.inf)
        k = int(np.argmin(dd))
        ci, cj = divmod(k, gy)
        if np.isfinite(dd[ci, cj]):
            first[j] = dd[ci, cj] + max(0.0, math.hypot(ex[j] - (ci * CELL + ox), ey[j] - (cj * CELL + oy)) - rr)
            first_cell[j] = (ci, cj)

    dxm = ex[None, :] - ex[:, None]
    dym = ey[None, :] - ey[:, None]
    legs = np.hypot(dxm, dym)
    pen = np.zeros_like(legs)
    for t in (0.2, 0.4, 0.6, 0.8):
        ci = np.clip(((ex[:, None] + dxm * t - ox) / CELL).astype(int), 0, gx - 1)
        cj = np.clip(((ey[:, None] + dym * t - oy) / CELL).astype(int), 0, gy - 1)
        pen += block[ci, cj]
    legs = np.where(pen >= 1e5, np.inf, legs + pen / 4 * 0.5)
    np.fill_diagonal(legs, np.inf)

    # лучевой поиск: состояние = (цепочка, затраты, выгода, площадь после поедания)
    beam = [((), 0.0, 0.0, area_p)]
    best, brate = None, 0.0
    pl_prev = state.get("plan")
    pref = pl_prev[0].get("addr") if pl_prev else None
    pidx = next((j for j in range(n) if cand[j].get("addr") == pref), None) if pref is not None else None
    pbest, prate = None, 0.0
    for depth in range(DEPTH):
        nxt = []
        for seq, cost, gain, cur in beam:
            for j in range(n):
                if j in seq or ea[j] >= cur:
                    continue
                c = first[j] if not seq else legs[seq[-1], j]
                if not np.isfinite(c):
                    continue
                g = gain + state["G"] * ea[j]
                co = cost + c
                rate = g / (co + C0)
                st = (seq + (j,), co, g, cur + state["G"] * ea[j])
                nxt.append((rate, st))
                if rate > brate:
                    brate, best = rate, st
                if pidx is not None and st[0][0] == pidx and rate > prate:
                    prate, pbest = rate, st
        if not nxt:
            break
        nxt.sort(key=lambda t: -t[0])
        beam = [t[1] for t in nxt[:BEAM]]
        if pidx is not None:                          # цепочки с текущей целью не выбрасываем из луча
            keep = [t[1] for t in nxt if t[1][0][0] == pidx][:6]
            beam += [k for k in keep if k not in beam]
    if not best:
        return None
    # гистерезис по всей цепочке: прошлая цепочка (текущая цель + хвост), если ещё осуществима
    if pl_prev:
        ids = [pl_prev[0].get("addr")] + [e_.get("addr") for e_ in pl_prev[2]]
        pseq = []
        cost_, gain_, cur_ = 0.0, 0.0, area_p
        for ad in ids:
            j = next((jj for jj in range(n) if cand[jj].get("addr") == ad), None)
            if j is None or j in pseq or ea[j] >= cur_:
                continue
            c = first[j] if not pseq else legs[pseq[-1], j]
            if not np.isfinite(c):
                continue
            pseq.append(j)
            cost_ += c
            gain_ += state["G"] * ea[j]
            cur_ += state["G"] * ea[j]
        if pseq:
            rate_c = gain_ / (cost_ + C0)
            if best is not None and tuple(pseq) != best[0] and brate < rate_c * SWITCH:
                best, brate = (tuple(pseq), cost_, gain_, cur_), rate_c
    elif pbest is not None and best is not pbest and brate < prate * SWITCH:
        best, brate = pbest, prate
    seq, _, total, _ = best
    e = cand[seq[0]]
    # путь по сетке до первой цели
    path = [(e["x"], e["y"])]
    node = first_cell[seq[0]]
    while node in prev:
        path.append((node[0] * CELL + ox + CELL / 2, node[1] * CELL + oy + CELL / 2))
        node = prev[node]
    path.append((player["x"], player["y"]))
    path.reverse()
    # спрямление: убираем промежуточные точки, если прямая между соседями свободна
    def free(p, q):
        for t in np.linspace(0, 1, 12):
            ci, cj = cell(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
            if block[ci, cj] >= 1e5:
                return False
        return True
    out = [path[0]]
    i = 0
    while i < len(path) - 1:
        j = len(path) - 1
        while j > i + 1 and not free(path[i], path[j]):
            j -= 1
        out.append(path[j])
        i = j
    # попутные мелкие цели: съедобное рядом с линией пути берём почти бесплатно
    chain_ids = {cand[k]["addr"] for k in seq}
    extras = []
    for o in ents[1:]:
        a = o["area"]
        if o["addr"] in chain_ids or o.get("danger") or not (1 < a < area_p) or abs(o["x"]) > L or abs(o["y"]) > H:
            continue
        if math.hypot(o.get("vx", 0.0), o.get("vy", 0.0)) > 20.0:
            continue
        ci, cj = cell(o["x"], o["y"])
        if block[ci, cj] > 0.0:
            continue
        reach = (pr + math.sqrt(a / math.pi)) * 0.8
        bd, bi, bt = 1e9, 0, 0.0
        for i in range(len(out) - 1):
            ax, ay = out[i]
            bx, by = out[i + 1]
            vx_, vy_ = bx - ax, by - ay
            ll = vx_ * vx_ + vy_ * vy_
            t = 0.0 if ll < 1e-9 else max(0.0, min(1.0, ((o["x"] - ax) * vx_ + (o["y"] - ay) * vy_) / ll))
            d = math.hypot(o["x"] - (ax + vx_ * t), o["y"] - (ay + vy_ * t))
            if d < bd:
                bd, bi, bt = d, i, t
        extra = 2.0 * max(0.0, bd - reach)
        if extra <= min(150.0, 25.0 + 1.2 * state["G"] * a):
            extras.append((bi, bt, o, bd > reach))
    extras.sort(key=lambda z: (z[0], z[1]))
    wp = [out[0]]
    for i in range(len(out) - 1):
        for bi, bt, o, need in extras[:8]:
            if bi == i and need:
                q = (o["x"], o["y"])
                if free(wp[-1], q) and free(q, out[i + 1]):
                    wp.append(q)
        wp.append(out[i + 1])
    out = wp
    e["extras"] = [z[2]["addr"] for z in extras[:8]]
    rest = [cand[k] for k in seq[1:]]
    return e, out, rest, total


def find_cam(pm):
    """Ищет структуру камеры по сигнатуре: 0.1 0.1 0.3 0.3 | x y ? ? | 1/zoom 0 1/zoom 2.0 | 0.1 0.1.
    Возвращает адрес x камеры или None."""
    handle = pm.process_handle
    addr = 0
    mbi = hs.MBI()
    found = []
    while addr < 0xFFFFFFFF:
        got = tm.k32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not got:
            break
        base = mbi.BaseAddress or 0
        size = mbi.RegionSize
        if mbi.State == 0x1000 and mbi.Protect in (0x04, 0x40) and size <= 1 << 30:
            pos = 0
            while pos < size:
                n = min(32 << 20, size - pos)
                buf = (ctypes.c_char * n)()
                nread = ctypes.c_size_t(0)
                ok = tm.k32.ReadProcessMemory(handle, ctypes.c_void_p(base + pos), buf, n, ctypes.byref(nread))
                if ok and nread.value >= 128:
                    a = np.frombuffer(buf, dtype="<f8", count=nread.value // 8)
                    m = len(a) - 14
                    if m > 0:
                        with np.errstate(all="ignore"):
                            c = ((a[0:m] == 0.1) & (a[1:m + 1] == 0.1) & (a[2:m + 2] == 0.3) & (a[3:m + 3] == 0.3)
                                 & (a[11:m + 11] == 2.0) & (a[12:m + 12] == 0.1) & (a[13:m + 13] == 0.1)
                                 & (a[8:m + 8] > 0.2) & (a[8:m + 8] < 1.2) & (a[10:m + 10] == a[8:m + 8]))
                        for i in np.nonzero(c)[0]:
                            found.append(base + pos + (int(i) + 4) * 8)
                if pos + n >= size:
                    break
                pos += n - 128
        nxt = base + size
        if nxt <= addr:
            break
        addr = nxt
    return found


def read_cam(player):
    """(x, y, zoom_inv) живой камеры. В памяти лежат копии от прошлых уровней; живая - та,
    значения которой недавно менялись."""
    now = time.time()
    camc = state["camc"]
    if camc is None or (not camc and now - state["camtry"] > 1.0):
        cands = find_cam(pm)
        state["camtry"] = time.time()
        camc = state["camc"] = {c: [None, None, None, 0.0] for c in cands}
        state["camupd"] = 0.0
        state["camaddr"] = None
        state["camfirst"] = now
        if not camc:
            return None
    if now - state["camupd"] > 0.2:
        state["camupd"] = now
        for c in list(camc.keys()):
            try:
                d = struct.unpack("<13d", pm.read_bytes(c - 0x20, 0x68))
            except Exception:
                del camc[c]
                continue
            if not (d[0] == 0.1 and d[1] == 0.1 and d[2] == 0.3 and d[3] == 0.3 and d[11] == 2.0 and 0.2 < d[8] < 1.2):
                del camc[c]
                continue
            rec = camc[c]
            if rec[0] is not None and (abs(d[4] - rec[0]) > 1e-9 or abs(d[5] - rec[1]) > 1e-9 or abs(d[8] - rec[2]) > 1e-9):
                rec[3] = now
            rec[0], rec[1], rec[2] = d[4], d[5], d[8]
        if not camc:
            state["camaddr"] = None
            return None
        live = max(camc.items(), key=lambda kv: kv[1][3])
        if state.get("camref") is None:
            state["camref"] = (player["x"], player["y"])
        ref = state.get("camref")
        lk = state.get("camlock")
        if live[1][3] > now - 3.0:
            state["camlock"] = live[0]                     # живая камера найдена: держимся за неё весь уровень
            state["camaddr"] = live[0]
            state["camref"] = (player["x"], player["y"])
        elif lk in camc and lk is not None and not (ref and math.hypot(player["x"] - ref[0], player["y"] - ref[1]) > 250
                                                   and now - camc[lk][3] > 4.0):
            state["camaddr"] = lk                          # камера у края карты может стоять на месте - это не "мёртвая"
        elif ref and math.hypot(player["x"] - ref[0], player["y"] - ref[1]) > 50 and now - state["camtry"] > 1.5:
            # слизь движется, а ни одна известная камера не меняется: появилась новая (рестарт уровня)
            for c in find_cam(pm):
                camc.setdefault(c, [None, None, None, 0.0])
            state["camtry"] = time.time()
            state["camref"] = (player["x"], player["y"])
        else:
            state["camaddr"] = None                        # живую ещё не нашли (начало уровня): работает запасная модель
            state["camlock"] = None
    a = state["camaddr"]
    if a is None or a not in camc:
        return None
    ref2 = state.get("camref")
    if (a != state.get("camlock") and camc[a][3] < now - 1.5 and ref2
            and math.hypot(player["x"] - ref2[0], player["y"] - ref2[1]) > 50):
        return None                                   # камера "мёртвая", а слизь едет: пусть работает запасная модель
    try:
        d = struct.unpack("<3d", pm.read_bytes(a, 16) + pm.read_bytes(a + 0x20, 8))
    except Exception:
        state["camaddr"] = None
        return None
    return d[0], d[1], d[2]


def reader_loop():
    """Быстрое чтение списка существ (~500 раз/с): скорость по моментам реальных обновлений игры."""
    kin = {}
    while True:
        m = state["manager"]
        if not m:
            time.sleep(0.05)
            continue
        try:
            ents = tm.read_entities(pm, m)
        except Exception:
            ents = None
        if not ents or not ents[0]["player"]:
            state["raw"] = None
            state["manager"] = None
            state["camaddr"] = None
            state["camc"] = None
            kin = {}
            state["G"], state["gsum"], state["esum"] = 0.1, 0.0, 0.0
            continue
        if state.get("m_seen") != m:                   # новый уровень: забываем старые камеры и счётчики
            if state.get("m_seen") is not None:
                state["camc"] = None
                state["camaddr"] = None
                state["camlock"] = None
                state["camref"] = None
                state["dead"].clear()
                state["G"], state["gsum"], state["esum"] = 0.1, 0.0, 0.0
                kin = {}
            state["m_seen"] = m
            state["vic"] = None
            state["ahist"] = []
        if state.get("vic") is None and time.time() - state.get("vic_try", 0) > 1.0:
            state["vic_try"] = time.time()
            state["vic"] = read_victory(m)
        now = time.perf_counter()
        pa = ents[0]["area"]
        if kin.get("_pa") is not None and pa > kin["_pa"]:
            state["gsum"] += pa - kin["_pa"]
        newkin = {}
        dead = state["dead"]
        for e in ents:
            a = e["addr"]
            k = kin.get(a)
            if k is not None and (e["x"] != k[1] or e["y"] != k[2]):
                state["last_change"] = now
            if k is None:
                newkin[a] = [now, e["x"], e["y"], 0.0, 0.0, e["area"]]
                continue
            tc, x0, y0, vx, vy, ar = k
            if e["x"] != x0 or e["y"] != y0:
                dt = now - tc
                if 0.008 < dt < 0.1:
                    ivx, ivy = (e["x"] - x0) / dt, (e["y"] - y0) / dt
                    lim = 700.0 if e["player"] else 900.0
                    if abs(ivx) < lim and abs(ivy) < lim:
                        if (not e["player"]) and (vx or vy) and math.hypot(ivx - vx, ivy - vy) > 250.0:
                            vx = vy = 0.0                 # рывок/столкновение: скорость ненадёжна
                        elif (not e["player"]) and not (vx or vy):
                            vx, vy = ivx, ivy             # скорость ещё неизвестна: берём измеренную
                        else:
                            vx, vy = 0.7 * vx + 0.3 * ivx, 0.7 * vy + 0.3 * ivy
                    else:
                        vx = vy = 0.0
                else:
                    vx = vy = 0.0
                tc, x0, y0 = now, e["x"], e["y"]
            elif now - tc > 0.12:
                vx = vy = 0.0
            if not e["player"] and e["area"] < ar - 0.5:
                near = math.hypot(e["x"] - ents[0]["x"], e["y"] - ents[0]["y"]) < math.sqrt(ents[0]["area"] / math.pi) + math.sqrt(ar / math.pi) + 40.0
                if a not in dead and ar < ents[0]["area"] and near:     # съедено слизью: меньше неё и рядом
                    state["esum"] += ar                 # первый кадр падения ≈ полная площадь съеденного
                    if state["esum"] >= 200.0:          # учим долю роста уровня (growthrate)
                        g_ = min(1.0, max(0.08, state["gsum"] / state["esum"]))
                        if abs(g_ - 0.1) < 0.05:
                            g_ = 0.1                    # обычные уровни: 10%
                        elif abs(g_ - 0.4) < 0.12:
                            g_ = 0.4                    # Cosmos 2 и подобные: 40%
                        state["G"] = g_
                dead.add(a)                             # площадь падает: существо поедается
            if e["player"]:
                sp = math.hypot(vx, vy)
                if sp > state.get("pspeed", 0.0):
                    state["pspeed"] = min(sp, 900.0)       # макс. замеченная скорость слизи
            newkin[a] = [tc, x0, y0, vx, vy, e["area"]]
            if vx * vx + vy * vy > 25.0:
                state["t_move"] = time.time()
        cam = read_cam(ents[0])
        if cam:
            cxx, cyy, zz = cam
            k = kin.get("cam")
            if k is None:
                newkin["cam"] = [now, cxx, cyy, 0.0, 0.0, zz]
            else:
                tc, x0, y0, vx, vy, _ = k
                if cxx != x0 or cyy != y0:
                    dt = now - tc
                    if 0.008 < dt < 0.1:
                        ivx, ivy = (cxx - x0) / dt, (cyy - y0) / dt
                        if abs(ivx) < 1500 and abs(ivy) < 1500:
                            vx, vy = 0.7 * vx + 0.3 * ivx, 0.7 * vy + 0.3 * ivy
                    else:
                        vx = vy = 0.0
                    tc, x0, y0 = now, cxx, cyy
                elif now - tc > 0.12:
                    vx = vy = 0.0
                newkin["cam"] = [tc, x0, y0, vx, vy, zz]
        newkin["_pa"] = pa
        dead.intersection_update([a for a in newkin.keys() if a not in ("cam", "_pa")])
        state["raw"] = (ents, newkin, now)
        kin = newkin
        time.sleep(0.002)


def zoom_loop():
    """Масштаб игры меняется (по замерам 1.5-1.8): подбираем его по картинке в отдельном потоке."""
    sct2 = mss.MSS()
    while True:
        time.sleep(0.4)
        try:
            snap, geom, cam = state.get("snap"), state.get("geom"), state.get("cam")
            if snap is None or geom is None or cam is None:
                continue
            if time.perf_counter() - state["last_change"] > 0.15:
                continue                                  # пауза: картинка с меню, не калибруем
            ents_, player_, _, size_ = snap
            cx_, cy_, cw_, ch_ = geom
            shot = sct2.grab({"left": cx_, "top": cy_, "width": cw_, "height": ch_})
            a = np.asarray(shot)[::2, ::2, :3].astype(np.int16)       # BGR
            b_, g_, r_ = a[..., 0], a[..., 1], a[..., 2]
            mx = a.max(axis=2)
            mn = a.min(axis=2)
            sat = (mx - mn) / np.maximum(mx, 1)
            m = ((sat < 0.5) & (mx > 70)) | ((r_ > b_ * 0.9) & (mx > 60))
            # убираем цвета самого оверлея (красный/жёлтый/оранжевый, зелёный/голубой)
            m &= ~(((r_ > 215) & (b_ < 100)) | ((g_ > 215) & (r_ < 110)))
            m[:40, :] = False
            ii = np.pad(m.astype(np.float32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
            hh, ww = m.shape
            pts = np.array([[e["x"], e["y"]] for e in ents_[1:] if 1 < e["area"] < 600])
            if len(pts) < 5:
                continue
            L, H = size_
            r = 3

            def score(z):
                s_ = z * (ch_ / 1050.0)
                lx = max(0.0, L / 2 - (cw_ / 2) / s_)
                ly = max(0.0, H / 2 - (ch_ / 2) / s_)
                cxx = max(-lx, min(lx, cam[0]))
                cyy = max(-ly, min(ly, cam[1]))
                X = (((pts[:, 0] - cxx) * s_ + cw_ / 2) / 2).astype(int)
                Y = (((pts[:, 1] - cyy) * s_ + ch_ / 2) / 2).astype(int)
                ok = (X > r + 1) & (X < ww - r - 2) & (Y > 25) & (Y < hh - r - 2)
                if ok.sum() < 5:
                    return 0.0
                x, y = X[ok], Y[ok]
                t = ii[y + r + 1, x + r + 1] - ii[y - r, x + r + 1] - ii[y + r + 1, x - r] + ii[y - r, x - r]
                return float(t.mean() / (2 * r + 1) ** 2)

            grid = np.arange(1.25, 2.45, 0.01)
            sc = np.array([score(z) for z in grid])
            i = int(sc.argmax())
            fine = np.arange(grid[i] - 0.012, grid[i] + 0.0121, 0.002)
            fs = np.array([score(z) for z in fine])
            j = int(fs.argmax())
            conf = fs[j] / (float(np.median(sc)) + 1e-3)
            if conf > 3.0:
                state["zoom"] = 0.5 * state["zoom"] + 0.5 * float(fine[j])
                state["conf"] = conf
        except Exception as ex:
            state["info"] = "zoom error: %s" % ex


def _grid(ents, start, cur_area, size, skip):
    """Сетка в мире + Дейкстра от start. Препятствия: существа с площадью >= cur_area (кроме skip)."""
    L, H = size
    gx, gy = int(L / CELL) + 1, int(H / CELL) + 1
    ox, oy = -L / 2, -H / 2
    pr = math.sqrt(cur_area / math.pi)
    xs = (np.arange(gx) * CELL + ox + CELL / 2)[:, None]
    ys = (np.arange(gy) * CELL + oy + CELL / 2)[None, :]
    block = np.zeros((gx, gy), dtype=np.float32)
    for e in ents[1:]:
        a = e["area"]
        if a <= 1 or e["addr"] in skip or a < cur_area or abs(e["x"]) > L or abs(e["y"]) > H:
            continue
        r = math.sqrt(a / math.pi) + pr
        d = np.hypot(xs - e["x"], ys - e["y"])
        block = np.maximum(block, np.where(d < r, 1e6, np.where(d < r + 60, (r + 60 - d) * 2.0, 0.0)))

    def cell(x, y):
        return (min(gx - 1, max(0, int((x - ox) / CELL))), min(gy - 1, max(0, int((y - oy) / CELL))))

    sx, sy = cell(start[0], start[1])
    block[sx, sy] = 0.0
    dist = np.full((gx, gy), np.inf)
    prev = {}
    dist[sx, sy] = 0.0
    pq = [(0.0, sx, sy)]
    nb = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
          (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]
    while pq:
        d, x, y = heapq.heappop(pq)
        if d > dist[x, y]:
            continue
        for dx, dy, w in nb:
            nx, ny = x + dx, y + dy
            if 0 <= nx < gx and 0 <= ny < gy and block[nx, ny] < 1e5:
                nd = d + w * CELL + block[nx, ny]
                if nd < dist[nx, ny]:
                    dist[nx, ny] = nd
                    prev[(nx, ny)] = (x, y)
                    heapq.heappush(pq, (nd, nx, ny))
    return dist, prev, cell, block, (ox, oy)


def type_key(e):
    return (round(e["r"], 2), round(e["g"], 2), round(e["b"], 2), round(e["area"]))


def mission_plan(ents, player, area_p, size, key):
    """Режим «миссия»: цели только заданного типа; после каждого съеденного растём, и
    предметы, ставшие съедобными, перестают быть препятствиями."""
    targets = [e for e in ents[1:] if type_key(e) == key]
    if not targets:
        return None
    cur = area_p
    pos = (player["x"], player["y"])
    skip = set()
    chain = []
    nmis = 0
    first_path = None
    for step in range(16):
        dist, prev, cell, block, (ox, oy) = _grid(ents, pos, cur, size, skip)
        best, bd = None, np.inf
        for e in targets:
            if e["addr"] in skip or e["area"] >= cur:
                continue
            ci, cj = cell(e["x"], e["y"])
            d = dist[ci, cj]
            if d < bd:
                best, bd = e, d
        helper = False
        if best is None:
            # ни одна цель не достижима: добираем рост, съедая лучшую достижимую "помощь" (любое съедобное)
            hb, hs_ = None, 0.0
            for e in ents[1:]:
                if e["addr"] in skip or e["area"] >= cur or e["area"] <= 1:
                    continue
                ci, cj = cell(e["x"], e["y"])
                d = dist[ci, cj]
                if not np.isfinite(d):
                    continue
                sc = (state["G"] * e["area"]) / max(d, 40.0)
                if sc > hs_:
                    hb, hs_ = e, sc
            if hb is None:
                break
            best, helper = hb, True
        chain.append(best)
        if not helper:
            nmis += 1
        if step == 0:
            node = cell(best["x"], best["y"])
            path = [(best["x"], best["y"])]
            while node in prev:
                path.append((node[0] * CELL + ox + CELL / 2, node[1] * CELL + oy + CELL / 2))
                node = prev[node]
            path.append(pos)
            path.reverse()

            def free(p, q):
                for t in np.linspace(0, 1, 12):
                    ci, cj = cell(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
                    if block[ci, cj] >= 1e5:
                        return False
                return True
            out = [path[0]]
            i = 0
            while i < len(path) - 1:
                j = len(path) - 1
                while j > i + 1 and not free(path[i], path[j]):
                    j -= 1
                out.append(path[j])
                i = j
            first_path = out
        skip.add(best["addr"])
        cur += state["G"] * best["area"]
        pos = (best["x"], best["y"])
    if not chain:
        return None
    return chain[0], first_path, chain[1:], float(nmis)


def diag_loop():
    """Менеджер не найден: сами ищем сдвиг адресов по памяти (на случай другой загрузки exe), пишем отчёт esp_diag.txt.
    При включённой отладке (F10) раз в 10 с показываем причину."""
    last_auto = 0.0
    while True:
        time.sleep(2.0)
        try:
            if not state.get("manager") and time.time() - state["t_start"] > 3.0 and time.time() - last_auto > 30.0:
                last_auto = time.time()
                d, lv, pl = tm.auto_delta(pm)
                rep = "auto_delta=%s текущий=%s | кандидатов уровня=%d игрока=%d | exe base=%s size=%d | %s" % (
                    hex(d) if d is not None else None, hex(tm.CUR_DELTA), len(lv), len(pl), EXE_BASE, EXE_SIZE, tm.diagnose(pm))
                print("AUTO:", rep)
                try:
                    open("esp_diag.txt", "a", encoding="utf-8").write(time.strftime("%H:%M:%S ") + rep + "\n")
                except Exception:
                    pass
                state["diag"] = rep[:200]
                if d is not None and d != tm.CUR_DELTA:
                    tm.set_delta(d)
                    state["last_find"] = 0.0
                    print("Сдвиг адресов найден автоматически:", hex(d))
            if state.get("debug") and not state.get("manager") and time.time() - state.get("diag_t", 0.0) > 10.0:
                state["diag_t"] = time.time()
                state["diag"] = tm.diagnose(pm)
                print("DIAG:", state["diag"])
        except Exception as ex:
            state["diag"] = "diag error: %s" % ex


def hud_loop():
    """Определяет по картинке, есть ли в углу счётчик цели («N of M»): тогда это уровень-миссия."""
    sct3 = mss.MSS()
    while True:
        time.sleep(0.25)
        try:
            geom = state.get("geom")
            if not geom:
                continue
            cx_, cy_, cw_, ch_ = geom
            shot = sct3.grab({"left": cx_, "top": cy_, "width": 240, "height": 90})
            a = np.asarray(shot)[..., :3].astype(np.int16)[..., ::-1]      # RGB
            r, g, b = a[..., 0], a[..., 1], a[..., 2]
            m = (r > 85) & (r - b > 70) & (g > 45) & (g < r - 25) & (b < 45)
            fa = m[10:80, 10:95].mean()
            state["fa"] = float(fa)
            fb = m[10:70, 110:225].mean()
            state["hud_counter"] = bool(fa > 0.5 and fb < 0.1)
            # плашка размера / счётчик в углу есть только внутри уровня: в меню выбора оверлей прячем
            hud_now = bool(fa > 0.12)
            state["hud_miss"] = 0 if hud_now else state.get("hud_miss", 0) + 1
            if hud_now:
                state["hud_ever"] = True
            if state.get("hud_ever"):
                state["in_level"] = hud_now or state["hud_miss"] < 4
            else:                                         # плашку не распознали (другое разрешение): уровень = в мире что-то движется
                state["in_level"] = time.time() - state.get("t_move", 0.0) < 1.5
        except Exception:
            pass


def auto_mission(ents, area_p):
    """Крупнейшая группа одинаковых существ (цвет+площадь), которые можно съесть сейчас или почти."""
    groups = {}
    for e in ents[1:]:
        groups.setdefault(type_key(e), 0)
        groups[type_key(e)] += 1
    best, bs = None, None
    for k, c in groups.items():
        if 2 <= c <= 40 and k[3] <= area_p * 1.5:
            sc = (c, k[3])
            if bs is None or sc > bs:
                best, bs = k, sc
    return best


def planner_loop():
    while True:
        snap = state.get("snap")
        if snap is None or snap is state.get("done"):
            time.sleep(0.01)
            continue
        state["done"] = snap
        t_pl0 = time.perf_counter()
        try:
            if state["mode"] == "auto":
                if state["hud_counter"]:
                    cur = state["mission"]
                    ents_, _, area_, _ = snap
                    if cur is None or not any(type_key(e) == cur for e in ents_[1:]):
                        state["mission"] = auto_mission(ents_, area_)
                else:
                    state["mission"] = None
            else:
                state["mission"] = state["mode"]
            if state.get("mission"):
                state["plan"] = mission_plan(*snap, state["mission"])
            else:
                state["plan"] = plan(*snap)
        except Exception as ex:
            state["plan"] = None
            state["info"] = "plan error: %s" % ex
        time.sleep(max(0.03, 2.0 * (time.perf_counter() - t_pl0)))     # планировщик не занимает процессор постоянно


MENU_ITEMS = [("circles", "Кружки: можно съесть / нельзя"),
              ("route", "Маршрут к цели"),
              ("gain", "Подписи: прирост к победе, %"),
              ("danger", "Опасные существа (кольца убийц)"),
              ("warn", "Хищник рядом: стрелка отхода"),
              ("warn_early", "Хищник из-за края карты: заранее"),
              ("proj", "Снаряды: линии полёта"),
              ("incoming", "Стрелки объектов из-за карты"),
              ("victory", "Прогресс до победы")]
state.setdefault("opt", {})
state["keys"] = {}
state["menu"] = False
state["menu_i"] = 0
state["tab"] = 0
state["hit"] = []
state["drag"] = None
state["ct"] = True
state["t_start"] = time.time()


def O(k):
    return state["opt"].get(k, True)


def save_opts():
    try:
        cfg = _json.load(open("esp_config.json", encoding="utf-8")) if _os.path.exists("esp_config.json") else {}
        cfg["OPT"] = state["opt"]
        cfg["VAL"] = state["val"]
        _json.dump(cfg, open("esp_config.json", "w", encoding="utf-8"), indent=2)
    except Exception:
        pass


def key_edge(vk):
    cur = bool(user32.GetAsyncKeyState(vk) & 0x8000)
    prev = state["keys"].get(vk, False)
    state["keys"][vk] = cur
    return cur and not prev


def set_clickthrough(flag):
    """Меню открыто - окно ловит мышь; закрыто - клики проходят в игру."""
    if state["ct"] == flag:
        return
    state["ct"] = flag
    st = user32.GetWindowLongW(hwnd_ov, GWL_EXSTYLE)
    st = (st | 0x20) if flag else (st & ~0x20)
    user32.SetWindowLongW(hwnd_ov, GWL_EXSTYLE, st)


def apply_val(k, v):
    global SWITCH
    state["val"][k] = v
    if k == "switch":
        SWITCH = float(v)
    elif k == "lat":
        state["lat"] = float(v) / 1000.0


def _slider_set(h, x):
    k, lo, hi, st = h["key"], h["lo"], h["hi"], h["step"]
    frac = min(1.0, max(0.0, (x - h["x0"]) / float(h["x1"] - h["x0"])))
    v = lo + (hi - lo) * frac
    v = round(v / st) * st
    v = min(hi, max(lo, v))
    if isinstance(st, int) and isinstance(lo, int):
        v = int(v)
    else:
        v = round(v, 2)
    apply_val(k, v)


def _on_down(ev):
    if not state["menu"]:
        return
    for h in state["hit"]:
        if h["x0"] <= ev.x <= h["x1"] and h["y0"] <= ev.y <= h["y1"]:
            kind = h["kind"]
            if kind == "tab":
                state["tab"] = h["key"]
            elif kind == "toggle":
                state["opt"][h["key"]] = not O(h["key"])
                save_opts()
            elif kind == "slider":
                state["drag"] = h
                _slider_set(h, ev.x)
            elif kind == "reset":
                state["opt"].clear()
                state["val"].clear()
                apply_val("switch", 1.6)
                apply_val("lat", 30)
                state["val"].clear()
                save_opts()
            elif kind == "close":
                state["menu"] = False
            elif kind == "exit":
                state["quit"] = True
            return


def _on_move(ev):
    h = state.get("drag")
    if h:
        _slider_set(h, ev.x)


def _on_up(ev):
    if state.get("drag"):
        state["drag"] = None
        save_opts()


canvas.bind("<Button-1>", _on_down)
canvas.bind("<B1-Motion>", _on_move)
canvas.bind("<ButtonRelease-1>", _on_up)


def menu_tick(cw, ch):
    """Меню: Insert открыть/закрыть. Мышкой: вкладки, переключатели, ползунки. С клавиатуры на вкладке 'Функции': стрелки и Enter."""
    if key_edge(0x2D):                                  # Insert
        state["menu"] = not state["menu"]
    if state["menu"] and key_edge(0x1B):
        state["menu"] = False
    set_clickthrough(not state["menu"])
    state["hit"] = []
    if key_edge(0x79):                                  # F10: отладка
        state["debug"] = not state.get("debug", False)
    if state.get("debug"):
        dbg = "manager=%s | сущ=%d | in_level=%s | плашка: была=%s fa=%.2f | движение %.1f с назад | окно=%s | exe base=%s size=%d | сборка 7 vt=%s" % (
            "ДА" if state.get("manager") else "НЕТ", len((state.get("raw") or [[]])[0]), state.get("in_level"), state.get("hud_ever", False),
            state.get("fa", -1.0), time.time() - state.get("t_move", 0.0), state.get("geom"), EXE_BASE, EXE_SIZE, hex(tm.LEVEL_VTABLE))
        canvas.create_text(10, ch - 24, anchor="nw", fill="#ffff40", font=("Consolas", 10), text=dbg)
        if state.get("diag") and not state.get("manager"):
            canvas.create_text(10, ch - 44, anchor="nw", fill="#ffff40", font=("Consolas", 10), text=state["diag"])
        if time.time() - state.get("dbg_log", 0.0) > 5.0:
            state["dbg_log"] = time.time()
            print("DEBUG:", dbg)
    if not state["menu"]:
        if time.time() - state["t_start"] < 10.0:
            canvas.create_text(cw / 2, ch - 40, fill="#40ff80", font=("Segoe UI", 13, "bold"), text="INSERT - меню настроек")
        return
    if state["tab"] == 0:
        if key_edge(0x26):
            state["menu_i"] = (state["menu_i"] - 1) % len(MENU_ITEMS)
        if key_edge(0x28):
            state["menu_i"] = (state["menu_i"] + 1) % len(MENU_ITEMS)
        if key_edge(0x0D) or key_edge(0x20):
            k = MENU_ITEMS[state["menu_i"]][0]
            state["opt"][k] = not O(k)
            save_opts()
    x0, y0, w = 30, 60, 540
    rows_h = (34 * len(MENU_ITEMS)) if state["tab"] == 0 else (50 * len(SETTINGS))
    h = 120 + rows_h + 50
    canvas.create_rectangle(x0, y0, x0 + w, y0 + h, fill="#10141c", outline="#40ff80", width=2)
    canvas.create_text(x0 + 16, y0 + 10, anchor="nw", fill="#40ff80", font=("Segoe UI", 15, "bold"), text="Tasty Planet ESP")
    canvas.create_text(x0 + w - 16, y0 + 14, anchor="ne", fill="#9aa4b5", font=("Segoe UI", 10), text="Insert - закрыть")
    for i, (name, tx) in enumerate((("Функции", x0 + 16), ("Настройки", x0 + 150))):
        sel = state["tab"] == i
        canvas.create_rectangle(tx, y0 + 46, tx + 124, y0 + 76, fill="#24304a" if sel else "#161b26", outline="#40ff80" if sel else "#3a4254")
        canvas.create_text(tx + 62, y0 + 61, fill="#ffffff", font=("Segoe UI", 12, "bold" if sel else "normal"), text=name)
        state["hit"].append({"kind": "tab", "key": i, "x0": tx, "y0": y0 + 46, "x1": tx + 124, "y1": y0 + 76})
    top = y0 + 92
    if state["tab"] == 0:
        for i, (k, name) in enumerate(MENU_ITEMS):
            yy = top + 34 * i
            on = O(k)
            if i == state["menu_i"]:
                canvas.create_rectangle(x0 + 8, yy, x0 + w - 8, yy + 30, fill="#1b2336", outline="")
            canvas.create_text(x0 + 20, yy + 6, anchor="nw", fill="#ffffff", font=("Segoe UI", 12), text=name)
            bx = x0 + w - 90
            canvas.create_rectangle(bx, yy + 3, bx + 66, yy + 27, fill="#1f6b3a" if on else "#6b2a2a", outline="")
            canvas.create_text(bx + 33, yy + 15, fill="#ffffff", font=("Segoe UI", 11, "bold"), text="ВКЛ" if on else "ВЫКЛ")
            state["hit"].append({"kind": "toggle", "key": k, "x0": x0 + 8, "y0": yy, "x1": x0 + w - 8, "y1": yy + 30})
    else:
        for i, (k, name, lo, hi, st, dflt) in enumerate(SETTINGS):
            yy = top + 50 * i
            v = V(k) if k != "lat" else round(state["lat"] * 1000)
            canvas.create_text(x0 + 20, yy, anchor="nw", fill="#ffffff", font=("Segoe UI", 11), text=name)
            canvas.create_text(x0 + w - 20, yy, anchor="ne", fill="#40ff80", font=("Segoe UI", 11, "bold"),
                               text=("%g" % v))
            tx0, tx1, ty = x0 + 22, x0 + w - 22, yy + 32
            canvas.create_rectangle(tx0, ty - 3, tx1, ty + 3, fill="#2a3246", outline="")
            frac = (float(v) - lo) / float(hi - lo)
            kx = tx0 + (tx1 - tx0) * min(1.0, max(0.0, frac))
            canvas.create_rectangle(tx0, ty - 3, kx, ty + 3, fill="#40ff80", outline="")
            canvas.create_oval(kx - 8, ty - 8, kx + 8, ty + 8, fill="#ffffff", outline="#40ff80", width=2)
            state["hit"].append({"kind": "slider", "key": k, "lo": lo, "hi": hi, "step": st,
                                 "x0": tx0, "x1": tx1, "y0": yy + 14, "y1": yy + 46})
    by = y0 + h - 40
    canvas.create_rectangle(x0 + 16, by, x0 + 176, by + 28, fill="#3a2a2a", outline="#7a4a4a")
    canvas.create_text(x0 + 96, by + 14, fill="#ffffff", font=("Segoe UI", 11), text="Сбросить всё")
    state["hit"].append({"kind": "reset", "x0": x0 + 16, "y0": by, "x1": x0 + 176, "y1": by + 28})
    canvas.create_rectangle(x0 + 196, by, x0 + 336, by + 28, fill="#3a2a2a", outline="#7a4a4a")
    canvas.create_text(x0 + 266, by + 14, fill="#ffffff", font=("Segoe UI", 11), text="Выход из ESP")
    state["hit"].append({"kind": "exit", "x0": x0 + 196, "y0": by, "x1": x0 + 336, "y1": by + 28})
    canvas.create_rectangle(x0 + w - 136, by, x0 + w - 16, by + 28, fill="#1f6b3a", outline="")
    canvas.create_text(x0 + w - 76, by + 14, fill="#ffffff", font=("Segoe UI", 11, "bold"), text="Закрыть")
    state["hit"].append({"kind": "close", "x0": x0 + w - 136, "y0": by, "x1": x0 + w - 16, "y1": by + 28})


def tick():
    if (user32.GetAsyncKeyState(0x77) & 0x8000) or state.get("quit"):      # F8 или кнопка "Выход" в меню
        root.destroy()
        return
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd or user32.IsIconic(hwnd):
        root.withdraw()
        root.after(300, tick)
        return
    root.deiconify()
    cx, cy, cw, ch = tm.client_area(hwnd)
    if (cx, cy, cw, ch) != state["geom"]:
        root.geometry("%dx%d+%d+%d" % (cw, ch, cx, cy))
        state["geom"] = (cx, cy, cw, ch)

    if state["manager"] is None and time.time() - state["last_find"] > 1.0:
        reattach()
        setup_manager()
    raw = state.get("raw")
    ents = None
    if state["manager"] and raw and time.perf_counter() - raw[2] < 0.5:
        ents = raw

    canvas.delete("all")
    menu_tick(cw, ch)
    menu_ids = canvas.find_all()
    if not ents and EXE_SIZE and EXE_SIZE != EXPECTED_EXE_SIZE:
        canvas.create_text(cw / 2, 70, fill="#ff6060", font=("Segoe UI", 14, "bold"),
                           text="ESP: другая версия игры (exe %d байт, нужна %d) - чит не найдёт данные" % (EXE_SIZE, EXPECTED_EXE_SIZE))
    if not state.get("in_level", False):
        root.after(100, tick)
        return
    if not ents:
        if state.get("debug"):
            canvas.create_text(10, 10, anchor="nw", fill="yellow", font=("Consolas", 12),
                               text="ESP: жду уровень...")
        root.after(100, tick)
        return

    f9 = bool(user32.GetAsyncKeyState(0x78) & 0x8000)          # F9: сменить режим целей
    if f9 and not state["f9"]:
        kinds = {}
        for e in ents[0][1:]:
            kinds[type_key(e)] = kinds.get(type_key(e), 0) + 1
        opts = ["auto", None] + [k for k, c in sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0])) if 2 <= c <= 40]
        cur_i = opts.index(state["mode"]) if state["mode"] in opts else 0
        state["mode"] = opts[(cur_i + 1) % len(opts)]
        state["plan"] = None
    state["f9"] = f9

    # компенсация задержки: сдвигаем существ вперёд по скорости (скорость считает поток чтения)
    if user32.GetAsyncKeyState(0x72) & 0x8000:      # F3: меньше задержка
        state["lat"] = max(0.0, state["lat"] - 0.0005)
    if user32.GetAsyncKeyState(0x73) & 0x8000:      # F4: больше задержка
        state["lat"] = min(0.15, state["lat"] + 0.0005)
    raw_ents, kin, tread = ents
    now_p = time.perf_counter()
    paused = now_p - state["last_change"] > 0.15      # игра на паузе: ничего не двигается
    dead = state["dead"]
    ents = []
    for e0 in raw_ents:
        if e0["addr"] in dead and not e0["player"]:
            continue                                   # существо уже поедается
        e = dict(e0)
        k = kin.get(e["addr"])
        e["vx"], e["vy"] = (k[3], k[4]) if (k and not e0["player"]) else (0.0, 0.0)
        _sp = math.hypot(e["vx"], e["vy"])
        e["danger"] = (not e0["player"]) and e["area"] <= 700.0 and (_sp >= 350.0 or (_sp >= 40.0 and is_projectile(e)))   # снаряд (лазер/пуля, в т.ч. медленные)
        if k:
            dtp = min(now_p - k[0], 0.05) + state["lat"]
            if paused or math.hypot(k[3], k[4]) < (4.0 if e0["player"] else 12.0):
                dtp = 0.0
            lim_ = 40.0 if e0["player"] else 18.0
            e["x"] += max(-lim_, min(lim_, k[3] * dtp))
            e["y"] += max(-lim_, min(lim_, k[4] * dtp))
        ents.append(e)

    player = ents[0]
    area_p = player["area"]
    if area_p <= 1:
        root.after(33, tick)
        return

    if user32.GetAsyncKeyState(0x74) & 0x8000:      # F5
        state["adj"] *= 0.9995
    if user32.GetAsyncKeyState(0x75) & 0x8000:      # F6
        state["adj"] *= 1.0005

    if user32.GetAsyncKeyState(0x21) & 0x8000:      # PageUp: камера опережает сильнее
        state["camlat"] = min(0.12, state.get("camlat", 0.0) + 0.0004)
    if user32.GetAsyncKeyState(0x22) & 0x8000:      # PageDown: камера опережает слабее
        state["camlat"] = max(-0.08, state.get("camlat", 0.0) - 0.0004)
    cdat = kin.get("cam")
    if cdat:
        dtp = min(now_p - cdat[0], 0.05) + state["lat"] + state.get("camlat", 0.0)
        if paused or math.hypot(cdat[3], cdat[4]) < 4.0:
            dtp = 0.0
        camx = cdat[1] + max(-40.0, min(40.0, cdat[3] * dtp))
        camy = cdat[2] + max(-40.0, min(40.0, cdat[4] * dtp))
        state["zoom"] = 1.0 / cdat[5]
        s = (ch / 1050.0) / cdat[5] * state["adj"]
    else:
        # масштаб зависит от скорости слизи (замер): едет -> 1.5, стоит -> плавно до 1.8 (после паузы 0.3 с)
        pk = kin.get(player["addr"])
        spd = math.hypot(pk[3], pk[4]) if pk else 0.0
        now_z = time.perf_counter()
        dtz = 0.0 if paused else min(0.1, now_z - state.get("tz", now_z))
        state["tz"] = now_z
        cur_still = spd < 50.0
        if cur_still != state["zstill"]:
            state["zstill"], state["zsince"] = cur_still, 0.0
        else:
            state["zsince"] += dtz
        still = state["zstill"] if state["zsince"] >= 0.3 else (not state["zstill"])
        ztg = 1.8 if still else 1.5
        state["zoom"] += max(-0.16 * dtz, min(0.21 * dtz, ztg - state["zoom"]))
        s = state["zoom"] * (ch / 1050.0) * state["adj"]
        # камера плавно догоняет слизь (подобрано по записи: k ~ 8.3 1/с)
        L, H = state["size"]
        limx = max(0.0, L / 2 - (cw / 2) / s)
        limy = max(0.0, H / 2 - (ch / 2) / s)
        tx, ty = clamp(player["x"], limx), clamp(player["y"], limy)
        now = time.time()
        dtc = 0.0 if paused else min(0.2, now - state.get("tcam", now))
        state["tcam"] = now
        if state.get("cam") is None or abs(state["cam"][0] - tx) > 900:
            state["cam"] = (tx, ty)
        k = 1.0 - math.exp(-8.3 * dtc)
        state["cam"] = (state["cam"][0] + k * (tx - state["cam"][0]),
                        state["cam"][1] + k * (ty - state["cam"][1]))
        camx, camy = state["cam"]


    def to_screen(x, y):
        return (x - camx) * s + cw / 2, (y - camy) * s + ch / 2

    px, py = to_screen(player["x"], player["y"])
    best, best_score = None, 0.0
    for e in ents[1:]:
        a = e["area"]
        if a <= 1 or abs(e["x"]) > 5000 or abs(e["y"]) > 5000:
            continue
        sx, sy = to_screen(e["x"], e["y"])
        edible = a < area_p * EDIBLE_MARGIN
        if not (-60 < sx < cw + 60 and -60 < sy < ch + 60):
            continue
        r = max(6.0, math.sqrt(a / math.pi) * s)
        col = "#00ff00" if edible else ("#6f9fbf" if is_passive(e) else "#ff3030")
        if e.get("danger") and O("proj"):
            canvas.create_oval(sx - r - 6, sy - r - 6, sx + r + 6, sy + r + 6, outline="#ff00ff", width=3)
            canvas.create_text(sx, sy - r - 12, fill="#ff00ff", font=("Consolas", 12, "bold"), text="!")
            vv_ = math.hypot(e["vx"], e["vy"])
            if vv_ > 1.0:                                # луч полёта снаряда на ~1.2 с вперёд
                canvas.create_line(sx, sy, sx + e["vx"] * 1.2 * s, sy + e["vy"] * 1.2 * s,
                                   fill="#ff00ff", width=2, dash=(4, 4))
            continue
        if (not edible) and is_eater(e) and O("danger"):                 # съест при касании: яркое толстое кольцо + подпись
            canvas.create_oval(sx - r - 5, sy - r - 5, sx + r + 5, sy + r + 5, outline="#ff0000", width=2, dash=(5, 4))
            canvas.create_oval(sx - r, sy - r, sx + r, sy + r, outline="#ff0000", width=6)
            canvas.create_text(sx, sy, fill="#ff0000", font=("Consolas", 12, "bold"), text="СЪЕСТ ТЕБЯ")
        elif not O("circles"):
            pass
        elif is_passive(e) and not edible:
            if state.get("debug"):                        # сквозные (пыль, листья, облака): в обычном режиме не рисуем, чтобы не засорять экран
                canvas.create_oval(sx - r, sy - r, sx + r, sy + r, outline="#6f9fbf", width=1)
        else:
            canvas.create_oval(sx - r, sy - r, sx + r, sy + r, outline=col, width=3)

    # объекты, которые сейчас за краем карты и влетают внутрь: стрелка у границы экрана + время до въезда
    LL, HH = state["size"]
    arr = []
    for e in ents[1:]:
        vx, vy = e.get("vx", 0.0), e.get("vy", 0.0)
        if math.hypot(vx, vy) < 20.0 or e["area"] < 150:
            continue
        if abs(e["x"]) <= LL / 2 and abs(e["y"]) <= HH / 2:
            continue
        te_ = 0.0
        ok = True
        for p_, v_, h_ in ((e["x"], vx, LL / 2), (e["y"], vy, HH / 2)):
            if abs(p_) > h_:
                if p_ * v_ >= 0:
                    ok = False
                    break
                te_ = max(te_, (abs(p_) - h_) / abs(v_))
        if ok and te_ < 12.0:
            arr.append((te_, e))
    arr.sort(key=lambda z: z[0])
    for te_, e in (arr[:10] if O("incoming") else []):
        ex_, ey_ = to_screen(e["x"], e["y"])
        mx = min(max(ex_, 30), cw - 30)
        my = min(max(ey_, 30), ch - 30)
        col = "#00ff00" if e["area"] < area_p * EDIBLE_MARGIN else "#ff3030"
        vv = math.hypot(e["vx"], e["vy"])
        ux, uy = e["vx"] / vv, e["vy"] / vv
        canvas.create_polygon(mx + ux * 16, my + uy * 16, mx - ux * 8 - uy * 9, my - uy * 8 + ux * 9,
                              mx - ux * 8 + uy * 9, my - uy * 8 - ux * 9, fill=col, outline="white")
        gain = state["G"] * e["area"]
        canvas.create_text(mx, my - 20 if my > 60 else my + 24, fill=col, font=("Consolas", 11, "bold"),
                           text=("%.1f с" % te_) + ((" " + glabel(gain)) if e["area"] < area_p * EDIBLE_MARGIN else " ✗"))

    state["snap"] = (ents, player, area_p, state["size"])
    pl = state.get("plan")
    if state["mission"] and not pl:
        canvas.create_text(cw / 2, 60, fill="#ff9900", font=("Consolas", 14, "bold"),
                           text="миссия: нет достижимых целей (или все съедены)")
    if pl:
        te, path, rest, total = pl
        emap = {e["addr"]: e for e in ents}             # свежие (уже сдвинутые вперёд) данные существ
        ex_ids = te.get("extras", [])
        te = emap.get(te.get("addr"))
        if te is not None:
            te = dict(te)
            te["extras"] = ex_ids
        rest = [emap[e["addr"]] for e in rest if e.get("addr") in emap]
        if te is None:                                  # цель съедена: мгновенно берём следующую из цепочки
            if rest:
                te = rest[0]
                rest = rest[1:]
                path = [(player["x"], player["y"]), (te["x"], te["y"])]
            else:
                state["plan"] = None
                pl = None
        if pl:
            path = list(path[:-1]) + [(te["x"], te["y"])]   # последний узел пути - на текущем месте цели
            total = state["G"] * (te["area"] + sum(e["area"] for e in rest)
                                  + sum(emap[i]["area"] for i in te.get("extras", []) if i in emap))
            state["plan"] = (te, path, rest, total)
            pl = (te, path, rest, total)
    if pl and O("route"):
        te, path, rest, total = pl
        pts = list(to_screen(player["x"], player["y"]))
        for wx, wy in path[1:]:
            pts += list(to_screen(wx, wy))
        if len(pts) >= 4:
            canvas.create_line(*pts, fill="yellow", width=int(V("line_w")), smooth=len(pts) > 6)
        bx, by = to_screen(te["x"], te["y"])
        r = max(10.0, math.sqrt(te["area"] / math.pi) * s) + 6
        canvas.create_oval(bx - r, by - r, bx + r, by + r, outline="yellow", width=4)
        canvas.create_text(bx + r + 4, by - r, anchor="sw", fill="yellow",
                           font=("Consolas", 13, "bold"), text=("цель, всего %d шт" % total) if state["mission"] else (("%s (всего +%.0f)" % (glabel(state["G"] * te["area"]), total)) if state.get("debug") else glabel(state["G"] * te["area"])))
        for i in te.get("extras", []):                   # попутные цели
            ee = emap.get(i)
            if ee is None or ee["area"] >= area_p:
                continue
            x3, y3 = to_screen(ee["x"], ee["y"])
            r3 = max(8.0, math.sqrt(ee["area"] / math.pi) * s) + 5
            canvas.create_oval(x3 - r3, y3 - r3, x3 + r3, y3 + r3, outline="yellow", width=3)
            canvas.create_text(x3, y3 - r3 - 2, anchor="s", fill="yellow", font=("Consolas", 11, "bold"),
                               text=glabel(state["G"] * ee["area"]))
        lx, ly = bx, by
        for k, e2 in enumerate(rest[:int(V("chain_n"))], 2):
            x2, y2 = to_screen(e2["x"], e2["y"])
            canvas.create_line(lx, ly, x2, y2, fill="orange", width=2, dash=(6, 4))
            r2 = max(8.0, math.sqrt(e2["area"] / math.pi) * s) + 4
            canvas.create_oval(x2 - r2, y2 - r2, x2 + r2, y2 + r2, outline="orange", width=3)
            canvas.create_text(x2, y2 - r2 - 2, anchor="s", fill="orange",
                               font=("Consolas", 12, "bold"), text=str(k))
            lx, ly = x2, y2
    canvas.create_oval(px - 8, py - 8, px + 8, py + 8, outline="cyan", width=2)

    # хищники рядом (больше слизи и плывут): предупреждение и стрелка бегства
    prr = math.sqrt(area_p / math.pi)
    for e in (ents[1:] if O("danger") else []):
        if e["area"] < area_p or not is_eater(e):
            continue
        static_k = math.hypot(e.get("vx", 0.0), e.get("vy", 0.0)) < 20.0
        rr_ = math.sqrt(e["area"] / math.pi)
        dd_ = math.hypot(e["x"] - player["x"], e["y"] - player["y"])
        pk2 = kin.get(player["addr"])
        pvx, pvy = (pk2[3], pk2[4]) if pk2 else (0.0, 0.0)
        # скорость сближения: >0 - сближаемся, <0 - отплываем
        close_rate = -(((player["x"] - e["x"]) * (pvx - e.get("vx", 0.0)) + (player["y"] - e["y"]) * (pvy - e.get("vy", 0.0))) / max(dd_, 1.0))
        reach = V("reach_near") if close_rate > -40.0 else V("reach_away")          # когда отплываем, стрелка исчезает раньше
        if static_k:
            reach = V("reach_static")
        if dd_ > prr + rr_ + reach:
            if static_k:
                continue
            # заранее: хищник ещё далеко / за картой, но летит на нас - считаем сближение вперёд
            if not O("warn_early"):
                continue
            rvx, rvy = e.get("vx", 0.0) - pvx, e.get("vy", 0.0) - pvy
            v2 = rvx * rvx + rvy * rvy
            if v2 < 400.0:
                continue
            tt = max(0.0, min(V("early_t"), -((e["x"] - player["x"]) * rvx + (e["y"] - player["y"]) * rvy) / v2))
            dm = math.hypot(e["x"] - player["x"] + rvx * tt, e["y"] - player["y"] + rvy * tt)
            if dm > prr + rr_ + 110.0 or tt <= 0.0:
                continue
            LL, HH = state["size"]
            off_x, off_y = abs(e["x"]) > LL / 2, abs(e["y"]) > HH / 2
            if off_x or off_y:                       # хищник за краем карты: предупреждаем, только если слизь у этого края
                near_edge = V("edge_dist")
                ok_x = off_x and (LL / 2 - abs(player["x"])) < near_edge and player["x"] * e["x"] > 0
                ok_y = off_y and (HH / 2 - abs(player["y"])) < near_edge and player["y"] * e["y"] > 0
                if not (ok_x or ok_y):
                    continue
            hx, hy = to_screen(e["x"], e["y"])
            ddx, ddy = hx - cw / 2, hy - ch / 2
            k = min((cw / 2 - 50) / max(abs(ddx), 1e-6), (ch / 2 - 50) / max(abs(ddy), 1e-6), 1.0)
            ax, ay = cw / 2 + ddx * k, ch / 2 + ddy * k
            nn = max(math.hypot(ddx, ddy), 1.0)
            canvas.create_line(ax - ddx / nn * 60, ay - ddy / nn * 60, ax, ay, fill="#ff3030", width=6, arrow="last")
            canvas.create_text(ax, ay - 18, fill="#ff3030", font=("Consolas", 13, "bold"),
                               text="ХИЩНИК %.1f с%s" % (tt, " (из-за карты)" if abs(e["x"]) > state["size"][0] / 2 or abs(e["y"]) > state["size"][1] / 2 else ""))
            continue
        if not O("warn"):
            continue
        hx, hy = to_screen(e["x"], e["y"])
        zr = (rr_ + prr + 100.0) * s
        if not static_k:
            canvas.create_oval(hx - zr, hy - zr, hx + zr, hy + zr, outline="#ff3030", width=2, dash=(6, 6))
        ux, uy = (player["x"] - e["x"]) / max(dd_, 1.0), (player["y"] - e["y"]) / max(dd_, 1.0)
        canvas.create_line(px, py, px + ux * 140, py + uy * 140, fill="#ff3030", width=5, arrow="last")
        canvas.create_text(px, py - 30, fill="#ff3030", font=("Consolas", 14, "bold"), text="ХИЩНИК РЯДОМ")

    # запись для разбора (F7: старт/стоп; файл esp_rec.json.gz)
    f7 = bool(user32.GetAsyncKeyState(0x76) & 0x8000)
    if f7 and not state.get("f7") :
        if state.get("rec") is None:
            state["rec"] = []
            state["rec_t0"] = time.perf_counter()
            print("ЗАПИСЬ: пошла (F7 ещё раз - остановить и сохранить)")
        else:
            import gzip, json
            with gzip.open("esp_rec.json.gz", "wt", encoding="utf-8") as fh:
                json.dump({"size": state["size"], "G": state["G"], "frames": state["rec"]}, fh)
            print("ЗАПИСЬ: сохранено %d кадров в esp_rec.json.gz" % len(state["rec"]))
            state["rec"] = None
    state["f7"] = f7
    if state.get("rec") is not None and len(state["rec"]) < 20000:
        pl_ = state.get("plan")
        state["rec"].append({
            "t": round(time.perf_counter() - state["rec_t0"], 3),
            "p": [round(player["x"], 1), round(player["y"], 1), round(area_p, 1)],
            "G": round(state["G"], 3), "ps": round(state.get("pspeed", 0.0), 1),
            "cam": [round(camx, 2), round(camy, 2), round(s, 4), round(now_p, 4)],
            "craw": ([round(cdat[1], 2), round(cdat[2], 2), round(cdat[3], 1), round(cdat[4], 1), round(cdat[0], 4)] if cdat else None),
            "pk": ([round(pk_[3], 1), round(pk_[4], 1), round(pk_[0], 4)] if (pk_ := kin.get(player["addr"])) else None),
            "plan": None if not pl_ else {
                "te": [pl_[0].get("addr"), round(pl_[0]["x"], 1), round(pl_[0]["y"], 1), round(pl_[0]["area"], 1)],
                "rest": [e_.get("addr") for e_ in pl_[2]], "ex": pl_[0].get("extras", []),
                "path": [[round(a_, 1), round(b_, 1)] for a_, b_ in pl_[1]]},
            "e": [[e_["addr"], round(e_["x"], 1), round(e_["y"], 1), round(e_["area"], 1),
                   round(e_.get("vx", 0.0), 1), round(e_.get("vy", 0.0), 1)] for e_ in ents[1:]]})

    vic = state.get("vic")
    if vic and O("victory"):
        ah = state.setdefault("ahist", [])
        tn = time.time()
        if not ah or tn - ah[-1][0] >= 0.5:
            ah.append((tn, area_p))
            while ah and tn - ah[0][0] > 12.0:
                ah.pop(0)
        eta = ""
        if len(ah) >= 4 and ah[-1][0] - ah[0][0] > 4.0:
            rate = (ah[-1][1] - ah[0][1]) / (ah[-1][0] - ah[0][0])
            if rate > 1.0 and area_p < vic:
                eta = " | ~%d с" % ((vic - area_p) / rate)
        canvas.create_text(cw / 2, 18, fill="#40ff80", font=("Consolas", 14, "bold"),
                           text="до победы: %.0f%%%s" % (min(100.0, 100.0 * area_p / vic), eta)
                           + ((" (площадь %.0f / %.0f)" % (area_p, vic)) if state.get("debug") else ""))

    state["frames"] += 1
    if time.time() - state["t0"] >= 1.0:
        state["info"] = "ESP %.0f fps | окно %dx%d | существ %d | площадь %.0f | масштаб %.3f (уверенность %.1f)%s" % (
            state["frames"] / (time.time() - state["t0"]), cw, ch, len(ents), area_p, state["zoom"],
            state["conf"], " | цели: %s (F9)" % (("авто: " if state["mode"] == "auto" else "") + ("все" if not state["mission"] else "цвет %s площадь %d" % (state["mission"][:3], state["mission"][3]))) + " | задержка %.0f мс (F3/F4), камера %+.0f мс (PgUp/PgDn) | F7 запись, F10 отладка" % (state["lat"] * 1000, state.get("camlat", 0.0) * 1000) + ("" if EXCLUDED else " | виден на снимках"))
        if state.get("debug"):
            print(state["info"])
        state["frames"] = 0
        state["t0"] = time.time()
    if state.get("debug"):
        canvas.create_text(10, 10, anchor="nw", fill="#00ffff", font=("Consolas", 11), text=state["info"])
    for _i in menu_ids:                                  # меню поверх всего остального
        canvas.tag_raise(_i)
    root.after(10, tick)


print("Оверлей запущен. Выход: F8. Запись для разбора: F7 (старт/стоп). Ручная поправка масштаба: F5 (меньше), F6 (больше).")
if VISIBLE:
    print("Оверлей виден на скриншотах (режим по умолчанию).")
elif not EXCLUDED:
    print("ВНИМАНИЕ: Windows не дала скрыть оверлей от снимков, запускай без ключа --hidden")
threading.Thread(target=reader_loop, daemon=True).start()
threading.Thread(target=planner_loop, daemon=True).start()
threading.Thread(target=hud_loop, daemon=True).start()
threading.Thread(target=diag_loop, daemon=True).start()
tick()
root.mainloop()
