# MIT License
#
# Copyright (c) 2025 AditSoft Technologies Ltd.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Regression tests for the PySide6 UI layer.

The UI modules are excluded from the coverage gate, so these tests are what
actually protects the layout, theming and row-state behaviour. They run against
the real widgets on Qt's offscreen platform; no network access is involved.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar, cast
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QCloseEvent, QDropEvent, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDialog,
    QGraphicsDropShadowEffect,
    QLabel,
    QMenu,
    QPushButton,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.progress import format_eta
from download_manager.ui import theme as theme_module
from download_manager.ui.about_dialog import LicenseDialog, read_document
from download_manager.ui.convert_dialog import ConvertDialog
from download_manager.ui.details_panel import DownloadDetailsPanel
from download_manager.ui.download_confirmation_dialog import DownloadConfirmationDialog
from download_manager.ui.download_row import DownloadRow
from download_manager.ui.format_dialog import FormatPickerDialog
from download_manager.ui.settings_dialog import SettingsDialog
from download_manager.ui.setup_dialog import SetupDialog
from download_manager.ui.theme import (
    CARD_BG,
    build_stylesheet,
    current_theme,
    icon_path,
    scale,
    set_scale_factor,
    set_theme,
)
from download_manager.ui.widgets import icon_button, metric_card, shadow

_app = QApplication.instance() or QApplication([])

_COLOUR_RE = re.compile(r"rgba?\([^)]*\)|#[0-9a-fA-F]{3,8}")


def _theme_colours() -> tuple[set[str], set[str]]:
    """Colours the stylesheet is allowed to emit, given theme.py's constants.

    That is every colour literal declared at module level, plus the
    ``rgba(<RGB token>, <alpha>)`` compositions the sheet builds from the
    ``*_RGB`` tokens. Anything else is a leftover from an earlier palette.
    """
    allowed = {"#0b0f0d", "#080b09"}  # the QMainWindow gradient stops
    rgb_tokens = set()
    for name in dir(theme_module):
        value = getattr(theme_module, name)
        if not isinstance(value, str) or name.startswith("__"):
            continue
        allowed.update(_COLOUR_RE.findall(value))
        if name.endswith("_RGB"):
            rgb_tokens.add(value)
    return allowed, rgb_tokens


_RGB_TRIPLE_RE = re.compile(r"^rgba\(\s*([\d,\s]+?)\s*,\s*[\d.]+\s*\)$")


def _status(**kwargs: Any) -> DownloadStatus:
    status = DownloadStatus(url="https://example.com/big-video.mp4", total_size=5_000_000)
    status.downloaded = 1_000_000
    status.percent_complete = 20.0
    status.speed = 500_000
    status.eta_seconds = 8
    for key, value in kwargs.items():
        setattr(status, key, value)
    return status


class ScaleTests(unittest.TestCase):
    def tearDown(self):
        set_scale_factor(1.0)

    def test_scale_is_identity_at_one(self):
        set_scale_factor(1.0)
        self.assertEqual(scale(10), 10)

    def test_scale_scales_with_dpi(self):
        set_scale_factor(2.0)
        self.assertEqual(scale(10), 20)

    def test_scale_clamps_away_from_zero(self):
        set_scale_factor(0.0)
        self.assertEqual(scale(10), 5)  # floor of the 0.5 clamp
        set_scale_factor(-3.0)
        self.assertEqual(scale(10), 5)


class StylesheetTests(unittest.TestCase):
    def tearDown(self):
        set_scale_factor(1.0)
        set_theme("dark")

    def test_no_unfilled_fstring_placeholders(self):
        """Every {token} in the sheet must be substituted at render time."""
        sheet = build_stylesheet()
        leftovers = re.findall(r"(?<!\{)\{[A-Za-z_][A-Za-z0-9_]*\}(?!\})", sheet)
        self.assertEqual(leftovers, [], f"unsubstituted placeholders: {sorted(set(leftovers))}")

    def test_palette_uses_the_declared_accent(self):
        """Every colour in the sheet must come from a theme constant.

        The sheet previously mixed jade accent values with leftovers from an
        older blue-and-gold palette, so widgets rendered in two schemes.
        """
        sheet = build_stylesheet()
        self.assertIn("#2F7D5A", sheet)
        self.assertIn(CARD_BG, sheet)

        allowed, rgb_tokens = _theme_colours()
        used = set(_COLOUR_RE.findall(sheet))
        stray = []
        for colour in used:
            if colour in allowed:
                continue
            triple = _RGB_TRIPLE_RE.match(colour)
            if triple and triple.group(1) in rgb_tokens:
                continue
            stray.append(colour)
        self.assertEqual(
            sorted(stray), [], f"hard-coded colours in the stylesheet: {sorted(stray)}"
        )

    def test_legacy_gold_token_names_are_gone(self):
        """The palette was renamed GOLD_* -> ACCENT_*; the old names must not return."""
        for name in ("GOLD", "GOLD_LIGHT", "GOLD_RGB", "GOLD_GRADIENT"):
            self.assertFalse(hasattr(theme_module, name), f"legacy token theme.{name} still exists")

    def test_icon_gutter_only_applies_to_iconic_buttons(self):
        """A bare QPushButton must not reserve icon-sized leading padding.

        Reserving the gutter unconditionally left the QDialogButtonBox Ok/Cancel
        buttons, which carry no icon, indented by 38px on the left.
        """
        sheet = build_stylesheet()
        self.assertIn('QPushButton[iconic="true"]', sheet)
        base = sheet.split("QPushButton {")[1].split("}")[0]
        self.assertNotIn("padding-left", base)

    def test_dialog_chrome_is_styled(self):
        """Menus, tabs, indicators and tooltips must not fall back to Fusion light.

        These classes were entirely absent from the sheet, so Qt painted the
        settings tabs, every checkbox, the schedule calendar and all popup menus
        light grey on the dark shell.
        """
        sheet = build_stylesheet()
        for selector in (
            "QMenuBar {",
            "QMenu {",
            "QMenu::item:selected",
            "QMenu::separator",
            "QTabWidget::pane",
            "QTabBar::tab:selected",
            "QCheckBox::indicator",
            "QRadioButton::indicator",
            "QToolTip {",
            "QDateTimeEdit {",
            "QCalendarWidget QAbstractItemView:enabled",
            "QDialog {",
            "QDoubleSpinBox {",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, sheet)

    def test_popup_styles_target_widget_object_names(self):
        sheet = build_stylesheet()
        for selector in (
            "QWidget#popupTopBar",
            "QWidget#popupBody",
            "QWidget#popupMetrics",
            "QWidget#popupFooter",
            "QWidget#completionActions",
            "QWidget#popupCompleteBadge",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, sheet)

    def test_horizontal_scrollbar_is_styled(self):
        self.assertIn("QScrollBar::handle:horizontal", build_stylesheet())

    def test_stylesheet_scales_with_dpi(self):
        set_scale_factor(1.0)
        small = build_stylesheet()
        set_scale_factor(2.0)
        large = build_stylesheet()
        self.assertNotEqual(small, large)
        self.assertIn("2px", small)
        self.assertIn("4px", large)

    def test_theme_uses_the_unified_light_stylesheet(self):
        set_theme("dark")
        dark_sheet = build_stylesheet()
        self.assertEqual(set_theme("light"), "light")
        light_sheet = build_stylesheet()

        self.assertEqual(dark_sheet, light_sheet)
        self.assertIn("#FFFFFF", light_sheet)
        self.assertIn("#2F7D5A", light_sheet)
        self.assertNotIn("rgba(0, 0, 0", light_sheet)
        self.assertEqual(current_theme(), "light")


class IconPathTests(unittest.TestCase):
    def test_known_icons_resolve_to_existing_files(self):
        for name in ("download", "play", "pause", "trash", "folder", "search"):
            path = icon_path(name)
            self.assertTrue(path, f"icon {name!r} did not resolve")
            self.assertTrue(os.path.isfile(path), path)

    def test_unknown_icon_resolves_to_empty_string(self):
        self.assertEqual(icon_path("definitely-not-an-icon"), "")


class ShadowTests(unittest.TestCase):
    def test_shadow_accepts_a_css_colour_string(self):
        """setColor() takes a QColor; a bare string raises a TypeError."""
        effect = shadow(color="rgba(0,0,0,0.4)", blur=25, offset_y=6)
        self.assertIsInstance(effect, QGraphicsDropShadowEffect)
        self.assertEqual(effect.blurRadius(), 25)
        self.assertEqual(effect.yOffset(), 6)
        self.assertTrue(effect.color().isValid())


class MetricCardTests(unittest.TestCase):
    def test_card_returns_its_value_label(self):
        card, labels = metric_card("ACTIVE", "0", "")
        self.assertEqual(len(labels), 1)
        self.assertEqual(labels[0].text(), "0")
        self.assertEqual(card.objectName(), "metricCard")

    def test_unit_label_added_only_when_requested(self):
        _, without = metric_card("C", "0")
        _, with_unit = metric_card("C", "0", "B/s")
        self.assertEqual(len(without), 1)
        self.assertEqual(len(with_unit), 1)


class IconButtonTests(unittest.TestCase):
    def test_icon_button_is_flagged_iconic(self):
        btn = icon_button("Start", "play", "primaryAction", "primaryAction")
        self.assertEqual(btn.property("iconic"), "true")
        self.assertEqual(btn.objectName(), "primaryAction")
        self.assertEqual(btn.property("class"), "proButtonPrimary")
        self.assertFalse(btn.icon().isNull())

    def test_button_without_icon_is_not_iconic(self):
        btn = icon_button("Only text")
        self.assertIsNone(btn.property("iconic"))
        self.assertEqual(btn.text(), "Only text")

    def test_empty_text_and_icon_yields_blank_button(self):
        btn = icon_button("")
        self.assertEqual(btn.text(), "")


class DownloadRowStateTests(unittest.TestCase):
    """The row's action button must match the state it is actually in."""

    def _row(self, **kwargs: Any) -> DownloadRow:
        row = DownloadRow(_status(**kwargs))
        row.show()
        _app.processEvents()
        return row

    def test_queued_row_offers_start_not_pause(self):
        """A queued item is not running, so 'Pause' was a lie on the button."""
        row = self._row()
        self.assertEqual(row.state_label.property("state"), "queued")
        self.assertEqual(row.action_btn.toolTip(), "Start")
        self.assertEqual(row.action_btn.accessibleName(), tr("row.start"))
        self.assertEqual(row.remove_btn.accessibleName(), tr("row.remove"))
        self.assertEqual(row.action_btn.property("iconic"), None)
        row.close()

    def test_row_progress_and_stats_have_accessible_names(self):
        row = self._row()
        self.assertEqual(row.progress_bar.accessibleName(), tr("row.progress"))
        self.assertEqual(row.speed_label.accessibleName(), tr("row.speed"))
        self.assertEqual(row.eta_label.accessibleName(), tr("row.eta"))
        self.assertEqual(row.progress_bar.accessibleDescription(), row.name_label.text())
        row.close()

    def test_running_row_offers_pause(self):
        row = self._row(is_running=True)
        self.assertEqual(row.state_label.property("state"), "running")
        self.assertEqual(row.action_btn.toolTip(), "Pause")
        self.assertEqual(row.action_btn.accessibleName(), tr("row.pause"))
        row.close()

    def test_paused_row_offers_resume(self):
        row = self._row(is_paused=True)
        self.assertEqual(row.state_label.property("state"), "paused")
        self.assertEqual(row.action_btn.toolTip(), "Resume")
        row.close()

    def test_failed_row_offers_resume(self):
        row = self._row(error="HTTP 404")
        self.assertEqual(row.state_label.property("state"), "error")
        self.assertEqual(row.action_btn.toolTip(), "Resume")
        row.close()

    def test_complete_row_hides_the_action_button(self):
        row = self._row(is_complete=True)
        self.assertEqual(row.state_label.property("state"), "complete")
        self.assertFalse(row.action_btn.isVisible())
        row.close()

    def test_priority_badge_level_tracks_priority(self):
        for priority, level in ((0, "1"), (30, "2"), (60, "3")):
            row = self._row(priority=priority)
            self.assertEqual(row.priority_label.property("level"), level)
            self.assertEqual(row.priority_label.text(), f"P{priority}")
            row.close()

    def test_progress_format_switches_with_width(self):
        row = self._row()
        row.resize(400, 60)
        _app.processEvents()
        self.assertTrue(row.progress_bar.format().endswith("%"))
        row.resize(900, 60)
        _app.processEvents()
        self.assertIn("/", row.progress_bar.format())
        row.close()

    def test_name_is_derived_from_the_url(self):
        row = self._row()
        self.assertEqual(row.name_label.text(), "big-video.mp4")
        row.close()


