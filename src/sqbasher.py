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
PLACE_KEYS = {"place", "natural", "aeroway", "boundary"}


def latlon_to_3857(lat: float, lon: float) -> tuple[int, int]:
    """Converts WGS84 lat/lon to EPSG:3857 integer meters."""
    lat = max(min(lat, 85.05112878), -85.05112878)
    x = int(math.radians(lon) * R_EARTH)
    y = int(math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) * R_EARTH)
    return x, y

# Keys that describe metadata, NOT what the place actually is
METADATA_KEYS = {"operator", "operator:en", "network", "network:en", "ref", "route_ref", "layer", "ele", "building:levels"}
# Keys or key-prefixes to completely ignore when classifying

IGNORE_KEY_PREFIXES = (
    "voltage",
    "ref",
    "junction:ref",
    "plant:output",
    "generator:output",
    "power:cable",
    "power:line",
    #"power:tower", these are ok
    "shelter",
)

# Values that should never become a subcategory
JUNK_VALUES = {
    "yes", "no", "true", "false", "0", "1", "none", "unknown",
    "left", "right", "both", "up", "down", "separate", "private",
    "stop_position", "platform", "platforms", "side", "main", "minor",
}

SUBCAT_BUCKETS = {
    # Medical
    "hospital": "medical", "clinic": "medical", "pharmacy": "medical", "doctors": "medical",
    # Food / Supply
    "restaurant": "food", "cafe": "food", "fast_food": "food", "supermarket": "supply", "convenience": "supply",
    # Transit
    "station": "mtr", "train_station": "mtr", "subway_entrance": "mtr_exit",
    "ferry_terminal": "ferry", "bus_station": "bus_hub",
    # Fallout Flavor
    "bunker": "bunker", "pillbox": "bunker", "ruins": "ruins", "fort": "military",
    "barracks": "military", "nuclear": "hazard", "radiation": "hazard",
}


# 1. Your fixed Pip-Boy icon buckets: bucket_name -> (category_bitmask, importance)
BUCKET_CONFIG = {
    # Places / Geography
    "airport":     (CAT_PLACE,   220),
    "district":    (CAT_PLACE,   200),
    "town":        (CAT_PLACE,   185),
    "peak":        (CAT_PLACE,   110),
    "park":        (CAT_PLACE,    70),
    # Fast Travel / Transit
    "mtr":         (CAT_TRANSIT, 160),
    "mtr_exit":    (CAT_TRANSIT, 100),
    "ferry":       (CAT_TRANSIT, 150),
    "bus_hub":     (CAT_TRANSIT, 130),
    "tram":        (CAT_TRANSIT,  95),
    # POIs / Supplies
    "medical":     (CAT_POI,     135),
    "civic":       (CAT_POI,     125),
    "mall":        (CAT_POI,     120),
    "supply":      (CAT_POI,      65),
    "food":        (CAT_POI,      55),
    "landmark":    (CAT_POI,     100),
    "restroom":    (CAT_POI,      25),
    # Fallout Flavor
    "bunker":      (CAT_FLAVOR,  140),
    "military":    (CAT_FLAVOR,  130),
    "hazard":      (CAT_FLAVOR,  145),
    "ruins":       (CAT_FLAVOR,  115),
    "comms":       (CAT_FLAVOR,   95),
}

# 2. Map raw OSM tags ("key=value" or just "value") -> bucket_name
TAG_TO_BUCKET = {
    # Places
    "aeroway=aerodrome": "airport",
    "city": "district", "suburb": "district", "district": "district", "island": "district",
    "boundary=administrative": "district",
    "town": "town", "village": "town", "quarter": "town",
    "natural=peak": "peak",
    "park": "park", "nature_reserve": "park", "beach": "park",

    # Transit
    "station": "mtr", "train_station": "mtr", "light_rail": "mtr",
    "subway_entrance": "mtr_exit",
    "ferry_terminal": "ferry", "ferry": "ferry", "cruise_terminal": "ferry",
    "bus_station": "bus_hub",
    "tram_stop": "tram",

    # POIs
    "hospital": "medical", "clinic": "medical", "pharmacy": "medical", "doctors": "medical",
    "police": "civic", "fire_station": "civic", "university": "civic", "library": "civic",
    "mall": "mall", "department_store": "mall", "marketplace": "mall",
    "supermarket": "supply", "convenience": "supply", "hardware": "supply", "fuel": "supply",
    "restaurant": "food", "cafe": "food", "fast_food": "food", "bar": "food", "pub": "food", "bakery": "food",
    "museum": "landmark", "attraction": "landmark", "viewpoint": "landmark",
    "monument": "landmark", "place_of_worship": "landmark", "theme_park": "landmark",
    "toilets": "restroom",

    # Fallout Flavor
    "military=bunker": "bunker", "bunker_type=pillbox": "bunker",
    "bunker_type=tunnel": "bunker", "bunker_type=observation_post": "bunker",
    "military=barracks": "military", "military=base": "military",
    "military=checkpoint": "military", "military=range": "military", "fort": "military",
    "hazard=nuclear": "hazard", "hazard=explosives": "hazard",
    "hazard=contamination": "hazard", "monitoring=radiation": "hazard",
    "ruins": "ruins", "wreck": "ruins", "abandoned": "ruins",
    "telecom=exchange": "comms", "telecom=data_center": "comms", "radar=coast": "comms",
}

