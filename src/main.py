from osm_inspector import get_all_keys
import sqlite3
from pathlib import Path
from sqbasher import build_locales_db


def main():

    base_dir = Path(__file__).resolve().parent
    pbf_file = base_dir / "ignorethis" / "hong-kong-261224.osm.pbf"

    print(f"Scanning {pbf_file}...")
    keys, unique_count = get_all_keys(str(pbf_file))
    print(f"Found {unique_count} unique non-zh keys.\n")

    print("Top 300 most common keys that are not chinese:")
    for key, count in keys.most_common(300):
        print(f"  {key:<25} {count:,}")

    # Dump the full list to a text file so you can browse/filter it easily
    with open("all_osm_keys.txt", "w", encoding="utf-8") as f:
        for key, count in keys.most_common():
            f.write(f"{key}\t{count}\n")

    print("\nSaved full list to all_osm_keys.txt")

    base_dir = Path(__file__).resolve().parent
    db_file = base_dir / "ignorethis" / "hong_kong_locales.db"

    build_locales_db(str(pbf_file), str(db_file))

    # Quick sanity check: show top 15 highest-importance locales
    conn = sqlite3.connect(str(db_file))
    print("\nTop 15 locales by importance:")
    for row in conn.execute(
        "SELECT name, subcategory, category, importance, size_m2 FROM locales ORDER BY importance DESC LIMIT 15"
    ):
        print(f"  {row[0]:<35} {row[1]:<18} cat={row[2]:<2} imp={row[3]:<3} area={row[4]:,}m²")
    conn.close()


if __name__ == "__main__":
    main()