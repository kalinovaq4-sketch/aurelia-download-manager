from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from download_manager.capture_registry import CaptureRegistry, parse_start_time


class CaptureRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.registry = CaptureRegistry(Path(self.directory.name) / "capture.sqlite")

    def test_activation_watermark_rejects_older_events(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000)
        accepted, _ = self.registry.claim_event(
            "https://example.com/new.zip",
            browser_download_id="42",
            start_time="2026-11-22T12:00:00Z",
            state="in_progress",
        )
        rejected, _ = self.registry.claim_event(
            "https://example.com/old.zip",
            browser_download_id="41",
            start_time="2025-11-22T12:00:00Z",
            state="in_progress",
        )
        self.assertTrue(accepted)
        self.assertFalse(rejected)

    def test_activation_watermark_preserves_subsecond_boundary(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000.8)
        accepted, reason = self.registry.claim_event(
            "https://example.com/started-earlier.zip",
            browser_download_id="same-second-old",
            start_time=1_767_000_000.2,
            state="in_progress",
        )
        self.assertFalse(accepted)
        self.assertEqual(reason, "before_watermark")

    def test_activation_watermark_rejects_an_equal_timestamp(self) -> None:
        watermark = 1_767_000_000.5
        self.registry.set_capture_enabled(True, watermark)
        accepted, reason = self.registry.claim_event(
            "https://example.com/simultaneous.zip",
            browser_download_id="same-time",
            start_time=watermark,
            state="in_progress",
        )
        self.assertFalse(accepted)
        self.assertEqual(reason, "before_watermark")

    def test_invalid_enabled_watermark_is_replaced_with_current_time(self) -> None:
        watermark = self.registry.set_capture_enabled(True, 0)
        self.assertGreater(watermark, 0)
        self.assertEqual(self.registry.get_capture_state(), (True, watermark))

    def test_browser_event_without_start_time_is_not_claimed(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000)
        accepted, reason = self.registry.claim_event(
            "https://example.com/unknown-start.zip",
            browser_download_id="missing-start",
            state="in_progress",
        )
        self.assertFalse(accepted)
        self.assertEqual(reason, "invalid_start_time")

    def test_completed_events_are_never_claimed(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000)
        accepted, _ = self.registry.claim_event(
            "https://example.com/history.zip",
            browser_download_id="43",
            start_time="2026-11-22T12:00:00Z",
            state="complete",
        )
        self.assertFalse(accepted)

    def test_duplicate_fingerprint_is_permanent_across_instances(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000)
        first, fingerprint = self.registry.claim_event(
            "https://example.com/a.zip",
            browser_download_id="44",
            start_time="2026-11-22T12:00:00Z",
            state="in_progress",
        )
        reopened = CaptureRegistry(Path(self.directory.name) / "capture.sqlite")
        second, second_fingerprint = reopened.claim_event(
            "https://example.com/a.zip",
            browser_download_id="44",
            start_time="2026-11-22T12:00:00Z",
            state="in_progress",
        )
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(fingerprint, second_fingerprint)

    def test_simultaneous_claims_have_exactly_one_winner(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000)

        def claim(_index: int) -> bool:
            accepted, _fingerprint = self.registry.claim_event(
                "https://example.com/concurrent.zip",
                browser_download_id="concurrent-id",
                start_time="2026-11-22T12:00:00Z",
                state="in_progress",
            )
            return accepted

        with ThreadPoolExecutor(max_workers=12) as executor:
            results = list(executor.map(claim, range(40)))
        self.assertEqual(sum(results), 1)

    def test_disable_does_not_remove_history(self) -> None:
        self.registry.set_capture_enabled(True, 1_767_000_000)
        accepted, fingerprint = self.registry.claim_event(
            "https://example.com/a.zip",
            browser_download_id="45",
            start_time="2026-11-22T12:00:00Z",
            state="in_progress",
        )
        self.registry.set_capture_enabled(False)
        self.assertTrue(accepted)
        self.assertTrue(self.registry.has_fingerprint(fingerprint))

    def test_eula_acceptance_persists_across_registry_instances(self) -> None:
        self.assertFalse(self.registry.is_eula_accepted())
        self.registry.accept_eula("1.0")
        reopened = CaptureRegistry(Path(self.directory.name) / "capture.sqlite")
        self.assertTrue(reopened.is_eula_accepted())

    def test_start_time_accepts_chrome_iso_and_epoch_values(self) -> None:
        self.assertGreater(parse_start_time("2026-11-22T12:00:00Z"), 1_767_000_000)
        self.assertEqual(parse_start_time(1763769600000), 1763769600)