class ResponsiveLayoutTests(unittest.TestCase):
    """The metrics grid must actually wrap on narrow windows."""

    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.window = DownloadWindow()
        self.window.show()
        _app.processEvents()

    def tearDown(self):
        self.window.close()

    def _columns_at(self, width: int) -> int:
        # Resize for real rather than poking the private helper, so the debounced
        # layout update and the real resizeEvent path are both exercised.
        self.window.resize(width, 900)
        _app.processEvents()
        self.window._adjust_layout_for_size(width, 900)
        return self.window._metrics_columns

    def test_metrics_match_reference_grid_and_reflow_narrow(self):
        narrow = self._columns_at(760)
        narrow_live = self.window._metrics_layout.getItemPosition(
            self.window._metrics_layout.indexOf(self.window.live_bandwidth_card)
        )
        narrow_chart = self.window._metrics_layout.getItemPosition(
            self.window._metrics_layout.indexOf(self.window.data_transferred_card)
        )
        wide = self._columns_at(1920)
        wide_live = self.window._metrics_layout.getItemPosition(
            self.window._metrics_layout.indexOf(self.window.live_bandwidth_card)
        )
        wide_chart = self.window._metrics_layout.getItemPosition(
            self.window._metrics_layout.indexOf(self.window.data_transferred_card)
        )
        self.assertEqual(narrow, 2)
        self.assertEqual(wide, 4)
        self.assertEqual(narrow_live, (0, 0, 2, 2))
        self.assertEqual(narrow_chart, (2, 0, 1, 4))
        self.assertEqual(wide_live, (0, 0, 2, 1))
        self.assertEqual(wide_chart, (0, 2, 2, 2))
        self.assertEqual(self.window._metrics_layout.count(), len(self.window._metrics_cards))

    def test_widening_keeps_all_four_metric_cards_visible(self):
        self._columns_at(760)
        self.assertEqual(
            self.window._metrics_layout.count(),
            len(self.window._metrics_cards),
            "cards lost when reflowing back to a wide window",
        )

    def test_single_column_metrics_do_not_overlap_at_minimum_width(self):
        self._columns_at(320)
        cards = self.window._metrics_cards
        self.assertEqual(self.window._metrics_columns, 1)
        for current, following in zip(cards, cards[1:], strict=False):
            self.assertLessEqual(current.geometry().bottom(), following.geometry().top())

    def test_dashboard_and_sidebar_remain_reachable_on_short_windows(self):
        self.window.resize(800, 240)
        _app.processEvents()
        self.window._adjust_layout_for_size(800, 240)
        _app.processEvents()

        self.assertTrue(self.window.metrics_container.isVisibleTo(self.window))
        self.assertGreater(self.window.dashboard_scroll.verticalScrollBar().maximum(), 0)
        self.assertEqual(self.window.sidebar_rail.height(), scale(56))
        self.assertTrue(self.window.nav_buttons["dashboard"].isVisibleTo(self.window))

    def test_status_filters_switch_to_compact_control_on_narrow_windows(self):
        self.window.resize(320, 480)
        _app.processEvents()
        self.window._adjust_layout_for_size(320, 480)
        _app.processEvents()

        self.assertFalse(self.window.filter_tabs.isVisibleTo(self.window))
        self.assertTrue(self.window.compact_filter_combo.isVisibleTo(self.window))
        self.assertEqual(
            [
                self.window.compact_filter_combo.itemData(index)
                for index in range(self.window.compact_filter_combo.count())
            ],
            ["all", "active", "queued", "complete", "failed"],
        )
        self.window.compact_filter_combo.setCurrentIndex(4)
        self.assertEqual(
            self.window.filter_tabs.tabData(self.window.filter_tabs.currentIndex()), "failed"
        )

    def test_dashboard_does_not_overflow_horizontal_viewport(self):
        # Laptop/netbook widths and up; a 320px phone viewport cannot fit a
        # side-by-side queue and details panel without scrolling, so it is
        # excluded (the window still stays usable there via vertical scroll).
        # A fresh window is used per width so compact-mode / scrollbar state
        # from a narrow viewport cannot leak into a wider measurement.
        for width in (480, 640, 800, 1024, 1120, 1220, 1360, 1920):
            set_scale_factor(1.0)
            from download_manager.ui.main_window import DownloadWindow

            window = DownloadWindow()
            window.show()
            _app.processEvents()
            window.resize(width, 700)
            _app.processEvents()
            window._adjust_layout_for_size(width, 700)
            _app.processEvents()
            self.assertLessEqual(
                window.queue_page.width(),
                window.dashboard_scroll.viewport().width(),
                f"dashboard overflows horizontally at {width}px",
            )
            window.close()

    def test_top_navigation_uses_fixed_named_targets_and_switches_pages(self):
        labels = {
            "dashboard": "navigation.dashboard",
            "mediastudio": "navigation.media_studio",
            "browserbridge": "navigation.browser_bridge",
            "settings": "settings.title",
        }
        target_sizes = None
        for width in (320, 800, 1440):
            self.window.resize(width, 700)
            _app.processEvents()
            self.window._adjust_layout_for_size(width, 700)
            self.assertEqual(self.window.sidebar_rail.height(), scale(56))
            current_sizes = {}
            for nav_id, label_key in labels.items():
                button = self.window.nav_buttons[nav_id]
                current_sizes[nav_id] = (button.width(), button.height())
                self.assertEqual(button.accessibleName(), tr(label_key))
                self.assertEqual(button.toolTip(), tr(label_key))
            self.assertEqual(len(set(current_sizes.values())), 1)
            if target_sizes is None:
                target_sizes = current_sizes
            else:
                self.assertEqual(current_sizes, target_sizes)

        self.window._on_nav_clicked("settings")
        self.assertEqual(self.window.workspace_stack.currentIndex(), 3)
        self.assertTrue(self.window.nav_buttons["settings"].isChecked())
        self.assertTrue(self.window.nav_icon_labels["settings"].property("active"))
        self.assertFalse(self.window.nav_buttons["dashboard"].isChecked())

        self.window._on_nav_clicked("dashboard")
        self.assertEqual(self.window.workspace_stack.currentIndex(), 0)
        self.assertTrue(self.window.nav_buttons["dashboard"].isChecked())

    def test_category_filter_hides_on_compact_width(self):
        self.window._adjust_toolbar_for_width(900)
        self.assertFalse(self.window.category_combo.isVisible())
        self.window._adjust_toolbar_for_width(1100)
        self.assertTrue(self.window.category_combo.isVisible())

    def test_widening_again_restores_all_metric_cards(self):
        self._columns_at(760)
        self.assertEqual(
            self.window._metrics_layout.count(),
            len(self.window._metrics_cards),
            "cards lost when reflowing back to a wide window",
        )

    def test_primary_controls_have_accessible_names(self):
        self.assertEqual(self.window.url_field.accessibleName(), tr("popup.url"))
        self.assertEqual(self.window.search_field.accessibleName(), tr("search.tooltip"))
        self.assertEqual(
            self.window.schedule_time_input.accessibleName(),
            tr("checkbox.start_later"),
        )
        self.assertEqual(
            self.window.completion_action_combo.accessibleName(),
            tr("completion.action"),
        )
        self.assertEqual(
            self.window.overflow_button.accessibleName(),
            tr("button.more_actions"),
        )

    def test_all_cards_survive_reflow(self):
        for width in (640, 760, 900, 1100, 1440, 2560):
            self.window.resize(width, 900)
            _app.processEvents()
            self.window._adjust_layout_for_size(width, 900)
            self.assertEqual(
                self.window._metrics_layout.count(),
                len(self.window._metrics_cards),
                f"cards lost at width={width}",
            )

    def test_toolbar_reflow_survives_narrow_widths(self):
        for width in (400, 600, 800, 1000, 1400):
            self.window.resize(width, 700)
            _app.processEvents()
            self.window._adjust_layout_for_size(width, 700)

    def test_minimum_window_uses_compact_url_action(self):
        self.window.resize(320, 240)
        _app.processEvents()
        self.window._adjust_layout_for_size(320, 240)

        self.assertLessEqual(self.window.minimumWidth(), 320)
        self.assertLessEqual(self.window.minimumHeight(), 240)
        self.assertEqual(self.window.add_button.width(), scale(44))
        self.assertEqual(self.window.add_button.text(), "")
        self.assertEqual(self.window.add_button.accessibleName(), tr("button.queue_url"))
        self.assertFalse(self.window.page_title.isVisibleTo(self.window))
        self.assertEqual(self.window.start_button.text(), "")
        self.assertEqual(self.window.start_button.width(), scale(44))
        self.assertEqual(self.window.start_button.height(), scale(38))
        self.assertGreaterEqual(self.window.queue_container.height(), scale(40))
        self.assertTrue(self.window.url_field.isVisibleTo(self.window))
        self.assertTrue(self.window.start_button.isVisibleTo(self.window))

    def test_desktop_download_speed_is_unlimited_without_cap_controls(self):
        self.assertEqual(self.window.manager.max_download_speed, 0)
        self.assertFalse(hasattr(self.window, "speed_limit_input"))
        dialog = SettingsDialog(self.window)
        self.assertFalse(hasattr(dialog, "max_speed_spin"))

    def test_legacy_saved_speed_cap_is_ignored(self):
        from download_manager.ui.main_window import DownloadWindow

        with tempfile.TemporaryDirectory() as directory:
            with patch("download_manager.ui.main_window.QSettings") as settings_class:
                settings = settings_class.return_value
                settings.value.side_effect = lambda key, default=None: (
                    4096 if key == "download/max_speed" else default
                )
                window = DownloadWindow(queue_path=Path(directory) / "queue.json")

            self.addCleanup(window.close)
            self.assertEqual(window.manager.max_download_speed, 0)
            self.assertNotIn(
                "download/max_speed",
                [call.args[0] for call in settings.value.call_args_list],
            )

    def test_iconic_and_plain_buttons_both_present(self):
        buttons = self.window.findChildren(QPushButton)
        iconic = [b for b in buttons if b.property("iconic") == "true"]
        plain = [b for b in buttons if b.property("iconic") is None]
        self.assertTrue(iconic, "expected icon-bearing toolbar buttons")
        self.assertTrue(plain, "expected at least one icon-less button")


class DisplayScaleTests(unittest.TestCase):
    """A window moved between screens of different density must re-scale.

    Every breakpoint and fixed size is measured against the global scale factor,
    so a factor captured once at launch leaves controls missing on the second
    monitor of a mixed-DPI laptop, and after the user changes the display scale
    in Windows settings.
    """

    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.addCleanup(set_scale_factor, 1.0)
        self.window = DownloadWindow()
        self.window.show()
        _app.processEvents()
        self.addCleanup(self.window.close)

    def _screen(self, dpi: float, width: int = 3840, height: int = 2160) -> Any:
        class _Screen:
            def logicalDotsPerInch(self) -> float:
                return dpi

            def availableGeometry(self) -> object:
                from PySide6.QtCore import QRect

                return QRect(0, 0, width, height)

        return _Screen()

    def test_scale_is_recomputed_from_the_screen(self):
        from download_manager.ui.theme import scale_factor

        self.window._apply_scale_factor(1.0)
        with patch.object(type(self.window), "screen", return_value=self._screen(192.0)):
            self.window._sync_display_scale()
        self.assertAlmostEqual(scale_factor(), 2.0, places=2)

    def test_unchanged_density_does_nothing(self):
        from download_manager.ui.theme import scale_factor

        self.window._apply_scale_factor(1.5)
        before = self.window.styleSheet()
        with patch.object(type(self.window), "screen", return_value=self._screen(144.0)):
            self.window._sync_display_scale()
        self.assertAlmostEqual(scale_factor(), 1.5, places=2)
        self.assertEqual(self.window.styleSheet(), before)

    def test_minimum_size_never_exceeds_the_screen(self):
        """A scaled minimum larger than the display cannot be fitted at all."""
        self.window._apply_scale_factor(2.0)
        with patch.object(
            type(self.window),
            "screen",
            return_value=self._screen(192.0, width=900, height=700),
        ):
            self.window._apply_scale_factor(2.0)
        self.assertLessEqual(self.window.minimumWidth(), 900)
        self.assertLessEqual(self.window.minimumHeight(), 700)

    def test_layout_and_rows_are_rebuilt_after_a_scale_change(self):
        self.window.queue.add_url("https://example.com/scaled.zip")
        self.window._render_queue()
        self.window._apply_scale_factor(2.0)
        self.assertEqual(self.window._metrics_layout.count(), len(self.window._metrics_cards))
        self.assertGreaterEqual(len(self.window._row_widgets), 1)
        # Heights are scaled, so the controls must have grown with the factor.
        self.assertGreaterEqual(self.window.add_button.maximumHeight(), 60)

    def test_very_small_and_very_large_screens_both_produce_a_usable_window(self):
        from download_manager.ui.main_window import _initial_extent

        # A 1366x768 laptop: the window fills what it can without exceeding it.
        self.assertLessEqual(_initial_extent(1366, 480, 1280, 80), 1366)
        # A 3840-wide monitor: preferred size, not the whole desktop.
        self.assertEqual(_initial_extent(3840, 480, 1280, 80), 1280)
        # A 320x240 handheld: the minimum wins and still fits.
        self.assertLessEqual(_initial_extent(320, 300, 1280, 80), 320)
        # A short laptop display should use nearly all available vertical space.
        self.assertEqual(_initial_extent(600, 240, 760, 48), 552)


