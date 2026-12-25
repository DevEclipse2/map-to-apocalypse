from collections import OrderedDict
import json
import math
from pathlib import Path
import sqlite3
import struct
import zlib
import pygame

# --- Constants matching tile_builder.py & sqbasher.py ---
R_EARTH = 6378137.0
QUANT_SCALE = 16384.0

GEOM_POLYLINE = 0
GEOM_POLYGON = 1

STYLE_MOTORWAY  = 1
STYLE_PRIMARY   = 2
STYLE_STREET    = 3
STYLE_FOOTWAY   = 4
STYLE_RAIL      = 5
STYLE_BUILDING  = 6
STYLE_WATER     = 7
STYLE_PARK      = 8
STYLE_COASTLINE = 9

FLAG_TUNNEL = 1 << 0
FLAG_BRIDGE = 1 << 1

CAT_TRANSIT = 1 << 0
CAT_POI     = 1 << 1
CAT_FLAVOR  = 1 << 2
CAT_PLACE   = 1 << 3

LOD_SIZES = {0: 100_000, 1: 10_000, 2: 1_000, 3: 500}
PIP_W, PIP_H = 320, 240

# --- Pip-Boy Phosphor Green Palette ---
BG_COLOR       = (4, 14, 7)
LETTERBOX_COL  = (2, 7, 3)
GRID_COLOR     = (12, 42, 20)
WATER_FILL     = (8, 32, 16)
WATER_EDGE     = (20, 95, 45)
PARK_FILL      = (10, 38, 18)
PARK_EDGE      = (24, 110, 50)
BLDG_FILL      = (14, 48, 22)
BLDG_EDGE      = (32, 140, 62)
FOOTWAY_COLOR  = (22, 85, 38)
STREET_COLOR   = (32, 145, 62)
PRIMARY_COLOR  = (45, 210, 90)
MOTORWAY_COLOR = (75, 255, 125)
RAIL_COLOR     = (110, 255, 160)
COAST_COLOR    = (55, 235, 105)
HUD_BG         = (6, 22, 10)
HUD_TEXT       = (55, 255, 110)
HUD_DIM        = (28, 130, 58)
HIGHLIGHT      = (180, 255, 195)

STYLE_ORDER = {
    STYLE_WATER: 0,
    STYLE_PARK: 1,
    STYLE_BUILDING: 2,
    STYLE_COASTLINE: 3,
    STYLE_FOOTWAY: 4,
    STYLE_STREET: 5,
    STYLE_PRIMARY: 6,
    STYLE_MOTORWAY: 7,
    STYLE_RAIL: 8,
}

BUCKET_GLYPHS = {
    "airport": "AIR", "district": "DST", "town": "TWN", "peak": "PK", "park": "PRK",
    "mtr": "MTR", "mtr_exit": "EX", "ferry": "FRY", "bus_hub": "BUS", "tram": "TRM",
    "medical": "MED", "civic": "CIV", "mall": "MLL", "supply": "SUP", "food": "FD",
    "landmark": "LMK", "restroom": "WC",
    "bunker": "BNK", "military": "MIL", "hazard": "RAD", "ruins": "RUI", "comms": "COM",
}


def latlon_to_3857(lat: float, lon: float) -> tuple[float, float]:
    x = math.radians(lon) * R_EARTH
    y = math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) * R_EARTH
    return x, y


def m3857_to_latlon(x: float, y: float) -> tuple[float, float]:
    lon = math.degrees(x / R_EARTH)
    lat = math.degrees(2.0 * math.atan(math.exp(y / R_EARTH)) - math.pi / 2.0)
    return lat, lon


