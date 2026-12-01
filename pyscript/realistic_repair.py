import math
import time
import re
import traceback

import gta
from gta import world, player, ui, natives

INTERVAL_MS = 0
REPAIR_DURATION = 6.0
TRIGGER_DISTANCE = 2.0
MIN_DAMAGE_THRESHOLD = 995.0

repairing = False
repair_started = 0.0
repair_step = 0
repair_vehicle = 0
repair_is_bike = False
hood_opened = False

last_driven_veh = 0
welcome_shown = False
spawn_ready_at = 0.0
last_hint_time = 0.0
hud_sf = 0
pressed_keys = set()

_TAG_RE = re.compile(r"~[a-zA-Z0-9_]+~|<[^>]+>")

def strip_tags(text):
    return _TAG_RE.sub("", str(text))

def native(module, name, *args):
    mod = getattr(natives, module, None) if module else natives
    fn = getattr(mod, name, None) if mod else None
    if fn is None:
        return None
    converted = []
    for arg in args:
        if hasattr(arg, "handle"):
            converted.append(arg.handle)
        else:
            converted.append(arg)
    try:
        return fn(*converted)
    except Exception:
        return None

def notify(message):
    for raw_line in str(message).split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        try:
            ui.notify(line)
        except Exception:
            clean = strip_tags(line)
            native("hud", "BEGIN_TEXT_COMMAND_THEFEED_POST", "STRING")
            native("hud", "ADD_TEXT_COMPONENT_SUBSTRING_PLAYER_NAME", clean)
            native("hud", "END_TEXT_COMMAND_THEFEED_POST_TICKER", False, True)

def subtitle(message, duration=400):
    clean = strip_tags(message)
    if len(clean) > 95:
        clean = clean[:92] + "..."
    try:
        ui.show_subtitle(clean, int(duration))
    except Exception:
        native("hud", "BEGIN_TEXT_COMMAND_PRINT", "STRING")
        native("hud", "ADD_TEXT_COMPONENT_SUBSTRING_PLAYER_NAME", clean)
        native("hud", "END_TEXT_COMMAND_PRINT", int(duration), True)

def draw_corner_hud(text):
    global hud_sf
    if not hud_sf:
        hud_sf = native("graphics", "REQUEST_SCALEFORM_MOVIE", "instructional_buttons")
    if hud_sf and native("graphics", "HAS_SCALEFORM_MOVIE_LOADED", hud_sf):
        native("graphics", "BEGIN_SCALEFORM_MOVIE_METHOD", hud_sf, "CLEAR_ALL")
        native("graphics", "END_SCALEFORM_MOVIE_METHOD")
        native("graphics", "BEGIN_SCALEFORM_MOVIE_METHOD", hud_sf, "SET_CLEAR_SPACE")
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_INT", 200)
        native("graphics", "END_SCALEFORM_MOVIE_METHOD")
        native("graphics", "BEGIN_SCALEFORM_MOVIE_METHOD", hud_sf, "SET_DATA_SLOT")
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_INT", 0)
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_PLAYER_NAME_STRING", "")
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_PLAYER_NAME_STRING", strip_tags(text))
        native("graphics", "END_SCALEFORM_MOVIE_METHOD")
        native("graphics", "BEGIN_SCALEFORM_MOVIE_METHOD", hud_sf, "DRAW_INSTRUCTIONAL_BUTTONS")
        native("graphics", "END_SCALEFORM_MOVIE_METHOD")
        native("graphics", "BEGIN_SCALEFORM_MOVIE_METHOD", hud_sf, "SET_BACKGROUND_COLOUR")
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_INT", 0)
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_INT", 0)
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_INT", 0)
        native("graphics", "SCALEFORM_MOVIE_METHOD_ADD_PARAM_INT", 135)
        native("graphics", "END_SCALEFORM_MOVIE_METHOD")
        native("graphics", "DRAW_SCALEFORM_MOVIE_FULLSCREEN", hud_sf, 255, 255, 255, 255, 0)

def sound(name, sound_set):
    native("audio", "PLAY_SOUND_FRONTEND", -1, name, sound_set, True)

def me():
    try:
        return player.current().ped
    except Exception:
        return None

def handle(entity):
    if entity is None or entity is False:
        return 0
    if isinstance(entity, int):
        return entity
    return int(getattr(entity, "handle", 0) or 0)

def exists(entity):
    h = handle(entity)
    if h <= 0:
        return False
    return bool(native("entity", "DOES_ENTITY_EXIST", h))

