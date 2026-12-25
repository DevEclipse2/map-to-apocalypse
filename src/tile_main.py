from pathlib import Path
from tile_builder import build_tile_buckets, summarize_buckets, write_tiles_to_db

def main():
    base_dir = Path(__file__).resolve().parent
    pbf_file = base_dir / "ignorethis" / "hong-kong-261224.osm.pbf"
    locales_db = base_dir / "ignorethis" / "hong_kong_locales.db"
    map_db = base_dir / "ignorethis" / "hong_kong_locales.db"
    db_arg = str(locales_db) if locales_db.exists() else None
    tiles = build_tile_buckets(str(pbf_file), db_arg)
    summarize_buckets(tiles)

    # Inspect the densest LOD 2 (1km) tile to verify quantization & SQL links
    lod2_tiles = [(k, v) for k, v in tiles.items() if k[0] == 2]
    if lod2_tiles:
        densest_key, densest_feats = max(lod2_tiles, key=lambda item: len(item[1]))
        linked = sum(1 for f in densest_feats if f.sql_id != 0)
        print(f"\nDensest 1km tile: {densest_key} -> {len(densest_feats):,} features ({linked} linked to locales.db)")

    #write tiles to database
    write_tiles_to_db(tiles, str(map_db))


if __name__ == "__main__":
    main()