# Matches highway/bus/bridge ref codes like CA07, H127, NF316, 2A, 3989A, W, E
REF_CODE_RE = re.compile(r"^[A-Z]{0,3}\d+[A-Z]?$|^[NESW]$")


def is_ignored_key(k: str) -> bool:
    if k in METADATA_KEYS or k.endswith(":ref") or k.endswith(":lanes"):
        return True
    return k.startswith(IGNORE_KEY_PREFIXES)


def sanitize_subcat(k: str, v: str) -> str | None:
    """Cleans a tag value into a single valid subcategory, or returns None if junk."""
    if "|" in v:  # Reject lane strings like "yes|no" or "no|yes|no"
        return None

    # Take only the first item from semicolon/comma lists (e.g. "pharmacy;doctors" -> "pharmacy")
    first = re.split(r"[;,]", v)[0].strip()
    cleaned = clean_en(first)
    if not cleaned:
        return None

    low = cleaned.lower()
    if low in JUNK_VALUES or REF_CODE_RE.match(cleaned):
        return None

    return low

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

NAME_SUFFIXES = {
    "mtr": "Station",
    "mtr_exit": "Exit",
    "ferry": "Ferry Terminal",
    "bus_hub": "Bus Terminus",
    "peak": "Peak",
}


def classify_tags(tags) -> tuple[int, str, int]:
    """Maps raw OSM tags into a fixed Pip-Boy bucket. Returns (bitmask, bucket, importance)."""
    mask = 0
    best_bucket = None
    best_imp = 0

    for t in tags:
        k, v = t.k, t.v
        if v.lower() in ("no", "false", "0"):
            continue

        # Take the first item if semicolon/comma separated (e.g. "pharmacy;doctors" -> "pharmacy")
        val = re.split(r"[;,]", v)[0].strip().lower()

        bucket = TAG_TO_BUCKET.get(f"{k}={val}") or TAG_TO_BUCKET.get(val)
        if not bucket:
            continue

        cat_bit, imp = BUCKET_CONFIG[bucket]
        mask |= cat_bit
        if imp > best_imp:
            best_imp = imp
            best_bucket = bucket

    if not best_bucket:
        return 0, "unknown", 0

    return mask, best_bucket, best_imp



NAME_SUFFIXES = {
    "train_station": "Station",
    "station": "Station",
    "subway_entrance": "Exit",
    "ferry_terminal": "Ferry Terminal",
    "bus_stop": "Bus Stop",
    "bus_station": "Bus Terminus",
    "tram_stop": "Tram Stop",
    "peak": "Peak",
}

def way(self, w):
        # Skip closed ways here—area() handles all closed ways & multipolygon relations
        if not w.tags or w.is_closed():
            return
        coords = [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
        self._process(1, w.id, w.tags, coords)

def area(self, a):
    if not a.tags:
        return
    coords = [
        (nd.lat, nd.lon)
        for ring in a.outer_rings()
        for nd in ring
        if nd.location.valid()
    ]
    # osm_type: 1 = way, 2 = relation
    osm_type = 1 if a.from_way() else 2
    self._process(osm_type, a.orig_id(), a.tags, coords)


def format_display_name(name: str, subcat: str) -> str:
    suffix = NAME_SUFFIXES.get(subcat)
    if suffix and not name.lower().endswith(suffix.lower()):
        return f"{name} {suffix}"
    return name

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
        
        name = format_display_name(name, subcat)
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