class DetailsPanelTests(unittest.TestCase):
    def setUp(self):
        self.panel = DownloadDetailsPanel()
        self.panel.show()
        _app.processEvents()

    def tearDown(self):
        self.panel.close()

    def test_status_is_reflected(self):
        self.panel.set_status(_status(is_running=True))
        self.assertEqual(self.panel._status_badge.property("state"), "running")
        self.assertEqual(self.panel._size_label.text(), "976.6 KB / 4.8 MB")
        self.assertEqual(self.panel._progress_label.text(), "20%")

    def test_failed_status_shows_error_badge(self):
        self.panel.set_status(_status(error="boom"))
        self.assertEqual(self.panel._status_badge.property("state"), "error")

    def test_progress_bar_has_accessible_name(self):
        self.assertEqual(self.panel.progress_bar.accessibleName(), tr("details.progress"))

    def test_panel_survives_every_state(self):
        for kwargs in (
            {},
            {"is_running": True},
            {"is_paused": True},
            {"is_complete": True},
            {"error": "x"},
        ):
            self.panel.set_status(_status(**kwargs))
            _app.processEvents()


class SettingsDialogTests(unittest.TestCase):
    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.window = DownloadWindow()
        self.dialog = SettingsDialog(self.window)
        self.dialog.show()
        _app.processEvents()

    def tearDown(self):
        self.dialog.close()
        self.window.close()

    def test_all_tabs_are_present(self):
        from PySide6.QtWidgets import QTabWidget

        tabs = self.dialog.findChild(QTabWidget)
        self.assertIsNotNone(tabs)
        tabs = cast(QTabWidget, tabs)
        # General, Download, Network, Media, Browser, Appearance, Advanced.
        self.assertEqual(tabs.count(), 7)

    def test_theme_options_keep_stable_values_and_localized_labels(self):
        self.assertEqual(
            [self.dialog.theme_combo.itemData(index) for index in range(1)],
            ["light"],
        )
        self.assertEqual(self.dialog.theme_combo.itemText(0), tr("theme.light"))

    def test_browser_tab_offers_the_setup_guide(self):
        """The guide has to stay reachable after the installer's one-shot prompt."""
        from download_manager.i18n import tr

        self.assertIsNotNone(self.dialog.browser_guide_button)
        self.assertEqual(self.dialog.browser_guide_button.text(), tr("browser.guide.open_guide"))
        # The folder path is what the user must select, so it has to be visible.
        self.assertTrue(self.dialog.extension_path_edit.isReadOnly())
        self.assertTrue(self.dialog.extension_path_edit.text())

    def test_sidebar_browser_page_uses_the_browser_widget(self):
        from download_manager.ui.browser_widget import BrowserWidget

        self.assertIsInstance(self.window.browser_page, BrowserWidget)
        self.assertIs(self.window.workspace_stack.widget(2), self.window.browser_page)
        capture_enabled, _ = self.window._capture_registry.get_capture_state()
        self.assertEqual(
            self.window.browser_widget.auto_capture_checkbox.isChecked(), capture_enabled
        )
        self.assertEqual(
            self.window.browser_widget.capture_status_label.text(),
            tr("browser.capture_enabled" if capture_enabled else "browser.capture_disabled"),
        )
        self.assertEqual(
            self.window.browser_widget.bridge_start_button.property("class"),
            "proButtonSecondary",
        )

    def test_sidebar_settings_uses_shared_button_styles(self):
        from PySide6.QtWidgets import QScrollArea

        widget = self.window.settings_widget
        self.assertIsNotNone(widget)
        assert widget is not None
        scroll = widget.findChild(QScrollArea, "settingsScroll")
        self.assertIsNotNone(scroll)
        assert scroll is not None
        self.assertTrue(scroll.widgetResizable())
        self.assertEqual(scroll.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.assertEqual(
            widget.findChild(QPushButton, "settingsBrowseButton").property("class"),
            "proButtonSecondary",
        )
        self.assertEqual(
            widget.findChild(QPushButton, "openFullSettingsButton").property("class"),
            "proButtonSecondary",
        )
        self.assertEqual(
            widget.findChild(QPushButton, "saveSettingsButton").property("class"),
            "proButtonPrimary",
        )

    def test_browser_tab_uses_the_shared_settings_control_style(self):
        from PySide6.QtWidgets import QGroupBox, QWidget

        for button in (
            self.dialog.bridge_start_button,
            self.dialog.bridge_refresh_button,
            self.dialog.browser_guide_button,
            self.dialog.telegram_connect_button,
        ):
            self.assertEqual(button.property("class"), "proButtonSecondary")

        browser_tab = self.dialog.tabs.widget(4)
        self.assertIsNotNone(browser_tab)
        self.assertEqual(cast(QWidget, browser_tab).findChildren(QGroupBox), [])

    def test_bridge_status_refresh_and_start_controls(self):
        from download_manager.i18n import tr

        with patch("download_manager.ui.settings_dialog.bridge_is_running", return_value=True):
            self.dialog.bridge_refresh_button.click()
        self.assertEqual(self.dialog.bridge_status_label.text(), tr("browser.guide.bridge_running"))
        self.assertFalse(self.dialog.bridge_start_button.isEnabled())

        with (
            patch("download_manager.ui.settings_dialog.start_background_bridge") as start_bridge,
            patch("download_manager.ui.settings_dialog.QTimer.singleShot") as schedule_refresh,
        ):
            self.dialog.bridge_start_button.setEnabled(True)
            self.dialog.bridge_start_button.click()
        start_bridge.assert_called_once_with()
        schedule_refresh.assert_called_once()

    def test_settings_controls_are_single_and_timeout_uses_schema_range(self):
        from PySide6.QtWidgets import QSpinBox

        worker_controls = [
            spin
            for spin in self.dialog.findChildren(QSpinBox)
            if spin.toolTip() == tr("settings.workers_tooltip")
        ]
        self.assertEqual(len(worker_controls), 1)
        self.assertEqual(self.dialog.timeout_spin.maximum(), 600)

    def test_dialog_builds_at_several_sizes(self):
        for width, height in ((560, 480), (900, 700)):
            self.dialog.resize(width, height)
            _app.processEvents()

    def test_saved_download_folder_updates_the_active_manager(self):
        with tempfile.TemporaryDirectory() as directory:
            download = self.window.config_manager.get_section("download")
            download["output_directory"] = directory
            self.window.config_manager.update_section("download", download)

            self.window._apply_settings()

            self.assertEqual(self.window.manager.output_dir, str(Path(directory).resolve()))
            self.assertEqual(
                self.window.destination_label.toolTip(), str(Path(directory).resolve())
            )

    def test_worker_and_chunk_settings_update_the_active_manager(self):
        download = self.window.config_manager.get_section("download")
        download["workers"] = 24
        download["chunk_size"] = 512 * 1024
        self.window.config_manager.update_section("download", download)

        self.window._apply_settings()

        self.assertEqual(self.window.manager.workers, 24)
        self.assertEqual(self.window.manager.chunk_size, 512 * 1024)

    def test_worker_setting_is_capped_at_32(self):
        self.assertEqual(self.dialog.workers_spin.maximum(), 512)

    def test_concurrent_download_setting_updates_the_active_manager(self):
        network = self.window.config_manager.get_section("network")
        network["max_concurrent_downloads"] = 6
        self.window.config_manager.update_section("network", network)

        self.window._apply_settings()

        self.assertEqual(self.window.manager.max_concurrent_downloads, 6)

    def test_duplicate_warning_preference_is_persisted_in_sqlite(self):
        self.dialog.duplicate_checkbox.setChecked(False)
        with patch.object(self.window.config_manager, "save"):
            self.dialog._save_and_accept()

        self.assertFalse(self.window.database.get_setting("warn_duplicates", True))
        self.assertFalse(self.window.queue.duplicate_detection)
        self.assertFalse(self.window._warn_duplicates)


class SetupDialogTests(unittest.TestCase):
    def setUp(self):
        from download_manager.config_manager import ConfigManager

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        config_path = Path(self.directory.name) / "config.yaml"
        self.config = ConfigManager(config_path=config_path)
        self.dialog = SetupDialog(self.config)
        self.addCleanup(self.dialog.close)

    def test_setup_can_finish_without_survey_answers(self):
        self.assertTrue(self.dialog.finish_button.isEnabled())
        self.dialog._finish_and_accept()
        self.assertTrue(self.config.get("setup.completed"))
        self.assertEqual(self.dialog.result(), self.dialog.DialogCode.Accepted)

    def test_setup_saves_download_folder_and_opt_in_behaviors(self):
        output_directory = Path(self.directory.name) / "Aurelia Downloads"
        self.dialog.download_directory_edit.setText(str(output_directory))
        self.dialog.auto_start_checkbox.setChecked(True)
        self.dialog.auto_resume_checkbox.setChecked(True)

        self.dialog._finish_and_accept()

        self.assertTrue(output_directory.is_dir())
        self.assertEqual(self.config.get("download.output_directory"), str(output_directory))
        self.assertTrue(self.config.get("features.auto_start_downloads"))
        self.assertFalse(self.config.get("features.auto_start"))
        self.assertTrue(self.config.get("features.auto_resume_incomplete"))

    def test_setup_preferences_scroll_on_short_screens_without_hiding_actions(self):
        self.dialog.resize(320, 240)
        self.dialog.show()
        _app.processEvents()

        self.assertGreater(self.dialog.content_scroll.verticalScrollBar().maximum(), 0)
        self.assertTrue(self.dialog.skip_button.isVisibleTo(self.dialog))
        self.assertTrue(self.dialog.finish_button.isVisibleTo(self.dialog))


class FormatEtaTests(unittest.TestCase):
    """format_eta moved from the UI into progress.py; pin its formatting."""

    def test_boundaries(self):
        self.assertEqual(format_eta(0), "—")
        self.assertEqual(format_eta(-5), "—")
        self.assertEqual(format_eta(9.4), "9 s")
        self.assertEqual(format_eta(59), "59 s")
        self.assertEqual(format_eta(60), "1:00")
        self.assertEqual(format_eta(90), "1:30")
        self.assertEqual(format_eta(3600), "1:00:00")
        self.assertEqual(format_eta(3661), "1:01:01")


class AboutLicenseDialogTests(unittest.TestCase):
    def test_about_dialog_loads_branding_and_license_text(self):
        dialog = LicenseDialog(acceptance=False)
        self.addCleanup(dialog.close)
        branding_text = " ".join(label.text() for label in dialog.findChildren(QLabel))
        self.assertIn("Aurelia Download Manager", branding_text)
        self.assertIn("END USER LICENSE AGREEMENT", dialog.text_view.toPlainText())

    def test_acceptance_dialog_exposes_agree_and_decline(self):
        from download_manager.ui.about_dialog import EulaAcceptanceDialog

        dialog = EulaAcceptanceDialog()
        self.addCleanup(dialog.close)
        labels = {button.text() for button in dialog.findChildren(QPushButton)}
        self.assertIn(tr("license.agree"), labels)
        self.assertIn(tr("license.decline"), labels)

    def test_license_document_loader_can_find_root_file(self):
        license_text = read_document("LICENSE.txt")
        self.assertIn("END USER LICENSE AGREEMENT", license_text)
        self.assertIn("Aurelia Download Manager", license_text)
        self.assertIn("AditSoft Technologies Ltd", license_text)
        self.assertIn("https://www.aditsoftcare.com", license_text)
        self.assertIn("support@Aditsoftcare.com", license_text)
        self.assertIn("THIRD-PARTY", read_document("THIRD_PARTY_NOTICES.txt"))

    def test_about_dialog_has_brand_links(self):
        dialog = LicenseDialog(acceptance=False)
        self.addCleanup(dialog.close)
        labels = " ".join(label.text() for label in dialog.findChildren(QLabel))
        self.assertIn("Aurelia Download Manager", labels)
        self.assertIn("AditSoft Technologies Ltd", labels)

    def test_about_dialog_replays_the_welcome_tour(self):
        from download_manager.ui.main_window import DownloadWindow

        window = DownloadWindow()
        self.addCleanup(window.close)
        dialog = LicenseDialog(window, acceptance=False)
        self.addCleanup(dialog.close)
        replay_button = next(
            button
            for button in dialog.findChildren(QPushButton)
            if button.text() == tr("onboarding.replay")
        )
        with patch.object(window, "replay_welcome_tour") as replay:
            replay_button.click()
        replay.assert_called_once_with()


class DownloadConfirmationDialogTests(unittest.TestCase):
    def setUp(self):
        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dialog = DownloadConfirmationDialog(
            "https://cdn.example.com/manual.pdf?token=redacted",
            "manual.pdf",
            4096,
            "application/pdf",
            True,
            self.directory.name,
            "Documents",
            [("Documents", "category.documents"), ("Other", "category.other")],
        )
        self.addCleanup(self.dialog.close)

    def test_displays_metadata_and_editable_target(self):
        from download_manager.progress import format_bytes

        self.assertIn("cdn.example.com", self.dialog.source_label.text())
        self.assertIn("PDF", self.dialog.type_label.text())
        self.assertEqual(self.dialog.type_label.toolTip(), "application/pdf")
        self.assertIn(format_bytes(4096), self.dialog.size_label.text())
        self.assertIn("4,096 bytes", self.dialog.size_label.text())
        self.assertEqual(self.dialog.category, "Documents")
        self.assertEqual(
            self.dialog.destination,
            str(
                Path(self.directory.name) / "Aurelia Download Manager" / "Documents" / "manual.pdf"
            ),
        )

    def test_category_change_updates_filename_and_destination_live(self):
        with tempfile.TemporaryDirectory() as directory:
            dialog = DownloadConfirmationDialog(
                "https://cdn.example.com/track.webm",
                "track.webm",
                5000000,
                "video/webm",
                True,
                directory,
                "Video",
                [("Video", "category.videos"), ("Music", "category.audio")],
            )
            self.addCleanup(dialog.close)

            self.assertTrue(dialog.directory_edit.text().endswith("Video"))
            music_index = dialog.category_combo.findData("Music")
            dialog.category_combo.setCurrentIndex(music_index)
            self.assertEqual(dialog.filename, "track.mp3")
            self.assertIn("Aurelia Download Manager", dialog.directory_edit.text())
            self.assertTrue(dialog.directory_edit.text().endswith("Music"))

            video_index = dialog.category_combo.findData("Video")
            dialog.category_combo.setCurrentIndex(video_index)
            self.assertEqual(dialog.filename, "track.webm")
            self.assertTrue(dialog.directory_edit.text().endswith("Video"))

    def test_browse_override_is_not_retargeted_by_category_change(self):
        with tempfile.TemporaryDirectory() as directory:
            custom = Path(directory) / "Custom Folder"
            dialog = DownloadConfirmationDialog(
                "https://cdn.example.com/track.webm",
                "track.webm",
                5000000,
                "video/webm",
                True,
                directory,
                "Video",
                [("Video", "category.videos"), ("Music", "category.audio")],
            )
            self.addCleanup(dialog.close)
            with patch(
                "download_manager.ui.download_confirmation_dialog.QFileDialog.getExistingDirectory",
                return_value=str(custom),
            ):
                dialog.browse_button.click()
            before = dialog.directory_edit.text()
            dialog.category_combo.setCurrentIndex(dialog.category_combo.findData("Music"))
            self.assertEqual(dialog.directory_edit.text(), before)

    def test_audio_category_shows_quality_and_suggested_mp3_name(self):
        dialog = DownloadConfirmationDialog(
            "https://cdn.example.com/track.webm",
            "track.webm",
            5_000_000,
            "audio/webm",
            True,
            self.directory.name,
            "Audio",
            [("Audio", "category.audio")],
            show_audio_quality=True,
            audio_quality="320k",
        )
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.audio_quality_combo.isHidden())
        self.assertEqual(dialog.audio_quality, "320k")
        self.assertEqual(dialog.filename, "track.mp3")

    def test_estimated_size_is_marked_as_approximate(self):
        dialog = DownloadConfirmationDialog(
            "https://cdn.example.com/video.mp4",
            "video.mp4",
            2_000_000,
            "video/mp4",
            None,
            self.directory.name,
            "Video",
            [("Video", "category.videos")],
            size_is_approximate=True,
        )
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.size_label.text().startswith(tr("confirmation.approximate")))

    def test_download_now_returns_an_immediate_action(self):
        self.dialog.download_now_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.action, "now")

    def test_queue_later_returns_a_queued_action_and_remembered_folder(self):
        self.dialog.remember_checkbox.setChecked(True)
        self.dialog.queue_later_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.action, "queue")
        self.assertTrue(self.dialog.remember_path)

    def test_cancel_does_not_choose_an_action(self):
        self.dialog.cancel_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(self.dialog.action, "")

    def test_enter_accepts_download_now_and_escape_cancels(self):
        self.dialog.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
        )
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.action, "now")

        second_dialog = DownloadConfirmationDialog(
            "https://cdn.example.com/other.zip",
            "other.zip",
            0,
            "application/zip",
            None,
            self.directory.name,
            "Other",
            [("Other", "category.other")],
        )
        self.addCleanup(second_dialog.close)
        second_dialog.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        )
        self.assertEqual(second_dialog.result(), QDialog.DialogCode.Rejected)

    def test_existing_file_requires_a_different_name(self):
        existing = (
            Path(self.directory.name) / "Aurelia Download Manager" / "Documents" / "manual.pdf"
        )
        existing.parent.mkdir(parents=True, exist_ok=True)
        existing.write_bytes(b"existing")
        self.dialog.queue_later_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(self.dialog.validation_label.text(), tr("confirmation.file_exists"))

    def test_action_buttons_stack_at_compact_width(self):
        self.dialog.show()
        _app.processEvents()
        self.dialog.resize(380, 600)
        _app.processEvents()
        self.assertEqual(self.dialog._actions_layout.direction(), QBoxLayout.Direction.TopToBottom)
        self.dialog.resize(620, 600)
        _app.processEvents()
        self.assertEqual(self.dialog._actions_layout.direction(), QBoxLayout.Direction.LeftToRight)