def position(entity):
    h = handle(entity)
    if h <= 0 or not exists(h):
        return None
    p = native("entity", "GET_ENTITY_COORDS", h, True)
    if p is None:
        return None
    try:
        return (float(p.x), float(p.y), float(p.z))
    except Exception:
        try:
            px, py, pz = p
            return (float(px), float(py), float(pz))
        except Exception:
            return None

def offset_coords(entity, ox, oy, oz):
    h = handle(entity)
    if h <= 0:
        return None
    res = native("entity", "GET_OFFSET_FROM_ENTITY_IN_WORLD_COORDS", h, float(ox), float(oy), float(oz))
    if res is None:
        return None
    try:
        return (float(res.x), float(res.y), float(res.z))
    except Exception:
        try:
            rx, ry, rz = res
            return (float(rx), float(ry), float(rz))
        except Exception:
            return None

def distance(a, b):
    ax, ay, az = a
    bx, by, bz = b
    return math.sqrt((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2)

def is_intro_mission_active():
    ppos = position(me())
    if ppos is None:
        return True
    px, py, _ = ppos
    if px > 3000.0 and py < -3500.0:
        return True
    for script_name in ("prologue1", "armenian1", "armenian2"):
        cnt = native(
            "script",
            "GET_NUMBER_OF_THREADS_RUNNING_THE_SCRIPT_WITH_THIS_HASH",
            native("misc", "GET_HASH_KEY", script_name),
        )
        if isinstance(cnt, int) and cnt > 0:
            return True
    return False

def is_two_wheeler(veh):
    h = handle(veh)
    if h <= 0 or not exists(h):
        return False
    model = native("entity", "GET_ENTITY_MODEL", h)
    if not model:
        return False
    if native("vehicle", "IS_THIS_MODEL_A_BIKE", model):
        return True
    if native("vehicle", "IS_THIS_MODEL_A_QUADBIKE", model):
        return True
    if native("vehicle", "IS_THIS_MODEL_A_BICYCLE", model):
        return True
    return False

def get_repair_spot(veh):
    h = handle(veh)
    if h <= 0 or not exists(h):
        return None
    if is_two_wheeler(h):
        spot = offset_coords(h, 0.95, 0.0, 0.0)
        return spot if spot else position(h)
    model = native("entity", "GET_ENTITY_MODEL", h)
    front_y = 2.25
    if model:
        dims = native("misc", "GET_MODEL_DIMENSIONS", model)
        if isinstance(dims, (tuple, list)) and len(dims) >= 2:
            max_vec = dims[1]
            try:
                front_y = float(max_vec.y) + 0.65
            except Exception:
                try:
                    front_y = float(max_vec[1]) + 0.65
                except Exception:
                    pass
    spot = offset_coords(h, 0.0, front_y, 0.0)
    return spot if spot else position(h)

def is_vehicle_damaged(veh):
    h = handle(veh)
    if h <= 0 or not exists(h):
        return False
    if native("fire", "IS_ENTITY_ON_FIRE", h):
        return True
    if native("vehicle", "IS_VEHICLE_DAMAGED", h):
        return True
    eng = native("vehicle", "GET_VEHICLE_ENGINE_HEALTH", h)
    body = native("vehicle", "GET_VEHICLE_BODY_HEALTH", h)
    if isinstance(eng, (int, float)) and eng < MIN_DAMAGE_THRESHOLD:
        return True
    if isinstance(body, (int, float)) and body < MIN_DAMAGE_THRESHOLD:
        return True
    for wheel in range(8):
        if native("vehicle", "IS_VEHICLE_TYRE_BURST", h, wheel, False):
            return True
    return False

def find_target_vehicle(ppos):
    candidates = []
    if last_driven_veh > 0 and exists(last_driven_veh):
        candidates.append(last_driven_veh)
    ped_h = handle(me())
    if ped_h > 0:
        last_native = handle(native("ped", "GET_VEHICLE_PED_IS_IN", ped_h, True))
        if last_native > 0 and exists(last_native) and last_native not in candidates:
            candidates.append(last_native)
    px, py, pz = ppos
    for flags in (127, 71, 70, 0):
        closest = handle(native("vehicle", "GET_CLOSEST_VEHICLE", px, py, pz, 9.0, 0, flags))
        if closest > 0 and exists(closest) and closest not in candidates:
            candidates.append(closest)
    try:
        all_vehs = world.get_all_vehicles() if hasattr(world, "get_all_vehicles") else world.vehicles
        for v in all_vehs:
            vh = handle(v)
            if vh > 0 and exists(vh) and vh not in candidates:
                candidates.append(vh)
    except Exception:
        pass
    best_veh = 0
    best_dist = TRIGGER_DISTANCE + 0.01
    for veh_h in candidates:
        if not is_vehicle_damaged(veh_h):
            continue
        spot = get_repair_spot(veh_h)
        if not spot:
            continue
        d = distance(ppos, spot)
        if d < best_dist:
            best_dist = d
            best_veh = veh_h
    return best_veh

def lock_player_controls():
    for control in (
        30, 31, 32, 33, 34, 35,
        22, 23, 24, 25, 26, 27,
        44, 37, 45, 47, 58, 140, 141, 142, 143,
        59, 60, 61, 62, 63, 64,
    ):
        native("pad", "DISABLE_CONTROL_ACTION", 0, control, True)
    native("pad", "DISABLE_CONTROL_ACTION", 0, 0x9D, True)
    native("pad", "DISABLE_CONTROL_ACTION", 0, 0x13, True)
    native("pad", "DISABLE_CONTROL_ACTION", 0, 0x13C, True)

def face_vehicle(ped_h, veh_h):
    if ped_h <= 0 or veh_h <= 0 or not exists(ped_h) or not exists(veh_h):
        return
    ped_pos = position(ped_h)
    veh_pos = position(veh_h)
    if not ped_pos or not veh_pos:
        return

    dx = veh_pos[0] - ped_pos[0]
    dy = veh_pos[1] - ped_pos[1]
    if abs(dx) + abs(dy) < 0.001:
        return
    heading = math.degrees(math.atan2(dx, dy))
    native("entity", "SET_ENTITY_HEADING", ped_h, heading)

def start_repair(veh_h):
    global repairing, repair_started, repair_step, repair_vehicle, repair_is_bike
    global hood_opened
    ped_h = handle(me())
    if ped_h <= 0 or veh_h <= 0 or not exists(veh_h) or repairing:
        return
    if not is_vehicle_damaged(veh_h):
        return
    repairing = True
    repair_started = time.time()
    repair_step = 0
    repair_vehicle = veh_h
    repair_is_bike = is_two_wheeler(veh_h)
    hood_opened = False
    native("vehicle", "SET_VEHICLE_HANDBRAKE", veh_h, True)
    native("vehicle", "SET_VEHICLE_ENGINE_ON", veh_h, False, True, True)

    spot = get_repair_spot(veh_h)
    vpos = position(veh_h)
    if spot and vpos:
        sx, sy, sz = spot
        vx, vy, _ = vpos
        heading = math.degrees(math.atan2(-(vx - sx), (vy - sy)))
        native("entity", "SET_ENTITY_COORDS_NO_OFFSET", ped_h, sx, sy, sz, False, False, False)
        native("entity", "SET_ENTITY_HEADING", ped_h, heading)
        native("ped", "SET_PED_ON_GROUND_PROPERLY", ped_h)

    if not repair_is_bike:
        native("vehicle", "SET_VEHICLE_DOOR_OPEN", veh_h, 4, False, False)
        hood_opened = True
    native("weapon", "SET_CURRENT_PED_WEAPON", ped_h, native("misc", "GET_HASH_KEY", "WEAPON_UNARMED"), True)
    sound("SELECT", "HUD_FRONTEND_DEFAULT_SOUNDSET")
    notify("~s~ Начат ремонт двигателя...")

def stop_repair(completed=False):
    global repairing, repair_vehicle, repair_is_bike, hood_opened, repair_step
    ped_h = handle(me())
    if repair_vehicle > 0 and exists(repair_vehicle):
        if hood_opened and not repair_is_bike:
            native("vehicle", "SET_VEHICLE_DOOR_SHUT", repair_vehicle, 4, False)
        native("vehicle", "SET_VEHICLE_HANDBRAKE", repair_vehicle, False)
        if completed:
            native("vehicle", "SET_VEHICLE_FIXED", repair_vehicle)
            native("vehicle", "SET_VEHICLE_DEFORMATION_FIXED", repair_vehicle)
            native("vehicle", "SET_VEHICLE_ENGINE_HEALTH", repair_vehicle, 1000.0)
            native("vehicle", "SET_VEHICLE_BODY_HEALTH", repair_vehicle, 1000.0)
            native("vehicle", "SET_VEHICLE_PETROL_TANK_HEALTH", repair_vehicle, 1000.0)
            native("vehicle", "SET_VEHICLE_DIRT_LEVEL", repair_vehicle, 0.0)
            native("vehicle", "SET_VEHICLE_UNDRIVEABLE", repair_vehicle, False)
            sound("Hack_Success", "DLC_HEIST_BIOLAB_PREP_HACKING_SOUNDS")
            notify("~g~Ремонт завершён!~s~ Транспорт полностью восстановлен.")
        else:
            sound("CANCEL", "HUD_FRONTEND_DEFAULT_SOUNDSET")
            notify("~r~Ремонт прерван!~s~ Транспорт не починен.")
    repairing = False
    repair_vehicle = 0
    repair_is_bike = False
    hood_opened = False
    repair_step = 0

def get_current_vehicle_handle(ped_h):
    if ped_h <= 0:
        return 0
    if not native("ped", "IS_PED_IN_ANY_VEHICLE", ped_h, False):
        return 0
    return handle(native("ped", "GET_VEHICLE_PED_IS_IN", ped_h, False))

def on_tick():
    global repair_step, welcome_shown, spawn_ready_at, last_driven_veh, last_hint_time
    try:
        if is_intro_mission_active():
            return
        ped = me()
        ped_h = handle(ped)
        ppos = position(ped_h)
        if ped_h <= 0 or ppos is None:
            return
        if not welcome_shown:
            if native("cam", "IS_SCREEN_FADED_OUT") or native("cam", "IS_SCREEN_FADING_IN"):
                return
            if spawn_ready_at == 0.0:
                spawn_ready_at = time.time() + 1.5
                return
            if time.time() >= spawn_ready_at:
                welcome_shown = True
                notify(
                    "~b~Realistic Repair v1.0~s~ загружен!\n"
                    "Автор: ~y~MemorialHDQ~s~ | Канал: ~b~@memorialmods~s~"
                )
        if native("entity", "IS_ENTITY_DEAD", ped_h, False):
            if repairing:
                stop_repair(completed=False)
            return
        cur_veh = get_current_vehicle_handle(ped_h)
        if cur_veh > 0 and exists(cur_veh):
            last_driven_veh = cur_veh
            return
        if repairing:
            if repair_vehicle <= 0 or not exists(repair_vehicle) or native("fire", "IS_ENTITY_ON_FIRE", repair_vehicle):
                stop_repair(completed=False)
                return
            lock_player_controls()
            elapsed = time.time() - repair_started
            pct = min(100, int((elapsed / REPAIR_DURATION) * 100))
            draw_corner_hud(f"РЕМОНТ: {pct}%  |  F7 — ОТМЕНА")
            if (time.time() - last_hint_time) >= 0.25:
                last_hint_time = time.time()
                subtitle(f"Ремонт транспорта: {pct}%  (F7 — отмена)", 350)
            step = pct // 25
            if step > repair_step and step in (1, 2, 3):
                repair_step = step
                sound("NAV_UP_DOWN", "HUD_FRONTEND_DEFAULT_SOUNDSET")
            if pct >= 100:
                stop_repair(completed=True)
            return
        target_veh = find_target_vehicle(ppos)
        if target_veh > 0:
            if is_two_wheeler(target_veh):
                draw_corner_hud("E — ПОЧИНИТЬ МОТОЦИКЛ")
                if (time.time() - last_hint_time) >= 0.25:
                    last_hint_time = time.time()
                    subtitle("Нажмите E, чтобы починить мотоцикл", 350)
            else:
                draw_corner_hud("E — ОТКРЫТЬ КАПОТ И ПОЧИНИТЬ АВТО")
                if (time.time() - last_hint_time) >= 0.25:
                    last_hint_time = time.time()
                    subtitle("Нажмите E, чтобы открыть капот и починить авто", 350)
            if native("pad", "IS_CONTROL_JUST_PRESSED", 0, 38) or native("pad", "IS_CONTROL_JUST_PRESSED", 0, 51):
                start_repair(target_veh)
    except Exception:
        gta.log("error", traceback.format_exc())

def on_key_down(vk, down, shift, ctrl, alt):
    if not down:
        pressed_keys.discard(vk)
        return
    first_press = vk not in pressed_keys
    pressed_keys.add(vk)
    if not first_press:
        return
    if vk == ord("E"):
        if not repairing and not is_intro_mission_active():
            ped_h = handle(me())
            ppos = position(ped_h)
            if ppos and get_current_vehicle_handle(ped_h) == 0:
                target_veh = find_target_vehicle(ppos)
                if target_veh > 0:
                    start_repair(target_veh)
    elif vk == 0x76:
        if repairing:
            stop_repair(completed=False)

def on_aborted():
    try:
        if repairing:
            stop_repair(completed=False)
    except Exception:
        pass