def decode_tile(blob: bytes, tile_size: int, tx: int, ty: int) -> list[tuple]:
    """Unpacks a PB v1 tile blob (auto-detecting zlib compression) into world-meter features."""
    raw = blob if blob[:2] == b"PB" else zlib.decompress(blob)
    magic, version, lod, feat_count = struct.unpack_from("<2sBBI", raw, 0)
    if magic != b"PB":
        return []

    ox = tx * tile_size
    oy = ty * tile_size
    inv_scale = tile_size / QUANT_SCALE

    features = []
    offset = 8
    for _ in range(feat_count):
        geom_type, style_id, layer, flags, sql_id, vcount = struct.unpack_from("<BBbBIH", raw, offset)
        offset += 10
        coords = struct.unpack_from(f"<{vcount * 2}h", raw, offset)
        offset += vcount * 4

        pts = [
            (ox + coords[i] * inv_scale, oy + coords[i + 1] * inv_scale)
            for i in range(0, len(coords), 2)
        ]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bbox = (min(xs), max(xs), min(ys), max(ys))
        features.append((STYLE_ORDER.get(style_id, 5), geom_type, style_id, layer, flags, sql_id, pts, bbox))

    features.sort(key=lambda f: (f[0], f[3]))
    return features


# Maximum horizontal view span (meters) before each tier disappears completely
TIER_MAX_VIEW_M = {
    # Tier 1: Last to go (Districts & Airports)
    "airport":  120_000.0,
    "district":  90_000.0,
    "town":      35_000.0,
    # Tier 2: Major Transit (MTR & Ferries)
    "mtr":       18_000.0,
    "ferry":     14_000.0,
    "bus_hub":    8_000.0,
}

def poi_max_view_m(subcat: str, size_m2: int) -> float:
    """Returns the max view_w_m (screen width in meters) where this POI is still visible."""
    if subcat in TIER_MAX_VIEW_M:
        return TIER_MAX_VIEW_M[subcat]

    # Tier 3: Smaller POIs scale smoothly by area (sqrt(area) ≈ building width in meters)
    # 0 m² point -> 1,200m | 1,000 m² -> 2,400m | 10,000 m² -> 5,000m | 50,000 m² -> 9,700m
    area_span = math.sqrt(max(0, size_m2)) * 38.0
    return min(10_000.0, 1_200.0 + area_span)


class TileCache:
    def __init__(self, conn: sqlite3.Connection, max_tiles: int = 160):
        self.conn = conn
        self.max_tiles = max_tiles
        self.cache: OrderedDict[tuple[int, int, int], list[tuple]] = OrderedDict()

    def get(self, lod: int, tx: int, ty: int) -> list[tuple]:
        key = (lod, tx, ty)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]

        row = self.conn.execute(
            "SELECT data FROM tiles WHERE lod = ? AND tx = ? AND ty = ?", key
        ).fetchone()
        feats = decode_tile(row[0], LOD_SIZES[lod], tx, ty) if row else []

        self.cache[key] = feats
        if len(self.cache) > self.max_tiles:
            self.cache.popitem(last=False)
        return feats


def draw_dashed_line(surf, color, pts, width=1, dash_px=6, gap_px=4):
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            continue
        ux, uy = dx / dist, dy / dist
        pos = 0.0
        while pos < dist:
            end = min(pos + dash_px, dist)
            pygame.draw.line(
                surf, color,
                (x1 + ux * pos, y1 + uy * pos),
                (x1 + ux * end, y1 + uy * end),
                width,
            )
            pos += dash_px + gap_px


def pick_lod(view_w_m: float) -> int:
    if view_w_m > 35_000:
        return 0
    if view_w_m > 5_000:
        return 1
    if view_w_m > 1_200:
        return 2
    return 3


def pick_grid_step(mpp: float, target_px: float) -> int:
    target = mpp * target_px
    for step in (50, 100, 250, 500, 1000, 2500, 5000, 10000, 25000, 50000, 100000):
        if step >= target:
            return step
    return 100000


def build_scanlines(width: int, height: int, step: int = 3, alpha: int = 50) -> pygame.Surface:
    surf = pygame.Surface((width, height), pygame.SRCALPHA)
    for y in range(0, height, step):
        pygame.draw.line(surf, (0, 0, 0, alpha), (0, y), (width, y))
    return surf