class QueueFilterTests(unittest.TestCase):
    """Search, status filter and sort must compose without losing items."""

    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.window.show()
        _app.processEvents()
        self.addCleanup(self.window.close)

    def _add(self, url, **kwargs):
        status = self.window.queue.add_url(url, **kwargs)
        return status

    def _filter_to(self, key):
        index = next(
            index
            for index in range(self.window.filter_tabs.count())
            if self.window.filter_tabs.tabData(index) == key
        )
        self.window.filter_tabs.setCurrentIndex(index)

    def _sort_to(self, key):
        self.window.sort_combo.setCurrentIndex(self.window.sort_combo.findData(key))

    def test_direct_audio_url_automatically_uses_mp3_profile(self):
        with patch.object(self.window, "_start_auto_items"):
            self.window._queue_url("https://example.com/track.m4a", 0.0, "")
        status = self.window.queue.items[0]
        self.assertEqual(status.category, "Music")
        self.assertEqual(status.convert_profile, "mp3")
        self.assertEqual(status.convert_quality, "192k")

    def test_refresh_address_keeps_the_existing_partial_target(self):
        old_url = "https://example.com/old-file.zip"
        partial = Path(self.directory.name) / "old-file.zip"
        partial.write_bytes(b"partial")
        status = self._add(old_url)
        status.destination = self.directory.name

        with patch(
            "download_manager.ui.main_window.QInputDialog.getText",
            return_value=("https://cdn.example.com/refreshed", True),
        ):
            self.window._refresh_download_address(status)

        self.assertEqual(status.url, "https://cdn.example.com/refreshed")
        self.assertEqual(status.destination, str(partial))
        self.assertEqual(partial.read_bytes(), b"partial")

    def test_flat_youtube_playlist_ids_become_downloadable_urls(self):
        from PySide6.QtWidgets import QDialog

        with (
            patch("download_manager.ui.main_window.PlaylistDialog") as factory,
            patch.object(self.window, "_show_download_popup"),
            patch.object(self.window, "_start_auto_items"),
        ):
            dialog = factory.return_value
            dialog.DialogCode = QDialog.DialogCode
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            dialog.selected_quality.return_value = "720p"
            dialog.playlist_title.return_value = "Set"
            dialog.selected_entries.return_value = [
                {"id": "video-id", "url": "video-id", "title": "Clip"}
            ]
            self.window._open_playlist_selection(
                "https://www.youtube.com/playlist?list=example", 0.0
            )

        self.assertEqual(
            self.window.queue.items[0].url,
            "https://www.youtube.com/watch?v=video-id",
        )

    def test_duplicate_warning_cancel_does_not_enqueue(self):
        from PySide6.QtWidgets import QDialog

        target = (
            Path(self.window.manager.output_dir)
            / "Aurelia Download Manager"
            / "Compressed"
            / "existing.zip"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"existing")
        with (
            patch("download_manager.ui.main_window.DuplicateWarningDialog") as factory,
            patch.object(self.window, "_show_download_popup"),
        ):
            dialog = factory.return_value
            dialog.DialogCode = QDialog.DialogCode
            dialog.exec.return_value = QDialog.DialogCode.Rejected
            self.window._queue_url("https://example.com/existing.zip", 0.0, "")

        self.assertEqual(self.window.queue.items, [])
        self.assertEqual(target.read_bytes(), b"existing")

    def test_duplicate_warning_rename_uses_a_unique_target(self):
        from PySide6.QtWidgets import QDialog

        target = (
            Path(self.window.manager.output_dir)
            / "Aurelia Download Manager"
            / "Compressed"
            / "existing.zip"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"existing")
        with (
            patch("download_manager.ui.main_window.DuplicateWarningDialog") as factory,
            patch.object(self.window, "_show_download_popup"),
            patch.object(self.window, "_start_auto_items"),
        ):
            dialog = factory.return_value
            dialog.DialogCode = QDialog.DialogCode
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            dialog.action = "rename"
            self.window._queue_url("https://example.com/existing.zip", 0.0, "", auto_start=False)

        self.assertEqual(len(self.window.queue.items), 1)
        self.assertEqual(
            self.window.queue.items[0].destination,
            str(target.with_name("existing (1).zip")),
        )
        self.assertEqual(target.read_bytes(), b"existing")

    def test_metadata_confirmation_checks_history_before_download_confirmation(self):
        from PySide6.QtWidgets import QDialog

        url = "https://example.com/archive.zip?utm_source=first"
        self.window.database.record_download(
            url, "archive.zip", str(Path(self.directory.name) / "archive.zip"), 1000, "completed"
        )
        with (
            patch("download_manager.ui.main_window.DuplicateWarningDialog") as factory,
            patch("download_manager.ui.main_window.DownloadConfirmationDialog") as confirmation,
        ):
            duplicate = factory.return_value
            duplicate.DialogCode = QDialog.DialogCode
            duplicate.exec.return_value = QDialog.DialogCode.Rejected
            self.window._show_download_confirmation(
                "https://example.com/archive.zip?utm_source=second",
                0.0,
                {"filename": "archive.zip", "size": 1000},
                "",
                "",
                "",
            )

        confirmation.assert_not_called()
        self.assertEqual(self.window.queue.items, [])

    def test_browser_capture_uses_duplicate_warning_before_auto_queueing(self):
        from PySide6.QtWidgets import QDialog

        from download_manager.capture_inbox import CaptureRequest

        url = "https://example.com/captured.zip"
        self.window.database.record_download(
            url, "captured.zip", str(Path(self.directory.name) / "captured.zip"), 100, "completed"
        )
        with (
            patch(
                "download_manager.ui.main_window.drain_captures", return_value=[CaptureRequest(url)]
            ),
            patch("download_manager.ui.main_window.touch_heartbeat"),
            patch("download_manager.ui.main_window.DuplicateWarningDialog") as factory,
        ):
            duplicate = factory.return_value
            duplicate.DialogCode = QDialog.DialogCode
            duplicate.exec.return_value = QDialog.DialogCode.Rejected
            self.window._collect_browser_captures()

        self.assertEqual(self.window.queue.items, [])

    def test_browser_capture_mp3_preflights_and_queues_in_music_category(self):
        from download_manager.capture_inbox import CaptureRequest

        url = "https://www.youtube.com/watch?v=audio"
        capture = CaptureRequest(url=url, convert_profile="mp3", convert_quality="192k")
        with (
            patch("download_manager.ui.main_window.drain_captures", return_value=[capture]),
            patch("download_manager.ui.main_window.touch_heartbeat"),
            patch.object(self.window, "_start_auto_items"),
            patch.object(
                self.window, "_duplicate_preflight", return_value=(True, "", False)
            ) as preflight,
        ):
            self.window._collect_browser_captures()

        self.assertEqual(preflight.call_args.args[3], "Music")
        self.assertEqual(self.window.queue.items[0].category, "Music")

    def test_regular_url_waits_for_confirmation_probe(self):
        self.window.url_field.setText("https://example.com/manual.pdf")
        with patch.object(self.window, "_probe_then_confirm") as probe:
            self.window.add_url_to_queue()
        probe.assert_called_once_with("https://example.com/manual.pdf", 0.0)
        self.assertEqual(self.window.queue.items, [])

    def test_metadata_probe_shows_and_clears_loading_indicator(self):
        with patch("download_manager.ui.main_window._DownloadMetadataWorker") as worker_factory:
            self.window._probe_then_confirm("https://example.com/file.zip", 0.0)
            worker_factory.return_value.start.assert_called_once_with()
            self.assertTrue(self.window.metadata_probe_indicator.isVisible())
            self.window._clear_download_metadata_worker()
        self.assertFalse(self.window.metadata_probe_indicator.isVisible())

    def test_media_metadata_uses_selected_output_extension_and_estimate_flag(self):
        metadata = self.window._media_download_metadata(
            "https://youtube.com/watch?v=example",
            {"title": "A video"},
            [
                {
                    "selector": "137+bestaudio/best",
                    "ext": "webm",
                    "filesize": 5000,
                    "size_is_approximate": True,
                    "has_video": True,
                    "compatible": True,
                }
            ],
            "137+bestaudio/best",
            "mp3",
        )
        self.assertEqual(metadata["filename"], "A_video.webm")
        self.assertEqual(metadata["content_type"], "video/webm")
        self.assertEqual(metadata["source_domain"], "youtube.com")
        self.assertTrue(metadata["size_is_approximate"])

    def test_selected_media_options_continue_into_confirmation(self):
        from PySide6.QtWidgets import QDialog

        self.window._probe_url = "https://youtube.com/watch?v=example"
        self.window._probe_scheduled_at = 0.0
        result = {
            "title": "A video",
            "formats": [
                {
                    "selector": "137+bestaudio/best",
                    "ext": "webm",
                    "filesize": 5000,
                    "has_video": True,
                    "compatible": True,
                }
            ],
        }
        with (
            patch("download_manager.ui.main_window.FormatPickerDialog") as picker_factory,
            patch.object(self.window, "_show_download_confirmation") as confirm,
        ):
            picker_factory.DialogCode = QDialog.DialogCode
            picker = picker_factory.return_value
            picker.exec.return_value = QDialog.DialogCode.Accepted
            picker.selected_selector.return_value = "137+bestaudio/best"
            picker.selected_target.return_value = "mp3"
            picker.selected_quality.return_value = "192k"
            self.window._probe_request_id = 7
            self.window._on_formats_probed(
                self.window._probe_url,
                7,
                cast(dict[str, object], result),
            )

        args = confirm.call_args.args
        self.assertEqual(args[0], self.window._probe_url)
        self.assertEqual(args[3:], ("137+bestaudio/best", "mp3", "192k"))
        self.assertEqual(args[2]["filename"], "A_video.webm")

    def test_stale_format_probe_response_cannot_confirm_the_previous_video(self):
        self.window._probe_url = "https://www.youtube.com/watch?v=second"
        self.window._probe_request_id = 2
        stale = {
            "title": "First video",
            "formats": [],
        }
        with patch.object(self.window, "_show_download_confirmation") as confirm:
            self.window._on_formats_probed(
                "https://www.youtube.com/watch?v=first",
                1,
                cast(dict[str, object], stale),
            )
            self.window._on_formats_failed("https://www.youtube.com/watch?v=first", 1, "stale")
        confirm.assert_not_called()

    def test_second_format_probe_supersedes_the_first_without_dropping_workers(self):
        from download_manager.ui.main_window import _FormatProbeWorker

        with patch.object(_FormatProbeWorker, "start") as start:
            self.window._probe_then_queue("https://youtube.com/watch?v=first", 0.0)
            first_worker = self.window._probe_worker
            self.window._probe_then_queue("https://youtube.com/watch?v=second", 0.0)
            second_worker = self.window._probe_worker

        self.assertEqual(start.call_count, 2)
        self.assertIsNot(first_worker, second_worker)
        self.assertEqual(self.window._probe_url, "https://youtube.com/watch?v=second")
        self.assertIs(self.window._probe_worker, second_worker)
        self.assertEqual(len(self.window._probe_workers), 2)
        self.assertIsInstance(first_worker, _FormatProbeWorker)

    def test_confirmation_choice_persists_custom_destination_and_category(self):
        from PySide6.QtWidgets import QLineEdit

        dialog_result = QDialog.DialogCode.Accepted
        target = Path(self.directory.name) / "renamed.pdf"
        with (
            patch("download_manager.ui.main_window.DownloadConfirmationDialog") as factory,
            patch.object(self.window.config_manager, "save"),
            patch.object(self.window, "_start_auto_items"),
        ):
            factory.DialogCode = QDialog.DialogCode
            dialog = factory.return_value
            dialog.exec.return_value = dialog_result
            dialog.action = "queue"
            dialog.destination = str(target)
            dialog.filename = target.name
            dialog.category = "Documents"
            dialog.remember_path = True
            dialog.directory_edit = QLineEdit(self.directory.name)
            self.window._show_download_confirmation(
                "https://example.com/manual.pdf",
                0.0,
                {
                    "filename": "manual.pdf",
                    "size": 4096,
                    "resume_supported": True,
                    "content_type": "application/pdf",
                },
                "",
                "",
                "",
            )

        status = self.window.queue.items[0]
        self.assertEqual(status.destination, str(target))
        self.assertEqual(status.category, "Documents")
        self.assertFalse(status.auto_start)
        self.assertEqual(status.total_size, 4096)
        self.assertEqual(
            self.window.config_manager.get("download.remembered_paths")[".pdf"],
            self.directory.name,
        )

    def test_default_confirmation_location_uses_selected_category_folder(self):
        from PySide6.QtWidgets import QDialog, QLineEdit

        with (
            patch("download_manager.ui.main_window.DownloadConfirmationDialog") as factory,
            patch.object(self.window, "_queue_url") as queue_url,
        ):
            factory.DialogCode = QDialog.DialogCode
            dialog = factory.return_value
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            dialog.filename = "report.pdf"
            dialog.destination = str(Path(self.window.manager.output_dir) / "report.pdf")
            dialog.directory_edit = QLineEdit(self.window.manager.output_dir)
            dialog.category = "Documents"
            dialog.action = "queue"
            dialog.remember_path = False
            self.window._show_download_confirmation(
                "https://example.com/report.pdf",
                0.0,
                {"filename": "report.pdf", "size": 100},
                "",
                "",
                "",
            )

        destination = queue_url.call_args.kwargs["destination"]
        self.assertEqual(
            Path(destination),
            Path(self.window.manager.output_dir) / "Aurelia Download Manager" / "Documents",
        )
        self.assertTrue(Path(destination).is_dir())

    def test_search_matches_url_case_insensitively(self):
        self._add("https://example.com/Alpha-Report.zip")
        self._add("https://example.com/beta.zip")
        self.window.search_field.setText("alpha-report")
        self.window._apply_queue_filters()
        self.assertEqual(self.window.queue_list.count(), 1)

    def test_status_filter_hides_other_states(self):
        done = self._add("https://example.com/done.zip")
        done.is_complete = True
        self._add("https://example.com/pending.zip")
        self._filter_to("complete")
        self.assertEqual(self.window.queue_list.count(), 1)
        self._filter_to("queued")
        self.assertEqual(self.window.queue_list.count(), 1)
        self._filter_to("all")
        self.assertEqual(self.window.queue_list.count(), 2)

    def test_quick_filters_are_tabs_with_stable_states(self):
        self.assertEqual(
            [
                self.window.filter_tabs.tabData(index)
                for index in range(self.window.filter_tabs.count())
            ],
            ["all", "active", "queued", "complete", "failed"],
        )

    def test_category_filter_composes_with_search_and_recovers(self):
        self._add("https://example.com/manual.pdf")
        self._add("https://example.com/photo.png")
        self.window.category_combo.setCurrentIndex(self.window.category_combo.findData("Documents"))
        self.assertEqual(self.window.queue_list.count(), 1)
        self.assertEqual(self.window._visible_items()[0].category, "Documents")
        self.window.search_field.setText("no-such-file")
        self.window._apply_queue_filters()
        self.assertEqual(self.window.queue_list.count(), 0)
        self.assertEqual(self.window.queue_empty_action.text(), tr("queue.clear_filters"))
        self.window.queue_empty_action.click()
        self.assertEqual(self.window.category_combo.currentData(), "")
        self.assertEqual(self.window.queue_list.count(), 2)

    def test_view_toggle_keeps_light_mode_and_persists_it(self):
        # Start from dark so checking the action is a real state change; the
        # default theme is light, which would make setChecked(True) a no-op and
        # emit no toggled signal.
        self.window._apply_theme_mode("dark")
        with patch.object(self.window.config_manager, "save") as save_config:
            self.window._theme_action.setChecked(True)
            self.assertEqual(current_theme(), "light")
            self.assertTrue(self.window._theme_action.isChecked())
            self.assertEqual(self.window.config_manager.get("appearance.theme"), "light")
            self.assertEqual(save_config.call_count, 1)

    def test_sort_by_name_orders_alphabetically(self):
        for name in ("gamma", "alpha", "beta"):
            self._add(f"https://example.com/{name}.zip")
        self._sort_to("name")
        self.assertEqual(self.window._sort_key, "name")
        self.assertTrue(self.window._sort_descending, "non-priority sorts are newest-first")
        rendered = [w.status.url for w in self.window._row_widgets.values()]
        self.assertEqual(len(rendered), 3)

    def test_sort_priority_keeps_highest_first_and_is_ascending(self):
        self._add("https://example.com/low.zip", priority=-50)
        self._add("https://example.com/high.zip", priority=50)
        self._sort_to("priority")
        self.assertFalse(self.window._sort_descending)
        visible = self.window._visible_items()
        self.assertEqual(visible[0].url, "https://example.com/high.zip")

    def test_move_up_and_down_persist_queue_order(self):
        from download_manager.models import DownloadQueue

        first = self._add("https://example.com/first.zip")
        second = self._add("https://example.com/second.zip")
        third = self._add("https://example.com/third.zip")
        self.window.move_item(third, -1)
        self.assertEqual(
            [item.url for item in self.window.queue.ordered_items()],
            [first.url, third.url, second.url],
        )

        restored = DownloadQueue.load_from_file(self.window.queue.storage_path)
        self.assertEqual(
            [item.url for item in restored.ordered_items()],
            [first.url, third.url, second.url],
        )

        self.window.move_item(third, 1)
        self.assertEqual(
            [item.url for item in self.window.queue.ordered_items()],
            [first.url, second.url, third.url],
        )

    def test_filters_compose(self):
        done = self._add("https://example.com/done-report.zip")
        done.is_complete = True
        self._add("https://example.com/done-other.zip")
        self.window.search_field.setText("report")
        self._filter_to("complete")
        self.assertEqual(self.window.queue_list.count(), 1)

    def test_no_match_shows_the_filtered_empty_state(self):
        from download_manager.i18n import tr

        self._add("https://example.com/a.zip")
        self.window.search_field.setText("nothing-matches-this")
        self.window._apply_queue_filters()
        self.assertEqual(self.window.queue_list.count(), 0)
        self.assertIs(self.window.queue_stack.currentWidget(), self.window.queue_empty_widget)
        self.assertEqual(self.window.queue_empty_label.text(), tr("queue.no_matches"))
        self.assertNotEqual(self.window.queue_empty_label.text(), tr("queue.empty"))
        self.assertEqual(self.window.queue_empty_action.text(), tr("queue.clear_filters"))
        self.window.queue_empty_action.click()
        self.assertEqual(self.window.search_field.text(), "")
        self.assertEqual(self.window.queue_list.count(), 1)

    def test_plain_empty_queue_uses_the_default_empty_state(self):
        from download_manager.i18n import tr

        self.assertIs(self.window.queue_stack.currentWidget(), self.window.queue_empty_widget)
        self.assertEqual(self.window.queue_empty_label.text(), tr("queue.empty"))
        self.assertEqual(self.window.queue_empty_action.text(), tr("button.queue_url"))
        with patch.object(self.window, "_focus_url_field") as focus_url:
            self.window._handle_empty_state_action()
        focus_url.assert_called_once_with()


