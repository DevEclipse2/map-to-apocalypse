from collections import Counter
import osmium


class KeyScanner(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.key_counts = Counter()

    def _record_tags(self, obj):
        for tag in obj.tags:
            self.key_counts[tag.k] += 1

    def node(self, n):
        self._record_tags(n)

    def way(self, w):
        self._record_tags(w)

    def relation(self, r):
        self._record_tags(r)


def get_all_keys(pbf_path: str) -> Counter:
    """Streams an .osm.pbf file and returns a Counter of {key: occurrence_count}."""
    scanner = KeyScanner()
    scanner.apply_file(pbf_path)
    return scanner.key_counts