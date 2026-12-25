from collections import Counter
import osmium


class KeyScanner(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.key_counts = Counter()

    def _record_tags(self, obj):
        for tag in obj.tags:
            if "zh-" in tag.k or ":zh" in tag.k or tag.k == "zh":
                continue
            self.key_counts[tag.k] += 1

    def node(self, n):
        self._record_tags(n)

    def way(self, w):
        self._record_tags(w)

    def relation(self, r):
        self._record_tags(r)


def get_all_keys(pbf_path: str) -> tuple[Counter, int]:
    """Streams an .osm.pbf file, ignores zh/zh- keys, and returns (key_counts, unique_count)."""
    scanner = KeyScanner()
    scanner.apply_file(pbf_path)
    return scanner.key_counts, len(scanner.key_counts)