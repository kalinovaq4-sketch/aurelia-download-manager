from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from download_manager.usage_stats import UsageStore


class UsageStoreConcurrencyTests(unittest.TestCase):
    def test_concurrent_download_counters_do_not_lose_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stores = [UsageStore(Path(directory) / "usage.sqlite3") for _ in range(8)]

            def add(index: int) -> None:
                stores[index % len(stores)].add_downloaded(7)

            with ThreadPoolExecutor(max_workers=16) as executor:
                list(executor.map(add, range(120)))

            today, all_time = stores[0].totals()

        self.assertEqual(today, 840)
        self.assertEqual(all_time, 840)


if __name__ == "__main__":
    unittest.main()
