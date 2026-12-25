import json
import math
import re
import sqlite3
import osmium

from osm_whitelist import (
    TRANSIT_FAST_TRAVEL,
    POIS_LOCALES,
    FALLOUT_FLAVOR,
)

# Category bitmasks
CAT_TRANSIT = 1 << 0   # 1: MTR, bus, ferry, tram
CAT_POI     = 1 << 1   # 2: Shops, hospitals, amenities, parks
CAT_FLAVOR  = 1 << 2   # 4: Bunkers, military, hazmat, ruins, etc.
CAT_PLACE   = 1 << 3   # 8: Districts, islands, peaks, named landmarks

R_EARTH = 6378137.0
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]+")

# Keys that qualify an object as a "place/landmark" even if not a POI/Transit
PLACE_KEYS = {"place", "natural", "aeroway", "building"}


def latlon_to_3857(lat: float, lon: float) -> tuple[int, int]:
    """Converts WGS84 lat/lon to EPSG:3857 integer meters."""
    lat = max(min(lat, 85.05112878), -85.05112878)
    x = int(math.radians(lon) * R_EARTH)
    y = int(math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) * R_EARTH)
    return x, y

# Keys that describe metadata, NOT what the place actually is
METADATA_KEYS = {"operator", "operator:en", "network", "network:en", "ref", "route_ref", "layer", "ele", "building:levels"}

def clean_en(text: str | None) -> str | None:
    """Strips CJK characters and leftover separators/whitespace."""
    if not text:
        return None
    cleaned = CJK_RE.sub("", text).strip(" ;,-/()")
    # Collapse double spaces left behind after stripping
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned or None


def extract_name(tags) -> tuple[str | None, str | None]:
    name = tags.get("name:en") or clean_en(tags.get("name"))
    alt = tags.get("alt_name:en") or clean_en(tags.get("alt_name")) or tags.get("ref")
    return name, alt


def classify_tags(tags) -> tuple[int, str, int]:
    """Returns (category_bitmask, best_subcategory, importance)."""
    mask = 0
    best_subcat = "unknown"
    best_imp = 0

    def update(imp: int, k: str, v: str):
        nonlocal best_imp, best_subcat
        # Turn generic "=yes" into the key name (e.g. building=yes -> "building")
        label = k if v in ("yes", "true", "1") else v
        label = clean_en(label) or k
        if imp > best_imp:
            best_imp = imp
            best_subcat = label

    for t in tags:
        k, v = t.k, t.v
        if k in METADATA_KEYS:
            continue  # Never let operator/network/ref become the subcategory

        if k in PLACE_KEYS:
            mask |= CAT_PLACE
            if k == "aeroway" and v == "aerodrome":
                update(220, k, "airport")
            elif k == "place" and v in ("city", "town", "suburb", "district", "island"):
                update(200, k, v)
            elif k == "natural" and v == "peak":
                update(110, k, v)
            else:
                update(15, k, v)

        elif k in TRANSIT_FAST_TRAVEL:
            mask |= CAT_TRANSIT
            if v in ("station", "subway_entrance", "ferry_terminal"):
                update(150, k, v)
            else:
                update(80, k, v)

        elif k in POIS_LOCALES:
            mask |= CAT_POI
            if v in ("hospital", "police", "fire_station", "mall", "university"):
                update(130, k, v)
            elif v in ("toilets", "bench", "waste_basket"):
                update(20, k, v)
            else:
                update(50, k, v)

        elif k in FALLOUT_FLAVOR:
            mask |= CAT_FLAVOR
            update(90, k, f"{k}:{v}" if v != "yes" else k)

    # Boost tall buildings slightly
    if "building:levels" in tags:
        try:
            levels = int(float(tags["building:levels"]))
            best_imp = min(255, best_imp + min(levels, 60))
        except ValueError:
            pass

    return mask, best_subcat, best_imp

