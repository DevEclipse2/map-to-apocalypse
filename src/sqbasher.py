import json
import math
import re
import sqlite3
import osmium

from osm_whitelist import FALLOUT_FLAVOR

# Category bitmasks
CAT_TRANSIT = 1 << 0   # 1: MTR, bus, ferry, tram
CAT_POI     = 1 << 1   # 2: Shops, hospitals, amenities, parks
CAT_FLAVOR  = 1 << 2   # 4: Bunkers, military, hazmat, ruins, etc.
CAT_PLACE   = 1 << 3   # 8: Districts, islands, peaks, named landmarks

R_EARTH = 6378137.0
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]+")

# 1. Fixed Pip-Boy icon buckets: bucket_name -> (category_bitmask, base_importance)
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

# 2. Map raw OSM tags (preferring "key=value" to prevent collisions) -> bucket_name
TAG_TO_BUCKET = {
    # Places
    "aeroway=aerodrome": "airport",
    "place=city": "district", "place=suburb": "district",
    "place=district": "district", "place=island": "district",
    "boundary=administrative": "district",
    "place=town": "town", "place=village": "town", "place=quarter": "town",
    "natural=peak": "peak",
    "leisure=park": "park", "leisure=nature_reserve": "park", "natural=beach": "park",

    # Transit (strict key=value so power=station / fire_station never collide)
    "railway=station": "mtr",
    "building=train_station": "mtr", "railway=light_rail": "mtr",
    "railway=subway_entrance": "mtr_exit",
    "amenity=ferry_terminal": "ferry", "man_made=pier": "ferry", "amenity=cruise_terminal": "ferry",
    "amenity=bus_station": "bus_hub",
    "railway=tram_stop": "tram",

    # POIs
    "amenity=hospital": "medical", "amenity=clinic": "medical",
    "amenity=pharmacy": "medical", "amenity=doctors": "medical",
    "amenity=police": "civic", "amenity=fire_station": "civic",
    "amenity=university": "civic", "amenity=library": "civic",
    "shop=mall": "mall", "shop=department_store": "mall", "amenity=marketplace": "mall",
    "shop=supermarket": "supply", "shop=convenience": "supply",
    "shop=hardware": "supply", "amenity=fuel": "supply",
    "amenity=restaurant": "food", "amenity=cafe": "food", "amenity=fast_food": "food",
    "amenity=bar": "food", "amenity=pub": "food", "shop=bakery": "food",
    "tourism=museum": "landmark", "tourism=attraction": "landmark",
    "tourism=viewpoint": "landmark", "historic=monument": "landmark",
    "amenity=place_of_worship": "landmark", "tourism=theme_park": "landmark",
    "amenity=toilets": "restroom",

    # Fallout Flavor
    "military=bunker": "bunker", "bunker_type=pillbox": "bunker",
    "bunker_type=tunnel": "bunker", "bunker_type=observation_post": "bunker",
    "military=barracks": "military", "military=base": "military",
    "military=checkpoint": "military", "military=range": "military", "historic=fort": "military",
    "hazard=nuclear": "hazard", "hazard=explosives": "hazard",
    "hazard=contamination": "hazard", "monitoring=radiation": "hazard",
    "historic=ruins": "ruins", "historic=wreck": "ruins", "ruins=yes": "ruins",
    "telecom=exchange": "comms", "telecom=data_center": "comms", "radar=coast": "comms",
}

NAME_SUFFIXES = {
    "mtr": "Station",
    "mtr_exit": "Exit",
    "ferry": "Ferry Terminal",
    "bus_hub": "Bus Terminus",
    "peak": "Peak",
}


def latlon_to_3857(lat: float, lon: float) -> tuple[int, int]:
    """Converts WGS84 lat/lon to EPSG:3857 integer meters."""
    lat = max(min(lat, 85.05112878), -85.05112878)
    x = int(math.radians(lon) * R_EARTH)
    y = int(math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) * R_EARTH)
    return x, y


def clean_en(text: str | None) -> str | None:
    """Strips CJK characters and leftover separators/whitespace."""
    if not text:
        return None
    cleaned = CJK_RE.sub("", text).strip(" ;,-/()")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned or None


def extract_name(tags) -> tuple[str | None, str | None]:
    name = tags.get("name:en") or clean_en(tags.get("name"))
    alt = tags.get("alt_name:en") or clean_en(tags.get("alt_name")) or tags.get("ref")
    return name, alt


def format_display_name(name: str, subcat: str) -> str:
    suffix = NAME_SUFFIXES.get(subcat)
    if suffix and not name.lower().endswith(suffix.lower()):
        return f"{name} {suffix}"
    return name


def classify_tags(tags) -> tuple[int, str, int, str | None]:
    """Maps raw OSM tags into a fixed Pip-Boy bucket.
    Returns (bitmask, bucket, base_importance, raw_type).
    """
    mask = 0
    best_bucket = None
    best_imp = 0
    best_raw = None

    for t in tags:
        k, v = t.k, t.v
        if v.lower() in ("no", "false", "0"):
            continue

        val = re.split(r"[;,]", v)[0].strip().lower()
        
        if k == "public_transport" and val == "station":
            if tags.get("railway") or tags.get("subway") == "yes" or tags.get("train") == "yes":
                bucket = "mtr"
            elif tags.get("bus") == "yes" or tags.get("amenity") == "bus_station":
                bucket = "bus_hub"
            else:
                continue
        else:
            bucket = TAG_TO_BUCKET.get(f"{k}={val}")

        if not bucket:
            continue

        cat_bit, imp = BUCKET_CONFIG[bucket]
        mask |= cat_bit
        if imp > best_imp:
            best_imp = imp
            best_bucket = bucket
            best_raw = k if val == "yes" else val

    if not best_bucket:
        return 0, "unknown", 0, None

    return mask, best_bucket, best_imp, best_raw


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
            return

        category, subcat, importance, raw_type = classify_tags(tags)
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

        # Logarithmic bounding-box tiebreaker (0 to +25)
        if size_m2 > 100:
            size_bonus = min(25, int(math.log10(size_m2 / 100) * 6))
            importance = min(255, importance + size_bonus)

        avg_lat = sum(c[0] for c in coords) / len(coords)
        avg_lon = sum(c[1] for c in coords) / len(coords)
        lat_e7 = int(avg_lat * 1e7)
        lon_e7 = int(avg_lon * 1e7)

        # Store raw_type + clean English metadata in extra_tags
        extra = {}
        if raw_type:
            extra["raw_type"] = raw_type

        for key in ("building:levels", "ele", "layer", "operator", "network"):
            val = tags.get(f"{key}:en") or clean_en(tags.get(key))
            if val:
                extra[key] = val

        for t in tags:
            if t.k in FALLOUT_FLAVOR and t.v.lower() not in ("no", "false", "0"):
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
        osm_type = 1 if a.from_way() else 2
        self._process(osm_type, a.orig_id(), a.tags, coords)


def init_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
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
    builder.apply_file(pbf_path, locations=True)
    builder._flush()

    conn.execute("ANALYZE;")
    conn.close()
    print(f"Done! Inserted {builder.total_inserted:,} locales.")