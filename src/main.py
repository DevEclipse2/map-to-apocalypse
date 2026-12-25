from osm_inspector import get_all_keys


def main():
    pbf_file = "../ignorethis/hong-kong-261224.osm.pbf"  # Replace with your downloaded file

    print(f"Scanning {pbf_file}...")
    keys = get_all_keys(pbf_file)

    print(f"Found {len(keys)} unique keys.\n")
    print("Top 30 most common keys:")
    for key, count in keys.most_common(30):
        print(f"  {key:<25} {count:,}")

    # Dump the full list to a text file so you can browse/filter it easily
    with open("all_osm_keys.txt", "w", encoding="utf-8") as f:
        for key, count in keys.most_common():
            f.write(f"{key}\t{count}\n")

    print("\nSaved full list to all_osm_keys.txt")


if __name__ == "__main__":
    main()