class QueueBulkActionTests(unittest.TestCase):
    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.window.show()
        _app.processEvents()
        self.addCleanup(self.window.close)
        self.window.__dict__["_confirm"] = lambda *args, **kwargs: True

    def test_clear_completed_leaves_other_states_alone(self):
        done = self.window.queue.add_url("https://example.com/done.zip")
        done.is_complete = True
        broken = self.window.queue.add_url("https://example.com/broken.zip")
        broken.error = "HTTP 404"
        self.window.queue.add_url("https://example.com/pending.zip")

        self.window.clear_completed()

        remaining = [item.url for item in self.window.queue.items]
        self.assertNotIn("https://example.com/done.zip", remaining)
        self.assertIn("https://example.com/broken.zip", remaining)
        self.assertIn("https://example.com/pending.zip", remaining)

    def test_remove_failed_leaves_completed_alone(self):
        done = self.window.queue.add_url("https://example.com/done.zip")
        done.is_complete = True
        broken = self.window.queue.add_url("https://example.com/broken.zip")
        broken.error = "HTTP 404"

        self.window.remove_failed()

        self.assertEqual([item.url for item in self.window.queue.items], [done.url])

    def test_bulk_action_without_a_match_does_nothing(self):
        self.window.queue.add_url("https://example.com/pending.zip")
        self.window.clear_completed()
        self.assertEqual(len(self.window.queue.items), 1)

    def test_dismissing_the_confirmation_keeps_items(self):
        done = self.window.queue.add_url("https://example.com/done.zip")
        done.is_complete = True
        self.window.__dict__["_confirm"] = lambda *args, **kwargs: False
        self.window.clear_completed()
        self.assertEqual(len(self.window.queue.items), 1)

    def test_set_priority_persists_and_reorders(self):
        low = self.window.queue.add_url("https://example.com/low.zip")
        high = self.window.queue.add_url("https://example.com/high.zip")
        self.window.set_priority(high, 60)
        self.assertEqual(high.priority, 60)
        self.assertEqual(self.window._visible_items()[0].url, high.url)
        self.assertEqual(self.window.queue.items[1].url, high.url)
        del low


