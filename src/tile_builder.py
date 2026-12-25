from collections import defaultdict
from dataclasses import dataclass
import math
import sqlite3
import osmium
import struct
import zlib

R_EARTH = 6378137.0
QUANT_SCALE = 16384.0  # 0..16383 covers the tile interior; int16 allows overhang
#overflow is thrown into negative space


# Geometry types
GEOM_POLYLINE = 0
GEOM_POLYGON = 1



'''
tile header layout

magic       char[2] verification
version     uint8   for version confirmation
lod         uint8   level of detail check  0 : bigger
feature_cnt uint32  number of stuff present


for each feature,
record 10 bytes + 4x vertex,
geom_type   uint8   bit for polyline or polygon 
style_id    uint8
layer       int8    -5 to +5 (underground MTR/tunnels vs. elevated walkways)
flags       uint8   Bitmask (bit 0 = tunnel/dashed, bit 1 = bridge)
sql_id      uint32  Foreign key to locales.id (0 if unnamed/unlinked)
vertex_cnt  uint16  
vertices    int16[]

'''

# Style IDs for the features
STYLE_MOTORWAY  = 1
STYLE_PRIMARY   = 2
STYLE_STREET    = 3
STYLE_FOOTWAY   = 4
STYLE_RAIL      = 5
STYLE_BUILDING  = 6
STYLE_WATER     = 7
STYLE_PARK      = 8
STYLE_COASTLINE = 9

# Flags bitmask
FLAG_TUNNEL = 1 << 0
FLAG_BRIDGE = 1 << 1

# LOD config: tile size in EPSG:3857 meters + Douglas-Peucker tolerance in meters
LOD_CONFIG = {
    0: {"size": 100_000, "tol": 250.0},
    1: {"size":  10_000, "tol":  25.0},
    2: {"size":   1_000, "tol":   2.0},
    3: {"size":     500, "tol":   0.5},
}

# Which styles appear in which LODs
#importantce goes like that
STYLE_LODS = {
    STYLE_COASTLINE: (0, 1, 2),
    STYLE_MOTORWAY:  (1, 2, 3), #i will not tolerate rail slander
    STYLE_PRIMARY:   (1, 2),
    STYLE_RAIL:      (0, 1, 2, 3),
    STYLE_WATER:     (1, 2),
    STYLE_PARK:      (1, 2),
    STYLE_STREET:    (2, 3),
    STYLE_BUILDING:  (2, 3),
    STYLE_FOOTWAY:   (3,),
}


#type distinctions
MOTORWAY_TYPES = {"motorway", "motorway_link", "trunk", "trunk_link"}
PRIMARY_TYPES  = {"primary", "primary_link", "secondary", "secondary_link", "tertiary", "tertiary_link"}
STREET_TYPES   = {"residential", "unclassified", "service", "living_street", "road"}
FOOTWAY_TYPES  = {"footway", "pedestrian", "steps", "path", "cycleway", "corridor"}
RAIL_TYPES     = {"rail", "subway", "light_rail", "tram", "funicular", "monorail"}


@dataclass(slots=True)
#implementation of the struct
#would have preferred c++ but eh
class TileFeature:
    geom_type: int
    style_id: int
    layer: int
    flags: int
    sql_id: int
    vertices: list[tuple[int, int]]  # Quantized int16 (dx, dy) pairs


#conversion therapy
def latlon_to_3857(lat: float, lon: float) -> tuple[float, float]:
    lat = max(min(lat, 85.05112878), -85.05112878)
    x = math.radians(lon) * R_EARTH
    y = math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) * R_EARTH
    return x, y


