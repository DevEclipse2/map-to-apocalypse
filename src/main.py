from osm_inspector import get_all_keys
import sqlite3
from pathlib import Path
from sqbasher import build_locales_db


def audit_subcategories(db_path: str, out_path: str = "subcategories_audit.txt"):
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        """
        SELECT subcategory, COUNT(*) AS cnt, MIN(name) AS sample_name
        FROM locales
        GROUP BY subcategory
        ORDER BY cnt DESC
        """
    ).fetchall()
    conn.close()

    print(f"Found {len(rows)} unique subcategories.\nTop 30:")
    for subcat, cnt, sample in rows[:30]:
        print(f"  {subcat:<25} {cnt:<8,} (e.g., {sample})")

    with open(out_path, "w", encoding="utf-8") as f:
        for subcat, cnt, sample in rows:
            f.write(f"{subcat}\t{cnt}\t{sample}\n")

    print(f"\nSaved full list to {out_path}")

def main():

    base_dir = Path(__file__).resolve().parent
    pbf_file = base_dir / "ignorethis" / "hong-kong-261224.osm.pbf"
    db_file = base_dir / "ignorethis" / "hong_kong_locales.db"
    subcat_audit = base_dir / "ignorethis" / "subcategories_audit.txt"
    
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


    build_locales_db(str(pbf_file), str(db_file))

    # Quick sanity check: show top 15 highest-importance locales
    conn = sqlite3.connect(str(db_file))
    print("\nTop 15 locales by importance:")
    for row in conn.execute(
        "SELECT name, subcategory, category, importance, size_m2 FROM locales ORDER BY importance DESC LIMIT 15"
    ):
        print(f"  {row[0]:<35} {row[1]:<18} cat={row[2]:<2} imp={row[3]:<3} area={row[4]:,}m²")
    conn.close()
    audit_subcategories(str(db_file),str(subcat_audit))

if __name__ == "__main__":
    main()