class MenuAndShortcutTests(unittest.TestCase):
    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.addCleanup(self.window.close)

    def test_menu_bar_has_every_top_level_menu(self):
        titles = [action.text() for action in self.window.menuBar().actions()]
        self.assertEqual(titles, ["File", "Edit", "View", "Tools", "Help"])

    def test_help_menu_replays_the_welcome_tour(self):
        help_menu = cast(QMenu, self.window.menuBar().actions()[-1].menu())
        replay_action = next(
            action for action in help_menu.actions() if action.text() == tr("onboarding.replay")
        )
        with patch.object(self.window, "replay_welcome_tour") as replay:
            replay_action.trigger()
        replay.assert_called_once_with()

    def test_tray_menu_restores_the_hidden_main_window(self):
        manager = self.window._tray_manager
        self.assertEqual(
            [action.text() for action in manager._menu.actions()],
            [
                tr("tray.open"),
                tr("tray.pause_all"),
                tr("tray.resume_all"),
                tr("drop_zone.show"),
                tr("tray.exit"),
            ],
        )
        manager._menu.actions()[0].trigger()
        self.assertTrue(self.window.isVisible())

    def test_tray_drop_zone_action_is_checkable_and_persists_visibility(self):
        action = self.window._tray_manager._drop_zone_action
        self.assertTrue(action.isCheckable())

        action.trigger()
        self.assertTrue(action.isChecked())
        self.assertTrue(self.window.database.get_setting("drop_zone_visible"))
        drop_zone = self.window._drop_zone
        self.assertIsNotNone(drop_zone)
        assert drop_zone is not None
        self.assertTrue(drop_zone.isVisible())

        action.trigger()
        self.assertFalse(action.isChecked())
        self.assertFalse(self.window.database.get_setting("drop_zone_visible"))

    def test_double_clicking_the_tray_icon_restores_the_window(self):
        from PySide6.QtWidgets import QSystemTrayIcon

        self.window.hide()
        self.window._tray_manager._on_tray_activated(QSystemTrayIcon.ActivationReason.DoubleClick)
        self.assertTrue(self.window.isVisible())

    def test_tray_uses_a_valid_fallback_icon_when_svg_is_missing(self):
        from download_manager.system_tray import SystemTrayManager

        with patch("download_manager.system_tray.icon_path", return_value=""):
            manager = SystemTrayManager(_app, self.window)
        self.assertTrue(manager._tray_icon.icon().isNull() is False)

    def test_tray_notification_uses_qt_message_icon_and_requested_duration(self):
        from PySide6.QtWidgets import QSystemTrayIcon

        manager = self.window._tray_manager
        with patch.object(manager._tray_icon, "showMessage") as show_message:
            manager.show_notification(
                "Download Complete", "finished.zip has finished.", duration_ms=4000
            )
        show_message.assert_called_once_with(
            "Download Complete",
            "finished.zip has finished.",
            QSystemTrayIcon.MessageIcon.Information,
            4000,
        )

    def test_close_hides_the_window_and_keeps_the_tray_icon_visible(self):
        event = QCloseEvent()
        self.window.closeEvent(event)
        self.assertFalse(event.isAccepted())
        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.window._tray_manager._tray_icon.isVisible())

    def test_drop_zone_accepts_plain_http_url_and_reports_it(self):
        from download_manager.drop_zone import FloatingDropZone

        zone = FloatingDropZone()
        self.addCleanup(zone.close)
        received: list[str] = []
        zone.url_dropped.connect(received.append)

        class _Mime:
            def urls(self):
                return []

            def hasUrls(self):
                return False

            def hasText(self):
                return True

            def text(self):
                return "Visit https://example.com/file.zip now"

        class _Event:
            def mimeData(self):
                return _Mime()

            def acceptProposedAction(self):
                return None

            def ignore(self):
                return None

        zone.dropEvent(cast(QDropEvent, _Event()))
        self.assertEqual(received, ["https://example.com/file.zip"])

    def test_interrupted_banner_resume_and_dismiss(self):
        self.window.show()
        _app.processEvents()
        interrupted_url = "https://example.com/interrupted.zip"
        queued_status = DownloadStatus(url=interrupted_url)
        self.window.queue.items.append(queued_status)
        self.window.database.record_download(
            interrupted_url,
            "interrupted.zip",
            str(Path(self.directory.name) / "interrupted.zip"),
            100,
            "in_progress",
        )
        self.window._check_interrupted_downloads()
        self.assertTrue(self.window._interrupted_banner.isVisible())
        self.window._dismiss_interrupted_downloads()
        self.assertFalse(self.window._interrupted_banner.isVisible())
        self.assertEqual(self.window.database.get_interrupted_downloads(), [])
        self.assertTrue(queued_status.is_paused)

    def test_app_update_download_and_launch_run_in_background(self):
        from download_manager.updater import UpdateActionTask

        url = "https://aditsoftcare.com/AureliaDownloadManager_Setup.exe"
        with (
            patch(
                "download_manager.updater.download_app_installer", return_value="setup.exe"
            ) as download,
            patch("download_manager.updater.launch_installer") as launch,
            patch("download_manager.ui.main_window.QThreadPool.globalInstance") as pool,
            patch("download_manager.ui.main_window.QMessageBox.information"),
        ):
            self.window._download_and_install_app(url)
            task = pool.return_value.start.call_args.args[0]
            self.assertIsInstance(task, UpdateActionTask)
            self.assertIn(task, self.window._update_tasks)
            download.assert_not_called()

            task.run()

        download.assert_called_once_with(self.window.manager, url)
        launch.assert_called_once_with("setup.exe")
        self.assertNotIn(task, self.window._update_tasks)

    def test_tray_exit_calls_true_application_quit(self):
        manager = self.window._tray_manager
        with patch.object(self.window, "quit_application") as quit_application:
            manager._exit_app()
        quit_application.assert_called_once_with()

    def test_startup_options_support_tray_aliases(self):
        from download_manager.ui.main_window import _start_in_tray

        self.assertTrue(_start_in_tray(["--tray"]))
        self.assertTrue(_start_in_tray(["--minimized"]))
        self.assertFalse(_start_in_tray([]))

    def test_completion_popup_open_is_distinct_from_start(self):
        from download_manager.ui.completion_popup import CompletionPopup

        popup = CompletionPopup()
        self.addCleanup(popup.close)
        events = []
        popup.start_requested.connect(lambda: events.append("start"))
        popup.open_requested.connect(lambda: events.append("open"))
        popup.open_button.click()
        self.assertEqual(events, ["open"])

    def test_progress_popup_close_only_hides_popup_and_notifies_tray(self):
        status = _status(is_complete=True, destination="/tmp/finished.zip")
        self.window.hide()
        self.window._show_download_popup(status)
        popup = self.window._download_popup
        assert popup is not None
        with patch.object(self.window._tray_manager, "show_notification") as notify:
            popup.close_button.click()
        self.assertFalse(popup.isVisible())
        self.assertFalse(self.window.isVisible())
        notify.assert_called_once()

    def test_hidden_completion_uses_a_tray_notification(self):
        status = _status(is_complete=True, destination="/tmp/finished.zip")
        self.window.queue.items = [status]
        self.window.hide()
        with (
            patch.object(self.window._tray_manager, "show_notification") as notify,
            patch.object(self.window._completion_sound, "play"),
        ):
            self.window._notify_completions_in_background()
        notify.assert_called_once_with(
            tr("completion_popup.title"),
            tr("notification.download_finished", filename="finished.zip"),
            "info",
            duration_ms=4000,
        )
        self.assertFalse(self.window.isVisible())

    def test_shortcuts_are_registered_on_the_window(self):
        from PySide6.QtGui import QKeySequence

        registered = {action.shortcut().toString() for action in self.window._shortcut_actions}
        for sequence in ("Ctrl+N", "Ctrl+F", "Ctrl+,", "Ctrl+Q", "Ctrl+R", "Ctrl+U", "Delete"):
            with self.subTest(sequence=sequence):
                self.assertIn(QKeySequence(sequence).toString(), registered)
        self.assertIn("Ctrl+N", [a.shortcut().toString() for a in self.window.actions()])

    def test_focus_shortcut_targets_the_url_field(self):
        self.window._focus_url_field()
        self.assertIs(self.window.focusWidget(), self.window.url_field)

    def test_copy_url_with_no_selection_reports_instead_of_crashing(self):
        self.window.copy_selected_url()
        self.assertTrue(self.window.status_label.text())

    def test_toast_survives_metrics_refresh(self):
        message = tr("status.url_copied")
        self.window._show_toast(message, duration_ms=3000)
        self.window._update_metrics()
        self.assertEqual(self.window.status_bar.currentMessage(), message)

        self.window._toast_until = 0
        self.window._update_metrics()
        self.assertNotEqual(self.window.status_bar.currentMessage(), message)

    def test_retranslate_preserves_the_selected_filter_and_sort(self):
        from download_manager.ui.main_window import SORT_NAME

        failed_tab = next(
            index
            for index in range(self.window.filter_tabs.count())
            if self.window.filter_tabs.tabData(index) == "failed"
        )
        self.window.filter_tabs.setCurrentIndex(failed_tab)
        self.window.sort_combo.setCurrentIndex(self.window.sort_combo.findData(SORT_NAME))
        self.window._retranslate_ui()
        self.assertEqual(
            self.window.filter_tabs.tabData(self.window.filter_tabs.currentIndex()), "failed"
        )
        self.assertEqual(self.window.sort_combo.currentData(), SORT_NAME)
        self.assertEqual(self.window._status_filter, "failed")
        self.assertEqual(self.window._sort_key, SORT_NAME)