class LocaleBuilder(osmium.SimpleHandler):
    def __init__(self, conn: sqlite3.Connection, batch_size: int = 5000):
        super().__init__()
        self.conn = conn
        self.cur = conn.cursor()
        self.batch_size = batch_size
        self.batch = []
        self.total_inserted = 0

    def _flush(self):
        if not self.batch:
            return
        for row in self.batch:
            self.cur.execute(
                """
                INSERT INTO locales (
                    osm_type, osm_id, name, alt_name, category, subcategory,
                    importance, size_m2, lat_e7, lon_e7,
                    x, y, min_x, max_x, min_y, max_y, extra_tags
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
            row_id = self.cur.lastrowid
            # row[12:16] = (min_x, max_x, min_y, max_y)
            self.cur.execute(
                "INSERT INTO locales_rtree (id, min_x, max_x, min_y, max_y) VALUES (?, ?, ?, ?, ?)",
                (row_id, row[12], row[13], row[14], row[15]),
            )
        self.conn.commit()
        self.total_inserted += len(self.batch)
        self.batch.clear()

    def _process(self, osm_type: int, osm_id: int, tags, coords: list[tuple[float, float]]):
        if not coords:
            return

        name, alt_name = extract_name(tags)
        if not name:
            return  # Skip unnamed geometry (roads/buildings without names belong in tile blobs, not locales)

        category, subcat, importance = classify_tags(tags)
        if category == 0:
            return

        # Compute centroid and bounding box in EPSG:3857
        xs, ys = [], []
        for lat, lon in coords:
            px, py = latlon_to_3857(lat, lon)
            xs.append(px)
            ys.append(py)

        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        cx = (min_x + max_x) // 2
        cy = (min_y + max_y) // 2
        size_m2 = (max_x - min_x) * (max_y - min_y)

        # Centroid lat/lon in e7 microdegrees
        avg_lat = sum(c[0] for c in coords) / len(coords)
        avg_lon = sum(c[1] for c in coords) / len(coords)
        lat_e7 = int(avg_lat * 1e7)
        lon_e7 = int(avg_lon * 1e7)

        # Keep any extra non-zh flavor/useful metadata
        extra = {}
        for key in ("building:levels", "ele", "layer", "operator", "network"):
            # Prefer English variant if it exists (e.g. operator:en)
            val = tags.get(f"{key}:en") or clean_en(tags.get(key))
            if val:
                extra[key] = val

        for t in tags:
            if t.k in FALLOUT_FLAVOR:
                val = clean_en(t.v)
                if val:
                    extra[t.k] = val

        extra_json = json.dumps(extra, ensure_ascii=True) if extra else None

        self.batch.append((
            osm_type, osm_id, name, alt_name, category, subcat,
            importance, size_m2, lat_e7, lon_e7,
            cx, cy, min_x, max_x, min_y, max_y, extra_json,
        ))

        if len(self.batch) >= self.batch_size:
            self._flush()

    def node(self, n):
        if not n.tags or not n.location.valid():
            return
        self._process(0, n.id, n.tags, [(n.location.lat, n.location.lon)])

    def way(self, w):
        if not w.tags:
            return
        coords = [(nd.location.lat, nd.location.lon) for nd in w.nodes if nd.location.valid()]
        self._process(1, w.id, w.tags, coords)


def init_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    # Speed up bulk loading on PC
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA journal_mode = MEMORY;")

    conn.executescript(
        """
        DROP TABLE IF EXISTS locales;
        DROP TABLE IF EXISTS locales_rtree;

        CREATE TABLE locales (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            osm_type    INTEGER NOT NULL,
            osm_id      INTEGER NOT NULL,
            name        TEXT NOT NULL,
            alt_name    TEXT,
            category    INTEGER NOT NULL,
            subcategory TEXT NOT NULL,
            importance  INTEGER DEFAULT 0,
            size_m2     INTEGER DEFAULT 0,
            lat_e7      INTEGER NOT NULL,
            lon_e7      INTEGER NOT NULL,
            x           INTEGER NOT NULL,
            y           INTEGER NOT NULL,
            min_x       INTEGER NOT NULL,
            max_x       INTEGER NOT NULL,
            min_y       INTEGER NOT NULL,
            max_y       INTEGER NOT NULL,
            extra_tags  TEXT
        );

        CREATE VIRTUAL TABLE locales_rtree USING rtree(
            id,
            min_x, max_x,
            min_y, max_y
        );

        CREATE INDEX idx_locales_cat_imp ON locales(category, importance DESC);
        """
    )
    return conn


def build_locales_db(pbf_path: str, db_path: str):
    conn = init_db(db_path)
    builder = LocaleBuilder(conn)

    print(f"Building {db_path} from {pbf_path}...")
    # locations=True caches node coords so ways can compute bounding boxes
    builder.apply_file(pbf_path, locations=True)
    builder._flush()

    # Optimize DB for read-only SD card performance on Pi Zero 2 W
    conn.execute("ANALYZE;")
    conn.close()
    print(f"Done! Inserted {builder.total_inserted:,} locales.")