#simplifies the big polys 
def simplify_dp(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Iterative Douglas-Peucker simplification (safe for long coastlines)."""
    n = len(pts)
    if n <= 2 or tol <= 0.0:
        return pts

    tol_sq = tol * tol
    keep = [False] * n
    keep[0] = True
    keep[-1] = True
    stack = [(0, n - 1)]

    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue

        x1, y1 = pts[start]
        x2, y2 = pts[end]
        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy

        max_dist_sq = -1.0
        index = -1

        for i in range(start + 1, end):
            px, py = pts[i]
            if seg_len_sq == 0.0:
                dist_sq = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
                t = max(0.0, min(1.0, t))
                proj_x = x1 + t * dx
                proj_y = y1 + t * dy
                dist_sq = (px - proj_x) ** 2 + (py - proj_y) ** 2

            if dist_sq > max_dist_sq:
                max_dist_sq = dist_sq
                index = i

        if max_dist_sq > tol_sq and index != -1:
            keep[index] = True
            stack.append((start, index))
            stack.append((index, end))

    return [pt for pt, k in zip(pts, keep) if k]


def _clip_segment(
    x0: float, y0: float, x1: float, y1: float,
    xmin: float, ymin: float, xmax: float, ymax: float,
) -> tuple[float, float, float, float] | None:
    """Liang-Barsky line clipping so long polylines never overflow int16."""
    dx = x1 - x0
    dy = y1 - y0
    t0, t1 = 0.0, 1.0

    #stolen from stackoverflow
    for p, q in (
        (-dx, x0 - xmin),
        ( dx, xmax - x0),
        (-dy, y0 - ymin),
        ( dy, ymax - y0),
    ):
        if p == 0.0:
            if q < 0.0:
                return None
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r

    return (x0 + t0 * dx, y0 + t0 * dy, x0 + t1 * dx, y0 + t1 * dy)


def clip_polyline_to_box(
    pts: list[tuple[float, float]],
    xmin: float, ymin: float, xmax: float, ymax: float,
) -> list[list[tuple[float, float]]]:
    """Clips a polyline into one or more sub-polylines inside the bounding box."""
    pieces: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []

    for i in range(len(pts) - 1):
        clipped = _clip_segment(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], xmin, ymin, xmax, ymax)
        if clipped is None:
            if len(current) >= 2:
                pieces.append(current)
            current = []
            continue

        cx0, cy0, cx1, cy1 = clipped
        if not current:
            current = [(cx0, cy0), (cx1, cy1)]
        elif abs(current[-1][0] - cx0) < 1e-6 and abs(current[-1][1] - cy0) < 1e-6:
            current.append((cx1, cy1))
        else:
            if len(current) >= 2:
                pieces.append(current)
            current = [(cx0, cy0), (cx1, cy1)]

    if len(current) >= 2:
        pieces.append(current)
    return pieces


def quantize_vertices(
    pts: list[tuple[float, float]], origin_x: float, origin_y: float, tile_size: float
) -> list[tuple[int, int]]:
    """Converts EPSG:3857 coords into tile-local int16 coords, removing duplicate adjacent points."""
    scale = QUANT_SCALE / tile_size
    out: list[tuple[int, int]] = []
    for x, y in pts:
        qx = max(-32768, min(32767, round((x - origin_x) * scale)))
        qy = max(-32768, min(32767, round((y - origin_y) * scale)))
        if not out or out[-1] != (qx, qy):
            out.append((qx, qy))
    return out


def parse_layer_and_flags(tags) -> tuple[int, int]:
    layer = 0
    if "layer" in tags:
        try:
            layer = max(-128, min(127, int(float(tags["layer"]))))
        except ValueError:
            pass

    flags = 0
    if tags.get("tunnel") not in (None, "no", "false") or layer < 0:
        flags |= FLAG_TUNNEL
    if tags.get("bridge") not in (None, "no", "false") or layer > 0:
        flags |= FLAG_BRIDGE
    return layer, flags


def classify_polyline(tags) -> int | None:
    if tags.get("natural") == "coastline":
        return STYLE_COASTLINE

    rw = tags.get("railway")
    if rw in RAIL_TYPES:
        return STYLE_RAIL

    hw = tags.get("highway")
    if hw in MOTORWAY_TYPES:
        return STYLE_MOTORWAY
    if hw in PRIMARY_TYPES:
        return STYLE_PRIMARY
    if hw in STREET_TYPES:
        return STYLE_STREET
    if hw in FOOTWAY_TYPES:
        return STYLE_FOOTWAY

    return None


def classify_polygon(tags) -> int | None:
    if "building" in tags and tags["building"] != "no":
        return STYLE_BUILDING

    if tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or tags.get("landuse") == "reservoir":
        return STYLE_WATER

    if tags.get("leisure") in ("park", "nature_reserve", "garden") or tags.get("natural") == "beach":
        return STYLE_PARK

    return None


def load_locale_lookup(db_path: str | None) -> dict[tuple[int, int], int]:
    """Loads {(osm_type, osm_id): locales.id} so tiles can link back to SQLite."""
    if not db_path:
        return {}
    conn = sqlite3.connect(db_path)
    lookup = {
        (osm_type, osm_id): row_id
        for row_id, osm_type, osm_id in conn.execute("SELECT id, osm_type, osm_id FROM locales")
    }
    conn.close()
    return lookup


class TileBucketer(osmium.SimpleHandler):
    def __init__(self, locale_lookup: dict[tuple[int, int], int]):
        super().__init__()
        self.locale_lookup = locale_lookup
        # Key: (lod, tx, ty) -> list[TileFeature]
        self.tiles: dict[tuple[int, int, int], list[TileFeature]] = defaultdict(list)

    def _add_polyline(self, style_id: int, layer: int, flags: int, sql_id: int, pts: list[tuple[float, float]]):
        if len(pts) < 2:
            return

        for lod in STYLE_LODS[style_id]:
            cfg = LOD_CONFIG[lod]
            tile_size = cfg["size"]
            simp = simplify_dp(pts, cfg["tol"])
            if len(simp) < 2:
                continue

            xs = [p[0] for p in simp]
            ys = [p[1] for p in simp]
            min_tx = math.floor(min(xs) / tile_size)
            max_tx = math.floor(max(xs) / tile_size)
            min_ty = math.floor(min(ys) / tile_size)
            max_ty = math.floor(max(ys) / tile_size)

            margin = tile_size * 0.05  # 5% overhang prevents visible cracks at tile edges
            for tx in range(min_tx, max_tx + 1):
                ox = tx * tile_size
                for ty in range(min_ty, max_ty + 1):
                    oy = ty * tile_size
                    pieces = clip_polyline_to_box(
                        simp, ox - margin, oy - margin, ox + tile_size + margin, oy + tile_size + margin
                    )
                    for piece in pieces:
                        qverts = quantize_vertices(piece, ox, oy, tile_size)
                        if len(qverts) >= 2:
                            self.tiles[(lod, tx, ty)].append(
                                TileFeature(GEOM_POLYLINE, style_id, layer, flags, sql_id, qverts)
                            )

    def _add_polygon(self, style_id: int, layer: int, flags: int, sql_id: int, pts: list[tuple[float, float]]):
        if len(pts) < 3:
            return

        # Centroid determines which single tile owns this polygon
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        cx = (min(xs) + max(xs)) * 0.5
        cy = (min(ys) + max(ys)) * 0.5
        bbox_span = max(max(xs) - min(xs), max(ys) - min(ys))

        for lod in STYLE_LODS[style_id]:
            cfg = LOD_CONFIG[lod]
            tile_size = cfg["size"]

            # Skip tiny polygons that shrink below simplification tolerance at coarse LODs
            if bbox_span < cfg["tol"] * 1.5:
                continue

            simp = simplify_dp(pts, cfg["tol"])
            if len(simp) < 3:
                continue

            tx = math.floor(cx / tile_size)
            ty = math.floor(cy / tile_size)
            qverts = quantize_vertices(simp, tx * tile_size, ty * tile_size, tile_size)
            if len(qverts) >= 3:
                self.tiles[(lod, tx, ty)].append(
                    TileFeature(GEOM_POLYGON, style_id, layer, flags, sql_id, qverts)
                )

    def way(self, w):
        if not w.tags:
            return
        style_id = classify_polyline(w.tags)
        if style_id is None:
            return

        pts = [latlon_to_3857(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
        layer, flags = parse_layer_and_flags(w.tags)
        sql_id = self.locale_lookup.get((1, w.id), 0)
        self._add_polyline(style_id, layer, flags, sql_id, pts)

    def area(self, a):
        if not a.tags:
            return
        style_id = classify_polygon(a.tags)
        if style_id is None:
            return

        layer, flags = parse_layer_and_flags(a.tags)
        osm_type = 1 if a.from_way() else 2
        sql_id = self.locale_lookup.get((osm_type, a.orig_id()), 0)

        for ring in a.outer_rings():
            pts = [latlon_to_3857(nd.lat, nd.lon) for nd in ring if nd.location.valid()]
            self._add_polygon(style_id, layer, flags, sql_id, pts)


def build_tile_buckets(
    pbf_path: str, locales_db_path: str | None = None
) -> dict[tuple[int, int, int], list[TileFeature]]:
    """Phase 1: Streams .osm.pbf and buckets simplified, quantized features into LOD tiles."""
    lookup = load_locale_lookup(locales_db_path)
    print(f"Loaded {len(lookup):,} locale IDs for tile linking.")

    bucketer = TileBucketer(lookup)
    print(f"Bucketing geometry from {pbf_path}...")
    bucketer.apply_file(pbf_path, locations=True)
    return bucketer.tiles


def summarize_buckets(tiles: dict[tuple[int, int, int], list[TileFeature]]):
    """Prints per-LOD tile counts, feature counts, and estimated uncompressed sizes."""
    print("\nPhase 1 Bucket Summary:")
    print(f"{'LOD':<5} {'Tile Size':<10} {'Tiles':<8} {'Features':<12} {'Vertices':<12} {'Est. Raw MB':<12} {'Max Feats/Tile'}")
    print("-" * 76)

    for lod in sorted(LOD_CONFIG):
        lod_items = [(k, v) for k, v in tiles.items() if k[0] == lod]
        tile_count = len(lod_items)
        feat_count = sum(len(v) for _, v in lod_items)
        vert_count = sum(len(f.vertices) for _, v in lod_items for f in v)
        max_feats = max((len(v) for _, v in lod_items), default=0)

        # Header (8B/tile) + Feature header (10B/feat) + Vertices (4B/vert)
        raw_bytes = tile_count * 8 + feat_count * 10 + vert_count * 4
        size_label = f"{LOD_CONFIG[lod]['size'] / 1000:g}km"
        print(
            f"{lod:<5} {size_label:<10} {tile_count:<8,} {feat_count:<12,} "
            f"{vert_count:<12,} {raw_bytes / (1024 * 1024):<12.2f} {max_feats:,}"
        )



def pack_tile(lod: int, features: list[TileFeature]) -> bytes:
    """Packs a tile's features into the PB v1 binary format"""
    chunks = [struct.pack("<2sBBI", b"PB", 1, lod, len(features))]

    for f in features:
        verts = f.vertices[:65535]  # uint16 max safety guard
        chunks.append(
            struct.pack("<BBbBIH", f.geom_type, f.style_id, f.layer, f.flags, f.sql_id, len(verts))
        )
        # Flatten [(dx, dy), ...] into a single struct.pack call
        flat = [coord for pt in verts for coord in pt]
        chunks.append(struct.pack(f"<{len(flat)}h", *flat))

    return b"".join(chunks)


def write_tiles_to_db(tiles: dict[tuple[int, int, int], list[TileFeature]], db_path: str):
    """Phase 2: Serializes all tile buckets into a WITHOUT ROWID SQLite table."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA journal_mode = MEMORY;")

    conn.executescript(
        """
        DROP TABLE IF EXISTS tiles;
        CREATE TABLE tiles (
            lod   INTEGER NOT NULL,
            tx    INTEGER NOT NULL,
            ty    INTEGER NOT NULL,
            data  BLOB NOT NULL,
            PRIMARY KEY (lod, tx, ty)
        ) WITHOUT ROWID;
        """
    )

    total_compressed = 0
    batch = []

    for (lod, tx, ty), feats in tiles.items():
        blob = pack_tile(lod, feats)
        total_compressed += len(blob)
        batch.append((lod, tx, ty, blob))

        if len(batch) >= 2000:
            conn.executemany("INSERT INTO tiles (lod, tx, ty, data) VALUES (?, ?, ?, ?)", batch)
            batch.clear()

    if batch:
        conn.executemany("INSERT INTO tiles (lod, tx, ty, data) VALUES (?, ?, ?, ?)", batch)

    conn.commit()
    conn.execute("ANALYZE;")
    conn.close()
    print(f"\nSaved {len(tiles):,} tiles to {db_path} ({total_compressed / (1024 * 1024):.2f} MB compressed).")