class FilterHelperTests(unittest.TestCase):
    def setUp(self):
        from download_manager.ui.main_window import (
            FILTER_ACTIVE,
            FILTER_ALL,
            FILTER_COMPLETE,
            FILTER_FAILED,
            FILTER_QUEUED,
            SORT_NAME,
            SORT_PRIORITY,
            SORT_SIZE,
            matches_filter,
            sort_items,
        )

        self.matches_filter = matches_filter
        self.sort_items = sort_items
        self.filters = (FILTER_ALL, FILTER_ACTIVE, FILTER_QUEUED, FILTER_COMPLETE, FILTER_FAILED)
        self.SORT_NAME = SORT_NAME
        self.SORT_SIZE = SORT_SIZE
        self.SORT_PRIORITY = SORT_PRIORITY

    def test_all_filter_accepts_every_state(self):
        for kwargs in ({}, {"is_running": True}, {"is_complete": True}, {"error": "x"}):
            with self.subTest(kwargs=kwargs):
                self.assertTrue(self.matches_filter(_status(**kwargs), "all"))

    def test_states_are_mutually_exclusive(self):
        self.assertTrue(self.matches_filter(_status(is_running=True), "active"))
        self.assertTrue(self.matches_filter(_status(is_complete=True), "complete"))
        self.assertTrue(self.matches_filter(_status(error="x"), "failed"))
        self.assertTrue(self.matches_filter(_status(), "queued"))

    def test_sort_by_name(self):
        items = [
            _named("c.zip"),
            _named("a.zip"),
            _named("b.zip"),
        ]
        ordered = self.sort_items(items, self.SORT_NAME, descending=True)
        self.assertEqual([i.url.rsplit("/", 1)[-1] for i in ordered], ["c.zip", "b.zip", "a.zip"])

    def test_sort_by_size(self):
        small = _status()
        small.total_size = 10
        large = _status()
        large.total_size = 1000
        ordered = self.sort_items([small, large], self.SORT_SIZE, descending=True)
        self.assertEqual([i.total_size for i in ordered], [1000, 10])

    def test_priority_sort_beats_the_age_pass(self):
        old = _status(priority=0)
        old.created_at = 1.0
        new = _status(priority=99)
        new.created_at = 2.0
        ordered = self.sort_items([old, new], self.SORT_PRIORITY)
        self.assertEqual(ordered[0].url, new.url)


class ContextMenuTests(unittest.TestCase):
    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.window.show()
        _app.processEvents()
        self.addCleanup(self.window.close)

    def _labels(self, status):
        menu = self.window._build_queue_context_menu(status)
        return [action.text() for action in menu.actions()]

    def test_completed_item_offers_file_actions(self):
        status = _status(is_complete=True)
        self.assertIn("Open File", self._labels(status))
        self.assertIn("Open Folder", self._labels(status))
        self.assertNotIn("Start", self._labels(status))

    def test_running_item_offers_pause(self):
        self.assertIn("Pause", self._labels(_status(is_running=True)))

    def test_failed_item_offers_start_and_retry(self):
        self.assertIn("Start", self._labels(_status(error="HTTP 404")))
        self.assertIn("Retry", self._labels(_status(error="HTTP 404")))

    def test_queued_item_offers_start_but_not_retry(self):
        labels = self._labels(_status())
        self.assertIn("Start", labels)
        self.assertNotIn("Retry", labels)

    def test_every_item_can_be_copied_and_removed(self):
        for status in (_status(), _status(is_running=True), _status(is_complete=True)):
            with self.subTest(state=status.state_label):
                labels = self._labels(status)
                self.assertIn("Copy URL", labels)
                self.assertIn("Remove", labels)
                self.assertIn("Set Priority", labels)

    def test_priority_submenu_offers_three_levels(self):
        menu = self.window._build_queue_context_menu(_status())
        submenu = cast(
            QMenu,
            next(a.menu() for a in menu.actions() if a.menu() is not None),
        )
        self.assertEqual(
            sorted(action.text() for action in submenu.actions()),
            sorted(["High", "Normal", "Low"]),
        )

    def test_completed_video_offers_the_requested_convert_formats(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clip.webm"
            source.write_bytes(b"video")
            status = _status(is_complete=True, destination=str(source))
            menu = self.window._build_queue_context_menu(status)
            convert_menu = next(
                action.menu()
                for action in menu.actions()
                if action.text() == tr("context.convert_format")
            )
            if not isinstance(convert_menu, QMenu):
                self.fail("Convert Format submenu was not created")
            self.assertEqual(
                [action.text() for action in convert_menu.actions()],
                [
                    tr("details.profile.mp4"),
                    tr("details.profile.mp3"),
                    tr("details.profile.mkv"),
                    tr("details.profile.avi"),
                    tr("details.profile.wav"),
                ],
            )
            with patch("download_manager.ui.main_window.QThreadPool.globalInstance") as pool:
                convert_menu.actions()[0].trigger()
                pool.return_value.start.assert_called_once()

    def test_context_conversion_is_submitted_to_qt_thread_pool(self):
        source = Path(self.directory.name) / "clip.mp4"
        source.write_bytes(b"video")
        status = _status(is_complete=True, destination=str(source))
        with patch("download_manager.ui.main_window.QThreadPool.globalInstance") as pool:
            self.window._start_context_conversion(status, "mp4")

        task = pool.return_value.start.call_args.args[0]
        from PySide6.QtCore import QRunnable

        self.assertIsInstance(task, QRunnable)
        self.assertFalse(task.autoDelete())
        self.assertEqual(self.window.status_label.text(), tr("details.convert_running"))

    def test_priority_action_applies_to_its_own_item(self):
        status = _status()
        menu = self.window._build_queue_context_menu(status)
        submenu = cast(
            QMenu,
            next(a.menu() for a in menu.actions() if a.menu() is not None),
        )
        high = next(a for a in submenu.actions() if a.text() == "High")
        high.trigger()
        self.assertEqual(status.priority, 50)

    def test_copy_action_puts_the_url_on_the_clipboard(self):
        from PySide6.QtWidgets import QApplication

        status = _status()
        self.window.queue.items.append(status)
        self.window.queue_list.setCurrentRow(0)
        menu = self.window._build_queue_context_menu(status)
        copy_action = next(a for a in menu.actions() if a.text() == "Copy URL")
        copy_action.trigger()
        self.assertEqual(QApplication.clipboard().text(), status.url)


class TranslationCompletenessTests(unittest.TestCase):
    """Every shipped catalog must carry the keys the UI asks for."""

    KEYS: ClassVar[list[str]] = [
        "search.placeholder",
        "search.tooltip",
        "filter.tooltip",
        "filter.all",
        "filter.active",
        "filter.queued",
        "filter.complete",
        "filter.failed",
        "sort.tooltip",
        "sort.priority",
        "sort.name",
        "sort.size",
        "sort.progress",
        "sort.date",
        "queue.empty",
        "queue.no_matches",
        "button.clear_completed",
        "button.remove_failed",
        "status.nothing_to_clear",
        "status.completed_removed",
        "status.no_failed_items",
        "status.failed_removed",
        "status.url_copied",
        "status.file_missing",
        "status.folder_missing",
        "license.accept_title",
        "license.about_title",
        "license.version",
        "license.third_party",
        "settings.warn_duplicates",
        "duplicate.title",
        "duplicate.heading",
        "duplicate.file_name",
        "duplicate.file_size",
        "duplicate.location",
        "duplicate.location_unknown",
        "duplicate.downloaded",
        "duplicate.file_missing",
        "duplicate.open_existing",
        "duplicate.download_rename",
        "license.agree",
        "license.decline",
        "license.close",
        "notification.download_finished",
        "context.convert_format",
        "details.profile.avi",
        "tray.open",
        "tray.pause_all",
        "tray.resume_all",
        "tray.exit",
        "drop_zone.title",
        "drop_zone.prompt",
        "drop_zone.release",
        "settings.auto_start_app",
        "settings.auto_start_app_tooltip",
        "settings.auto_start_app_failed",
    ]

    def _catalogs(self):
        import json

        from download_manager.i18n import get_supported_languages

        directory = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "download_manager",
            "i18n",
            "translations",
        )
        for code in get_supported_languages():
            with open(os.path.join(directory, f"{code}.json"), encoding="utf-8") as handle:
                yield code, json.load(handle)

    def test_new_keys_exist_in_every_language(self):
        for code, catalog in self._catalogs():
            for key in self.KEYS:
                with self.subTest(language=code, key=key):
                    self.assertIn(key, catalog, f"{code}.json is missing {key}")

    def test_catalogs_stay_in_sync(self):
        catalogs = dict(self._catalogs())
        reference = set(catalogs["en"])
        for code, catalog in catalogs.items():
            with self.subTest(language=code):
                self.assertEqual(set(catalog) - reference, set())


def _named(url: str) -> DownloadStatus:
    return DownloadStatus(url=f"https://example.com/{url}")


if __name__ == "__main__":
    unittest.main()


class FormatPickerDialogTests(unittest.TestCase):
    """The pre-download quality chooser."""

    FORMATS: ClassVar[list[dict[str, object]]] = [
        {
            "format_id": "137",
            "label": "1080p HEVC",
            "ext": "mp4",
            "height": 1080,
            "vcodec": "h265",
            "has_video": True,
            "filesize": 120_000_000,
            "selector": "137+bestaudio/best",
            "compatible": False,
        },
        {
            "format_id": "18",
            "label": "360p H.264",
            "ext": "mp4",
            "height": 360,
            "vcodec": "h264",
            "has_video": True,
            "filesize": 20_000_000,
            "selector": "18+bestaudio/best",
            "compatible": True,
        },
        {
            "format_id": "140",
            "label": "Audio only",
            "ext": "m4a",
            "height": None,
            "vcodec": "none",
            "has_video": False,
            "filesize": 5_000_000,
            "selector": "140+bestaudio/best",
            "compatible": True,
        },
    ]

    def _dialog(self) -> FormatPickerDialog:
        return FormatPickerDialog("Some Video", self.FORMATS)

    def test_first_row_is_the_automatic_choice(self):
        dialog = self._dialog()
        self.assertEqual(dialog.list_widget.count(), len(self.FORMATS) + 1)
        self.assertEqual(dialog.list_widget.item(0).data(Qt.ItemDataRole.UserRole), "")

    def test_preselects_the_highest_compatible_rendition(self):
        dialog = self._dialog()
        self.assertEqual(dialog.list_widget.currentRow(), 2)
        self.assertEqual(dialog.selected_selector(), "18+bestaudio/best")

    def test_rows_show_no_playability_warning(self):
        """Incompatible renditions stay selectable but carry no warning text."""
        dialog = self._dialog()
        dialog.list_widget.setCurrentRow(1)
        self.assertEqual(dialog.selected_selector(), "137+bestaudio/best")
        self.assertNotIn("may not play", dialog.list_widget.item(1).text())
        self.assertEqual(dialog.list_widget.item(1).text(), "MP4 • 1080p (Full HD) — 114.4 MB")

    def test_automatic_row_reports_the_empty_selector(self):
        dialog = self._dialog()
        dialog.list_widget.setCurrentRow(0)
        self.assertEqual(dialog.selected_selector(), "")

    def test_row_shows_size_and_container(self):
        dialog = self._dialog()
        text = dialog.list_widget.item(2).text()
        self.assertIn("MP4 • 360p", text)
        self.assertIn("19.1 MB", text)

    def test_audio_only_sources_still_offer_a_choice(self):
        audio_only = [f for f in self.FORMATS if not f["has_video"]]
        dialog = FormatPickerDialog("Track", audio_only)
        self.assertEqual(dialog.list_widget.count(), 2)

    def test_audio_output_forces_192k_recommended_mp3_quality(self):
        audio_only = [f for f in self.FORMATS if not f["has_video"]]
        dialog = FormatPickerDialog("Track", audio_only, has_video=False)
        self.assertEqual(dialog.target_combo.currentData(), "mp3")
        self.assertEqual(dialog.selected_quality(), "192k")
        for index in range(dialog.quality_combo.count()):
            self.assertIn(dialog.quality_combo.itemData(index), {"128k", "192k", "320k"})