def compute_pip_rect(win_w: int, win_h: int) -> pygame.Rect:
    """Computes the largest 4:3 rectangle centered inside the desktop window."""
    scale = min(win_w / PIP_W, win_h / PIP_H)
    rw = max(1, int(PIP_W * scale))
    rh = max(1, int(PIP_H * scale))
    return pygame.Rect((win_w - rw) // 2, (win_h - rh) // 2, rw, rh)


def main():
    base_dir = Path(__file__).resolve().parent
    db_path = base_dir / "ignorethis" / "hong_kong_locales.db"
    if not db_path.exists():
        raise FileNotFoundError(f"Map DB not found: {db_path}")

    conn = sqlite3.connect(str(db_path))
    tile_cache = TileCache(conn, max_tiles=160)

    pygame.init()
    W, H = 1280, 800
    screen = pygame.display.set_mode((W, H), pygame.RESIZABLE)
    pygame.display.set_caption("PIP-BOY 3000 // VECTOR MAP RENDERER")
    clock = pygame.time.Clock()

    # Fonts: crisp pixel font for 320x240, readable monospace for desktop
    font_pip = pygame.font.SysFont("consolas,couriernew,monospace", 9)
    font_sm  = pygame.font.SysFont("consolas,couriernew,monospace", 12)
    font_md  = pygame.font.SysFont("consolas,couriernew,monospace", 14, bold=True)

    pip_surf = pygame.Surface((PIP_W, PIP_H))
    scanlines_desk = build_scanlines(W, H, step=3, alpha=50)
    scanlines_pip  = build_scanlines(PIP_W, PIP_H, step=2, alpha=45)

    # Start centered on Victoria Harbour / Central, Hong Kong
    cam_x, cam_y = latlon_to_3857(22.2855, 114.1577)
    mpp = 6.0  # meters per canvas pixel

    pip_mode = False  # Toggle with '0' key
    cat_mask = CAT_TRANSIT | CAT_POI | CAT_FLAVOR | CAT_PLACE
    show_scanlines = True
    show_labels = True
    lod_override: int | None = None
    selected_poi = None

    dragging = False
    drag_moved = False
    last_mouse = (0, 0)
    visible_pois = []

    def get_canvas_metrics():
        if pip_mode:
            return PIP_W, PIP_H, compute_pip_rect(W, H)
        return W, H, pygame.Rect(0, 0, W, H)

    def window_to_canvas(mx: float, my: float) -> tuple[float, float]:
        cw, ch, dst = get_canvas_metrics()
        return ((mx - dst.x) * (cw / dst.w), (my - dst.y) * (ch / dst.h))

    def world_to_canvas(wx: float, wy: float, cw: int, ch: int) -> tuple[float, float]:
        return (cw * 0.5 + (wx - cam_x) / mpp, ch * 0.5 - (wy - cam_y) / mpp)

    def canvas_to_world(cx: float, cy: float, cw: int, ch: int) -> tuple[float, float]:
        return (cam_x + (cx - cw * 0.5) * mpp, cam_y - (cy - ch * 0.5) * mpp)

    running = True
    while running:
        cw, ch, dst_rect = get_canvas_metrics()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

            elif event.type == pygame.VIDEORESIZE:
                W, H = event.w, event.h
                screen = pygame.display.set_mode((W, H), pygame.RESIZABLE)
                scanlines_desk = build_scanlines(W, H, step=3, alpha=50)

            elif event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    dragging = True
                    drag_moved = False
                    last_mouse = event.pos
                elif event.button in (4, 5):
                    cx, cy = window_to_canvas(*event.pos)
                    wx, wy = canvas_to_world(cx, cy, cw, ch)
                    factor = 0.8 if event.button == 4 else 1.25
                    mpp = max(0.15, min(600.0, mpp * factor))
                    cam_x = wx - (cx - cw * 0.5) * mpp
                    cam_y = wy + (cy - ch * 0.5) * mpp

            elif event.type == pygame.MOUSEWHEEL:
                cx, cy = window_to_canvas(*pygame.mouse.get_pos())
                wx, wy = canvas_to_world(cx, cy, cw, ch)
                factor = 0.82 ** event.y
                mpp = max(0.15, min(600.0, mpp * factor))
                cam_x = wx - (cx - cw * 0.5) * mpp
                cam_y = wy + (cy - ch * 0.5) * mpp

            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                dragging = False
                if not drag_moved:
                    cx, cy = window_to_canvas(*event.pos)
                    hit_r = 10.0 if pip_mode else 16.0
                    best, best_d = None, hit_r
                    for poi in visible_pois:
                        px, py = world_to_canvas(poi[5], poi[6], cw, ch)
                        d = math.hypot(cx - px, cy - py)
                        if d < best_d:
                            best_d = d
                            best = poi
                    selected_poi = best

            elif event.type == pygame.MOUSEMOTION and dragging:
                dx = event.pos[0] - last_mouse[0]
                dy = event.pos[1] - last_mouse[1]
                if abs(dx) > 2 or abs(dy) > 2:
                    drag_moved = True
                # Scale drag delta from window pixels to canvas pixels
                cam_x -= dx * (cw / dst_rect.w) * mpp
                cam_y += dy * (ch / dst_rect.h) * mpp
                last_mouse = event.pos

            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_0:
                    # Preserve visible horizontal span in meters when switching resolution
                    old_cw = PIP_W if pip_mode else W
                    pip_mode = not pip_mode
                    new_cw = PIP_W if pip_mode else W
                    mpp = max(0.15, min(600.0, mpp * (old_cw / new_cw)))
                elif event.key == pygame.K_ESCAPE:
                    selected_poi = None
                elif event.key == pygame.K_1:
                    cat_mask ^= CAT_TRANSIT
                elif event.key == pygame.K_2:
                    cat_mask ^= CAT_POI
                elif event.key == pygame.K_3:
                    cat_mask ^= CAT_FLAVOR
                elif event.key == pygame.K_4:
                    cat_mask ^= CAT_PLACE
                elif event.key == pygame.K_s:
                    show_scanlines = not show_scanlines
                elif event.key == pygame.K_l:
                    show_labels = not show_labels
                elif event.key == pygame.K_a:
                    lod_override = None
                elif event.key in (pygame.K_F1, pygame.K_F2, pygame.K_F3, pygame.K_F4):
                    lod_override = event.key - pygame.K_F1

        # Refresh metrics in case '0' was pressed this frame
        cw, ch, dst_rect = get_canvas_metrics()
        canvas = pip_surf if pip_mode else screen

        # Smooth arrow-key panning
        keys = pygame.key.get_pressed()
        pan_speed = (4.0 if pip_mode else 12.0) * mpp
        if keys[pygame.K_UP]:
            cam_y += pan_speed
        if keys[pygame.K_DOWN]:
            cam_y -= pan_speed
        if keys[pygame.K_LEFT]:
            cam_x -= pan_speed
        if keys[pygame.K_RIGHT]:
            cam_x += pan_speed

        canvas.fill(BG_COLOR)

        view_w_m = cw * mpp
        half_w_m = view_w_m * 0.5
        half_h_m = ch * mpp * 0.5
        view_min_x, view_max_x = cam_x - half_w_m, cam_x + half_w_m
        view_min_y, view_max_y = cam_y - half_h_m, cam_y + half_h_m

        # 1. Procedural Metric Grid
        grid_step = pick_grid_step(mpp, target_px=64.0 if pip_mode else 120.0)
        gx = math.floor(view_min_x / grid_step) * grid_step
        hud_h = 14 if pip_mode else 24
        grid_font = font_pip if pip_mode else font_sm

        while gx <= view_max_x:
            sx, _ = world_to_canvas(gx, cam_y, cw, ch)
            pygame.draw.line(canvas, GRID_COLOR, (sx, 0), (sx, ch), 1)
            if not pip_mode:
                lbl = grid_font.render(chr(65 + (int(gx // grid_step) % 26)), True, HUD_DIM)
                canvas.blit(lbl, (sx + 3, hud_h + 3))
            gx += grid_step

        gy = math.floor(view_min_y / grid_step) * grid_step
        while gy <= view_max_y:
            _, sy = world_to_canvas(cam_x, gy, cw, ch)
            pygame.draw.line(canvas, GRID_COLOR, (0, sy), (cw, sy), 1)
            if not pip_mode:
                lbl = grid_font.render(f"{int(gy // grid_step) % 100:02d}", True, HUD_DIM)
                canvas.blit(lbl, (4, sy + 2))
            gy += grid_step

        # 2. Fetch & Render Visible Tiles
        lod = lod_override if lod_override is not None else pick_lod(view_w_m)
        tile_size = LOD_SIZES[lod]
        min_tx = math.floor(view_min_x / tile_size) - 1
        max_tx = math.floor(view_max_x / tile_size) + 1
        min_ty = math.floor(view_min_y / tile_size) - 1
        max_ty = math.floor(view_max_y / tile_size) + 1

        dash_len = 4 if pip_mode else 8
        gap_len  = 3 if pip_mode else 6
        feats_drawn = 0

        inv_mpp = 1.0 / mpp
        half_w, half_h = cw * 0.5, ch * 0.5
        draw_bldg_outline = mpp < 2.5

        for tx in range(min_tx, max_tx + 1):
            for ty in range(min_ty, max_ty + 1):
                for _, geom_type, style_id, layer, flags, sql_id, pts, (fx0, fx1, fy0, fy1) in tile_cache.get(lod, tx, ty):
                    if fx1 < view_min_x or fx0 > view_max_x or fy1 < view_min_y or fy0 > view_max_y:
                        continue

                    spts = [(half_w + (px - cam_x) * inv_mpp, half_h - (py - cam_y) * inv_mpp) for px, py in pts]
                    is_tunnel = bool(flags & FLAG_TUNNEL)

                    if geom_type == GEOM_POLYGON and len(spts) >= 3:
                        if style_id == STYLE_BUILDING:
                            pygame.draw.polygon(canvas, BLDG_FILL, spts)
                            if draw_bldg_outline:
                                pygame.draw.polygon(canvas, BLDG_EDGE, spts, 1)
                        if style_id == STYLE_WATER:
                            pygame.draw.polygon(canvas, WATER_FILL, spts)
                            pygame.draw.polygon(canvas, WATER_EDGE, spts, 1)
                        elif style_id == STYLE_PARK:
                            pygame.draw.polygon(canvas, PARK_FILL, spts)
                            pygame.draw.polygon(canvas, PARK_EDGE, spts, 1)
                        elif style_id == STYLE_BUILDING:
                            pygame.draw.polygon(canvas, BLDG_FILL, spts)
                            pygame.draw.polygon(canvas, BLDG_EDGE, spts, 1)
                        feats_drawn += 1

                    elif geom_type == GEOM_POLYLINE and len(spts) >= 2:
                        if style_id == STYLE_COASTLINE:
                            pygame.draw.lines(canvas, COAST_COLOR, False, spts, 1 if pip_mode else 2)
                        elif style_id == STYLE_MOTORWAY:
                            w = 2 if (not pip_mode and view_w_m < 18_000) else 1
                            if is_tunnel:
                                draw_dashed_line(canvas, MOTORWAY_COLOR, spts, w, dash_len, gap_len)
                            else:
                                pygame.draw.lines(canvas, MOTORWAY_COLOR, False, spts, w)
                        elif style_id == STYLE_PRIMARY:
                            w = 1 if pip_mode else 2
                            if is_tunnel:
                                draw_dashed_line(canvas, PRIMARY_COLOR, spts, w, dash_len, gap_len)
                            else:
                                pygame.draw.lines(canvas, PRIMARY_COLOR, False, spts, w)
                        elif style_id == STYLE_STREET:
                            if is_tunnel:
                                draw_dashed_line(canvas, STREET_COLOR, spts, 1, dash_len, gap_len)
                            else:
                                pygame.draw.lines(canvas, STREET_COLOR, False, spts, 1)
                        elif style_id == STYLE_FOOTWAY:
                            if is_tunnel:
                                draw_dashed_line(canvas, FOOTWAY_COLOR, spts, 1, 3, 3)
                            else:
                                pygame.draw.lines(canvas, FOOTWAY_COLOR, False, spts, 1)
                        elif style_id == STYLE_RAIL:
                            w = 1 if pip_mode else 2
                            if is_tunnel:
                                draw_dashed_line(canvas, RAIL_COLOR, spts, w, dash_len, gap_len)
                            else:
                                pygame.draw.lines(canvas, RAIL_COLOR, False, spts, w)
                        feats_drawn += 1

        # 3. Query & Render Locales (Shrinking & Fading by Zoom + Importance)
        poi_limit = 40 if pip_mode else 120
        visible_pois = conn.execute(
            """
            SELECT l.id, l.name, l.subcategory, l.category, l.importance, l.x, l.y, l.size_m2, l.extra_tags
            FROM locales l
            JOIN locales_rtree r ON l.id = r.id
            WHERE r.max_x >= ? AND r.min_x <= ?
              AND r.max_y >= ? AND r.min_y <= ?
              AND (l.category & ?) != 0
            ORDER BY l.importance DESC, l.size_m2 DESC
            LIMIT ?
            """,
            (view_min_x, view_max_x, view_min_y, view_max_y, cat_mask, poi_limit),
        ).fetchall()

        occupied_boxes: list[pygame.Rect] = []
        for poi in visible_pois:
            pid, name, subcat, cat, imp, px, py, size_m2, extra_tags = poi
            sx, sy = world_to_canvas(px, py, cw, ch)
            ix, iy = int(sx), int(sy)

            is_selected = selected_poi is not None and selected_poi[0] == pid
            max_view = poi_max_view_m(subcat, size_m2)
            # Tighter horizon in 320x240 Pip-Boy mode so the small screen stays clean
            if pip_mode:
                max_view *= 0.75

            # Check if user isolated a single filter category (e.g., only FLV or only TRN)
            single_filter_mode = (cat_mask != 0) and ((cat_mask & (cat_mask - 1)) == 0)

            # Max POIs we're happy showing at full size before zoom-culling kicks in
            comfort_budget = 14 if pip_mode else 40
            sparse_screen = len(visible_pois) <= comfort_budget

            # Bypass zoom-out hiding when a single filter is isolated OR the screen is sparse
            bypass_culling = single_filter_mode or sparse_screen

            ratio = view_w_m / max_view  # 0.0 (very close) -> 1.0 (vanishing point)

            # Stage 1: Disappear completely
            if not is_selected and not bypass_culling and ratio > 1.0:
                continue

            col = HIGHLIGHT if is_selected else HUD_TEXT

            # Stage 2: Shrunk 2x2 blip (skipped in single-filter or sparse mode)
            if not is_selected and not bypass_culling and ratio > 0.65:
                canvas.fill(HUD_DIM, (ix - 1, iy - 1, 2, 2))
                continue

            # Stage 3: Full icon (shrinks slightly as ratio approaches 0.65)
            if pip_mode:
                r = 3 if ratio < 0.30 else 2
                stroke = 1
            else:
                r = 6 if ratio < 0.20 else (4 if ratio < 0.45 else 3)
                stroke = 2 if r >= 5 else 1

            if cat & CAT_TRANSIT:
                pygame.draw.rect(canvas, BG_COLOR, (ix - r, iy - r, r * 2, r * 2))
                pygame.draw.rect(canvas, col, (ix - r, iy - r, r * 2, r * 2), stroke)
            elif cat & CAT_FLAVOR:
                pts_tri = [(ix, iy - r), (ix - r, iy + r), (ix + r, iy + r)]
                pygame.draw.polygon(canvas, BG_COLOR, pts_tri)
                pygame.draw.polygon(canvas, col, pts_tri, stroke)
            elif cat & CAT_PLACE:
                pts_dia = [(ix, iy - r), (ix + r, iy), (ix, iy + r), (ix - r, iy)]
                pygame.draw.polygon(canvas, col, pts_dia, 1)
            else:
                pygame.draw.circle(canvas, BG_COLOR, (ix, iy), r)
                pygame.draw.circle(canvas, col, (ix, iy), r, stroke)

            # Tier 3: Label (only when close enough or high enough importance or when not much stuff)
            if show_labels and (is_selected or bypass_culling or ratio <= 0.45):
                if pip_mode:
                    short_name = name if len(name) <= 16 else name[:15] + "."
                    surf = font_pip.render(short_name, False, col)
                else:
                    glyph = BUCKET_GLYPHS.get(subcat, "POI")
                    txt = f"[{glyph}] {name}" if imp >= 130 else name
                    surf = font_sm.render(txt, True, col)

                rect = surf.get_rect(midleft=(ix + r + 3, iy))
                if is_selected or not any(rect.colliderect(b) for b in occupied_boxes):
                    bg_rect = rect.inflate(2, 1)
                    pygame.draw.rect(canvas, BG_COLOR, bg_rect)
                    canvas.blit(surf, rect)
                    occupied_boxes.append(bg_rect)

        # 4. CRT Scanlines
        if show_scanlines:
            canvas.blit(scanlines_pip if pip_mode else scanlines_desk, (0, 0))

        # 5. Top HUD Bar
        pygame.draw.rect(canvas, HUD_BG, (0, 0, cw, hud_h))
        pygame.draw.line(canvas, HUD_TEXT, (0, hud_h), (cw, hud_h), 1)
        clat, clon = m3857_to_latlon(cam_x, cam_y)
        lod_tag = f"L{lod}{'*' if lod_override is not None else ''}"

        if pip_mode:
            hud = f"PIP {lod_tag} {view_w_m/1000:.2f}km {clat:.3f}N {clon:.3f}E {clock.get_fps():.0f}F"
            canvas.blit(font_pip.render(hud, False, HUD_TEXT), (3, 3))
        else:
            filters = " ".join([
                "[1:TRN]" if (cat_mask & CAT_TRANSIT) else " 1:trn ",
                "[2:POI]" if (cat_mask & CAT_POI) else " 2:poi ",
                "[3:FLV]" if (cat_mask & CAT_FLAVOR) else " 3:flv ",
                "[4:PLC]" if (cat_mask & CAT_PLACE) else " 4:plc ",
            ])
            hud = (
                f" DESK | {lod_tag} | {mpp:.2f}m/px | Grid:{grid_step}m | "
                f"{clat:.4f}N {clon:.4f}E | Feats:{feats_drawn} POIs:{len(visible_pois)} | "
                f"{clock.get_fps():.0f}FPS | {filters} | [0:PIP]"
            )
            canvas.blit(font_sm.render(hud, True, HUD_TEXT), (4, 5))

        # 6. Inspect Panel
        if selected_poi:
            pid, name, subcat, cat, imp, px, py, size_m2, extra_tags = selected_poi
            if pip_mode:
                raw_t = ""
                if extra_tags:
                    try:
                        raw_t = json.loads(extra_tags).get("raw_type", "")
                    except json.JSONDecodeError:
                        pass
                lines = [
                    name[:36],
                    f"{subcat.upper()}{('/' + raw_t) if raw_t else ''} IMP:{imp} {size_m2:,}m2",
                ]
                box_h = 26
                box = pygame.Rect(4, ch - box_h - 4, cw - 8, box_h)
                pygame.draw.rect(canvas, HUD_BG, box)
                pygame.draw.rect(canvas, HUD_TEXT, box, 1)
                for idx, line in enumerate(lines):
                    canvas.blit(font_pip.render(line, False, HUD_TEXT), (box.x + 4, box.y + 3 + idx * 11))
            else:
                lines = [
                    f"LOCALE #{pid}: {name}",
                    f"BUCKET: {subcat.upper()}   IMP: {imp}   AREA: {size_m2:,}  m^2",
                ]
                if extra_tags:
                    try:
                        for k, v in json.loads(extra_tags).items():
                            lines.append(f"  {k}: {v}")
                    except json.JSONDecodeError:
                        lines.append(f"  {extra_tags}")
                box_h = 16 + len(lines) * 18
                box = pygame.Rect(12, ch - box_h - 12, 420, box_h)
                pygame.draw.rect(canvas, HUD_BG, box)
                pygame.draw.rect(canvas, HUD_TEXT, box, 2)
                for idx, line in enumerate(lines):
                    fnt = font_md if idx == 0 else font_sm
                    canvas.blit(fnt.render(line, True, HUD_TEXT), (box.x + 10, box.y + 8 + idx * 18))

        # 7. Present to Desktop Window
        if pip_mode:
            screen.fill(LETTERBOX_COL)
            scaled = pygame.transform.scale(pip_surf, (dst_rect.w, dst_rect.h))
            screen.blit(scaled, dst_rect.topleft)
            pygame.draw.rect(screen, HUD_DIM, dst_rect, 1)

        pygame.display.flip()
        clock.tick(60)

    conn.close()
    pygame.quit()


if __name__ == "__main__":
    main()