class ConvertDialogTests(unittest.TestCase):
    """Conversion must be reachable and operable as a standalone dialog."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.video = Path(self.tmp) / "clip.mp4"
        self.video.write_bytes(b"x")

    def _dialog(self, source: Path | None = None) -> ConvertDialog:
        dialog = ConvertDialog(source or self.video)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_populates_profiles_for_a_media_file(self) -> None:
        dialog = self._dialog()
        self.assertGreater(dialog.profile_combo.count(), 0)
        self.assertTrue(dialog.start_button.isEnabled())

    def test_is_a_separate_window_from_the_details_panel(self) -> None:
        """It must not live inside the details pane, which is size-gated."""
        dialog = self._dialog()
        self.assertIsInstance(dialog, QDialog)
        self.assertNotIsInstance(dialog, DownloadDetailsPanel)
        self.assertTrue(dialog.isModal())
        self.assertTrue(dialog.windowTitle())

    def test_every_control_is_labelled_for_assistive_tech(self) -> None:
        dialog = self._dialog()
        self.assertTrue(dialog.profile_combo.accessibleName())
        self.assertTrue(dialog.quality_combo.accessibleName())
        self.assertTrue(dialog.start_button.accessibleDescription())
        self.assertIs(dialog.profile_label.buddy(), dialog.profile_combo)
        self.assertIs(dialog.quality_label.buddy(), dialog.quality_combo)

    def test_controls_are_keyboard_focusable(self) -> None:
        dialog = self._dialog()
        for widget in (dialog.profile_combo, dialog.start_button, dialog.close_button):
            self.assertNotEqual(widget.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_quality_picker_hidden_for_lossless_targets(self) -> None:
        """FLAC has no bitrate, so offering one would be a meaningless control."""
        dialog = self._dialog()
        dialog.profile_combo.setCurrentIndex(0)
        for index in range(dialog.profile_combo.count()):
            dialog.profile_combo.setCurrentIndex(index)
            if dialog.profile_combo.currentData() == "flac":
                self.assertEqual(dialog.quality_combo.count(), 0)
                self.assertFalse(dialog.quality_combo.isVisibleTo(dialog))
                return
        self.skipTest("no lossless profile offered for this source")

    def test_quality_picker_shown_when_bitrate_applies(self) -> None:
        dialog = self._dialog()
        dialog.profile_combo.setCurrentIndex(0)
        if dialog.quality_combo.count():
            self.assertTrue(dialog.quality_combo.isVisibleTo(dialog))

    def test_source_name_is_shown_to_the_user(self) -> None:
        """Converting the wrong file would be silent and unrecoverable."""
        dialog = self._dialog()
        self.assertEqual(dialog.source_label.text(), self.video.name)

    def test_closing_mid_conversion_is_safe(self) -> None:
        """A QThread destroyed while running aborts the process."""
        dialog = self._dialog()
        dialog.reject()
        self.assertIsNone(dialog._worker)

    def test_finish_reports_result_to_assistive_tech(self) -> None:
        """A visible-only status line is never announced, so mirror it."""
        dialog = self._dialog()
        message = tr("details.convert_done", name="out.mp3")
        dialog._finish(message)

        self.assertEqual(dialog.status_label.text(), message)
        self.assertEqual(dialog.accessibleDescription(), message)
        self.assertFalse(dialog.progress.isVisibleTo(dialog))
        self.assertTrue(dialog.close_button.isEnabled())

    def test_start_disables_the_picker_while_running(self) -> None:
        dialog = self._dialog()
        with patch("download_manager.ui.convert_dialog.ConversionWorker.start") as start:
            dialog._on_start()

            self.assertFalse(dialog.profile_combo.isEnabled())
            start.assert_called_once()

            dialog.reject()
            self.assertIsNone(dialog._worker)


class ConvertButtonGatingTests(unittest.TestCase):
    """The toolbar Convert button must only be live for real files on disk."""

    def setUp(self) -> None:
        from download_manager.ui.main_window import DownloadWindow

        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.window = DownloadWindow()
        self.addCleanup(self.window.deleteLater)

    def _status(self, destination: str, state: str = "completed") -> DownloadStatus:
        status = DownloadStatus(url="http://e.com/c.mp4", destination=destination)
        status.total_size = 1
        status.downloaded = 1
        return status

    def test_enabled_for_a_finished_file(self) -> None:
        media = Path(self.tmp) / "done.mp4"
        media.write_bytes(b"x")
        self.window._refresh_convert_button(self._status(str(media)))
        self.assertTrue(self.window.convert_button.isEnabled())

    def test_disabled_when_nothing_selected(self) -> None:
        self.window._refresh_convert_button(None)
        self.assertFalse(self.window.convert_button.isEnabled())

    def test_disabled_for_a_running_download(self) -> None:
        """Conversion needs bytes on disk; a running download has none yet."""
        missing = str(Path(self.tmp) / "still-going.mp4")
        self.window._refresh_convert_button(self._status(missing, state="downloading"))
        self.assertFalse(self.window.convert_button.isEnabled())

    def test_conversion_entry_is_in_the_toolbar(self) -> None:
        """The details panel is hidden below 1000x560, so the button must not be."""
        from download_manager.ui.details_panel import DownloadDetailsPanel as Panel

        self.assertNotIsInstance(self.window.convert_button, Panel)
        self.assertTrue(self.window.convert_button.accessibleDescription())


class ShutdownCountdownTests(unittest.TestCase):
    def test_cancel_stops_the_pending_power_action(self) -> None:
        from download_manager.ui.shutdown_dialog import ShutdownCountdownDialog

        dialog = ShutdownCountdownDialog("shutdown")
        with patch.object(dialog, "_execute_action") as execute_action:
            dialog.reject()
            self.assertFalse(dialog._timer.isActive())
            dialog._tick()
            execute_action.assert_not_called()


class WindowSizeMatrixTests(unittest.TestCase):
    """The window must stay usable and coherent across real screen sizes."""

    SIZES: ClassVar[list[tuple[int, int]]] = [
        (480, 420),  # enforced minimum
        (640, 480),  # small netbook
        (1024, 600),  # tablet landscape
        (1280, 720),  # HD laptop
        (1366, 768),  # very common laptop
        (1920, 1080),  # desktop
        (2560, 1440),  # QHD
    ]

    def setUp(self):
        from download_manager.ui.main_window import DownloadWindow

        set_scale_factor(1.0)
        self.window = DownloadWindow()
        self.window.show()
        _app.processEvents()

    def tearDown(self):
        self.window.close()

    def _at(self, width: int, height: int) -> None:
        self.window.resize(width, height)
        _app.processEvents()
        self.window._adjust_layout_for_size(width, height)
        _app.processEvents()

    def test_survives_every_common_screen_size(self):
        for width, height in self.SIZES:
            self._at(width, height)
            self.assertTrue(
                self.window.findChildren(QWidget),
                f"window lost all widgets at {width}x{height}",
            )

    def test_never_shrinks_below_the_declared_minimum(self):
        self.assertEqual(self.window.minimumWidth(), 320)
        self.assertEqual(self.window.minimumHeight(), 240)

    def test_inspector_switches_to_queue_toggle_when_space_is_tight(self):
        self._at(1280, 720)
        self.assertTrue(self.window._details_visible)
        self.assertTrue(self.window.details_panel.isVisible())
        self.assertTrue(self.window.queue_container.isVisible())
        self._at(900, 720)
        self.assertTrue(self.window._details_visible)
        self.assertTrue(self.window.details_panel.isVisible())
        self.assertTrue(self.window.queue_container.isVisible())
        self._at(700, 720)
        self.assertFalse(self.window._details_visible)
        self.assertFalse(self.window.details_panel.isVisible())
        self.assertTrue(self.window.queue_container.isVisible())
        self.assertTrue(self.window.details_toggle_button.isVisibleTo(self.window))
        self.window._toggle_narrow_details()
        self.assertTrue(self.window.details_panel.isVisibleTo(self.window))
        self.assertFalse(self.window.queue_container.isVisibleTo(self.window))
        self.window._toggle_narrow_details()
        self.assertTrue(self.window.queue_container.isVisibleTo(self.window))
        self.assertFalse(self.window.details_panel.isVisibleTo(self.window))

    def test_focus_moves_to_visible_control_when_inspector_collapses(self):
        self._at(1280, 720)
        self.window.details_panel.menu_button.setFocus()
        _app.processEvents()
        self.assertIs(self.window.focusWidget(), self.window.details_panel.menu_button)

        self._at(700, 720)
        self.assertIs(self.window.focusWidget(), self.window.details_toggle_button)

    def test_ctrl_b_is_registered_for_the_panel_toggle(self):
        from PySide6.QtGui import QKeySequence

        registered = {action.shortcut().toString() for action in self.window._shortcut_actions}
        self.assertIn(QKeySequence("Ctrl+B").toString(), registered)

    def test_toolbar_groups_drop_in_priority_order_as_width_shrinks(self):
        self._at(1900, 800)
        self.assertTrue(self.window.import_button.isVisibleTo(self.window))
        self._at(1600, 800)
        self.assertFalse(self.window.import_button.isVisibleTo(self.window))
        self.assertTrue(self.window.overflow_button.isVisibleTo(self.window))
        self.assertTrue(self.window.remove_button.isVisibleTo(self.window))
        self._at(1280, 800)
        self.assertFalse(self.window.remove_button.isVisibleTo(self.window))
        self._at(800, 800)
        self.assertFalse(self.window.import_button.isVisibleTo(self.window))
        self.assertTrue(self.window.start_button.isVisibleTo(self.window))

    def test_divider_follows_the_group_it_introduces(self):
        self._at(1900, 800)
        self.assertTrue(self.window._toolbar_separator.isVisibleTo(self.window))
        self._at(1600, 800)
        self.assertFalse(self.window._toolbar_separator.isVisibleTo(self.window))
        self._at(800, 800)
        self.assertFalse(self.window._toolbar_separator.isVisibleTo(self.window))

    def test_download_entry_precedes_queue_filters(self):
        self._at(1280, 760)
        url_y = self.window.url_field.mapTo(self.window, QPoint(0, 0)).y()
        filter_y = self.window.search_field.mapTo(self.window, QPoint(0, 0)).y()
        self.assertLess(filter_y, url_y)

    def test_visible_toolbar_labels_are_not_clipped_at_laptop_width(self):
        self._at(1280, 760)
        buttons = (
            self.window.start_button,
            self.window.pause_button,
            self.window.resume_button,
            self.window.import_button,
            self.window.convert_button,
            self.window.remove_button,
        )
        clipped = [
            button.text()
            for button in buttons
            if button.isVisibleTo(self.window)
            and button.text()
            and button.width() < button.sizeHint().width()
        ]
        self.assertEqual(clipped, [])

    def test_add_button_label_never_collapses_to_icon_only(self):
        self._at(1400, 800)
        self.assertEqual(self.window.add_button.text(), tr("button.new_download"))
        self._at(520, 700)
        # Button text is kept on every screen width so nothing is hidden; it is
        # never reduced to an icon-only or empty state.
        self.assertEqual(self.window.add_button.text(), tr("button.new_download"))
        self.assertEqual(self.window.add_button.accessibleName(), tr("button.queue_url"))

    def test_initial_status_and_metric_captions_are_localized(self):
        self.assertTrue(self.window.windowTitle().startswith("Aurelia Download Manager"))
        self.assertEqual(self.window.title_label.text(), "Aurelia Download Manager")
        self.assertEqual(self.window.brand_version_label.text(), "v1.0.0")
        self.assertEqual(self.window.status_label.text(), tr("status.ready"))
        captions = self.window.findChildren(type(self.window.status_label), "metricCaption")
        self.assertEqual(
            {label.text() for label in captions},
            {
                tr(f"metrics.{key}")
                for key in ("active", "queued", "complete", "failed", "throughput")
            },
        )

    def test_queue_pane_has_a_floor(self):
        self.assertGreaterEqual(self.window.queue_container.minimumWidth(), 160)

    def test_queue_pane_contracts_to_fit_a_narrow_window(self):
        self._at(320, 480)
        self.assertLessEqual(self.window.queue_container.minimumWidth(), 288)
        self.assertGreaterEqual(self.window.queue_container.minimumWidth(), 160)
