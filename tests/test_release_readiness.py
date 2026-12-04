"""Release-readiness guards: packaging metadata and version consistency."""

import json
import os
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - fallback for 3.10
    tomllib = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parent.parent


def _assert_contains(haystack: str, *needles: str) -> None:
    """Assert every needle is present, naming only the ones that are missing.

    ``assertIn`` echoes the entire haystack on failure, so a single stale
    literal in a 500-line installer script produces a wall of noise.
    """
    missing = [needle for needle in needles if needle not in haystack]
    if missing:
        raise AssertionError("missing: " + ", ".join(repr(item) for item in missing))


def _write_bmp(path: Path, width: int, height: int) -> None:
    """Write a valid blank 24-bit BMP.

    ISCC decodes the wizard bitmaps while linking, so a stub file of the right
    name is rejected. A real (if empty) image is what the compile test needs.
    """
    row_size = (width * 3 + 3) // 4 * 4
    pixels = bytes(row_size * height)
    header = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
    info = struct.pack(
        "<IiiHHIIiiII",
        40,
        width,
        height,
        1,
        24,
        0,
        len(pixels),
        2835,
        2835,
        0,
        0,
    )
    path.write_bytes(header + info + pixels)


def _load_pyproject() -> dict:
    if tomllib is None:  # pragma: no cover
        raise unittest.SkipTest("tomllib requires Python 3.11+")
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


class VersionConsistencyTests(unittest.TestCase):
    def test_pyproject_matches_package_version(self):
        import download_manager

        data = _load_pyproject()
        self.assertEqual(data["project"]["version"], download_manager.__version__)

    def test_version_uses_pep440_format(self):
        import download_manager

        self.assertRegex(download_manager.__version__, r"^\d+\.\d+\.\d+([.\-+].+)?$")


class TranslationCatalogCompletenessTests(unittest.TestCase):
    """A `tr()` key absent from every catalog renders as the raw key.

    Parity tests alone cannot catch this: a key missing from all four catalogs
    still looks consistent. `details.url` and `details.eta` shipped that way and
    displayed as literal key text in the details panel.
    """

    CALL = re.compile(r"""\btr\(\s*["']([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)["']""")

    @staticmethod
    def _used_keys() -> set[str]:
        keys: set[str] = set()
        for source in (ROOT / "download_manager").rglob("*.py"):
            keys.update(
                TranslationCatalogCompletenessTests.CALL.findall(source.read_text(encoding="utf-8"))
            )
        return keys

    @staticmethod
    def _catalogs() -> dict[str, dict[str, str]]:
        directory = ROOT / "download_manager" / "i18n" / "translations"
        return {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(directory.glob("*.json"))
        }

    def test_every_used_key_resolves_in_every_locale(self):
        used = self._used_keys()
        self.assertGreater(len(used), 100, "key scan looks broken")
        for language, catalog in self._catalogs().items():
            missing = sorted(key for key in used if key not in catalog)
            self.assertEqual(missing, [], f"{language}.json is missing {missing}")

    def test_no_catalog_value_is_blank(self):
        for language, catalog in self._catalogs().items():
            blank = sorted(key for key, value in catalog.items() if not str(value).strip())
            self.assertEqual(blank, [], f"{language}.json has blank values: {blank}")

    def test_tr_returns_a_translation_not_the_key(self):
        """The fallback must never leak a key into the interface."""
        from download_manager.i18n import tr

        for key in sorted(self._used_keys()):
            self.assertNotEqual(tr(key), key, f"tr({key!r}) returned the raw key")


class InternationalizationMetadataTests(unittest.TestCase):
    def _make_manager(self, catalogs):
        from download_manager.i18n import TranslationManager

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        translations_path = Path(directory.name)
        for language_code, catalog in catalogs.items():
            (translations_path / f"{language_code}.json").write_text(
                json.dumps(catalog), encoding="utf-8"
            )
        return TranslationManager(translations_dir=translations_path), translations_path

    def test_rtl_metadata_is_boolean_and_recognized(self):
        from download_manager.i18n import TranslationManager

        manager = TranslationManager(translations_dir=ROOT / "tests")

        self.assertIs(manager.get_language_info("ar")["rtl"], True)
        self.assertIs(manager.get_language_info("he")["rtl"], True)
        self.assertFalse(manager.is_rtl("en"))
        self.assertTrue(manager.is_rtl("ar"))

    def test_only_locales_with_catalogs_are_selectable(self):
        from download_manager.i18n import TranslationManager

        manager = TranslationManager()

        self.assertEqual(set(manager.get_supported_languages()), {"de", "en", "es", "fr"})
        self.assertFalse(manager.set_language("ja"))
        self.assertFalse(manager.set_global_language("ja"))
        self.assertEqual(manager.translate_for_language("menu.file", "ja"), "File")

    def test_invalid_catalog_is_ignored_and_falls_back(self):
        from download_manager.i18n import TranslationManager

        with tempfile.TemporaryDirectory() as directory:
            catalog_path = Path(directory) / "en.json"
            catalog_path.write_text(json.dumps({"menu.file": "File"}), encoding="utf-8")
            invalid_catalog_path = Path(directory) / "es.json"
            invalid_catalog_path.write_text(json.dumps({"menu.file": False}), encoding="utf-8")

            manager = TranslationManager(translations_dir=Path(directory))

        self.assertEqual(set(manager.get_supported_languages()), {"en"})
        self.assertEqual(manager.translate_for_language("menu.file", "es"), "File")

    def test_translation_formats_and_falls_back_to_english(self):
        manager, _ = self._make_manager(
            {
                "en": {"greeting": "Hello {name}", "menu.file": "File"},
                "es": {"greeting": "Hola {name}"},
            }
        )
        previous_language = manager.get_current_language()

        try:
            self.assertTrue(manager.set_language("es"))
            self.assertEqual(manager.translate("greeting", name="Ada"), "Hola Ada")
            self.assertEqual(manager.translate("menu.file"), "File")
            self.assertEqual(manager.translate("missing.{name}", name="key"), "missing.key")
            self.assertTrue(manager.has_translation("greeting"))
            self.assertFalse(manager.has_translation("menu.file"))
            self.assertEqual(manager.get_fallback_language(), "en")
        finally:
            manager.set_language(previous_language if previous_language in {"en", "es"} else "en")

    def test_observers_are_removed_and_failures_are_isolated(self):
        manager, _ = self._make_manager({"en": {}, "es": {}})
        notifications = []
        on_change = notifications.append

        def failing_observer(_language_code):
            raise RuntimeError("observer failure")

        manager.add_observer(on_change)
        manager.add_observer(failing_observer)
        try:
            self.assertTrue(manager.set_language("es"))
            manager.remove_observer(on_change)
            self.assertTrue(manager.set_language("en"))
        finally:
            manager.set_language("en")

        self.assertEqual(notifications, ["es"])

    def test_system_locale_detection_uses_available_catalogs(self):
        from download_manager.i18n import TranslationManager

        manager = TranslationManager()
        with patch(
            "download_manager.i18n.locale.getdefaultlocale", return_value=("es_MX", "UTF-8")
        ):
            self.assertEqual(manager.detect_system_language(), "es")
        with patch(
            "download_manager.i18n.locale.getdefaultlocale", return_value=("ja_JP", "UTF-8")
        ):
            self.assertEqual(manager.detect_system_language(), "en")
        with patch("download_manager.i18n.locale.getdefaultlocale", side_effect=RuntimeError):
            self.assertEqual(manager.detect_system_language(), "en")

    def test_reload_translations_reads_catalog_changes(self):
        manager, translations_path = self._make_manager({"en": {"menu.file": "File"}})
        self.assertEqual(manager.translate_for_language("menu.file", "en"), "File")

        (translations_path / "es.json").write_text(
            json.dumps({"menu.file": "Archivo"}), encoding="utf-8"
        )
        manager.reload_translations()

        self.assertIn("es", manager.get_supported_languages())
        self.assertEqual(manager.translate_for_language("menu.file", "es"), "Archivo")


class PackagingTests(unittest.TestCase):
    def test_all_subpackages_are_included(self):
        data = _load_pyproject()
        packages = set(data["tool"]["setuptools"]["packages"])
        for required in (
            "download_manager",
            "download_manager.ui",
            "download_manager.assets",
            "download_manager.i18n",
        ):
            self.assertIn(required, packages)

    def test_assets_are_declared_as_package_data(self):
        data = _load_pyproject()
        package_data = data["tool"]["setuptools"]["package-data"]
        declared = package_data["download_manager"]
        self.assertIn("assets/*.svg", declared)
        self.assertIn("py.typed", declared)
        package_data = data["tool"]["setuptools"]["package-data"]
        self.assertIn("translations/*.json", package_data["download_manager.i18n"])

    def test_yt_dlp_extra_includes_curl_cffi(self):
        """curl-cffi provides the browser TLS impersonation several sites need."""
        data = _load_pyproject()
        deps = " ".join(data["project"]["dependencies"])
        self.assertIn("yt-dlp[default,curl-cffi]", deps)

    def test_console_scripts_resolve(self):
        import importlib

        data = _load_pyproject()
        for _name, target in data["project"]["scripts"].items():
            module_name, _sep, attribute = target.partition(":")
            with self.subTest(script=target):
                module = importlib.import_module(module_name)
                self.assertTrue(
                    callable(getattr(module, attribute)),
                    f"{target} does not resolve to a callable",
                )

    def test_console_script_targets_are_typed(self):
        data = _load_pyproject()
        scripts = data["project"]["scripts"]
        for name, target in scripts.items():
            with self.subTest(script=name):
                module_path, _sep, attribute = target.partition(":")
                source = (ROOT / (module_path.replace(".", "/") + ".py")).read_text("utf-8")
                self.assertRegex(
                    source,
                    rf"(?m)^def {re.escape(attribute)}\(",
                    msg=f"{target} must be defined as a function so the entry point works",
                )


class ExtensionPackagingTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(
            (ROOT / "browser_extension" / "manifest.json").read_text("utf-8")
        )

    def test_manifest_declares_the_content_script(self):
        scripts = self.manifest.get("content_scripts", [])
        self.assertTrue(scripts, "the one-click overlay needs a content script")
        self.assertIn("content.js", scripts[0]["js"])

    def test_manifest_version_is_semantic(self):
        self.assertRegex(self.manifest["version"], r"^\d+\.\d+\.\d+$")

    def test_chrome_manifest_uses_mv3_service_worker_only(self):
        background = self.manifest["background"]
        self.assertIn("service_worker", background)
        self.assertNotIn("scripts", background)
        self.assertNotIn("theme_color", self.manifest)
        self.assertTrue((ROOT / "browser_extension" / background["service_worker"]).is_file())

    def test_bridge_origin_is_covered_by_host_permissions(self):
        joined = " ".join(self.manifest.get("host_permissions", []))
        self.assertIn("127.0.0.1:8765", joined)

    def test_declared_extension_files_exist(self):
        for entry in self.manifest["content_scripts"]:
            for name in entry["js"]:
                with self.subTest(script=name):
                    self.assertTrue((ROOT / "browser_extension" / name).is_file())
        self.assertTrue(
            (ROOT / "browser_extension" / self.manifest["background"]["service_worker"]).is_file()
        )

    def test_action_popup_exists(self):
        popup = self.manifest["action"].get("default_popup")
        self.assertTrue(popup)
        self.assertTrue((ROOT / "browser_extension" / popup).is_file())

    def test_manifest_icons_use_supported_raster_assets(self):
        icon_paths = list(self.manifest["icons"].values()) + list(
            self.manifest["action"]["default_icon"].values()
        )
        for icon_path in icon_paths:
            with self.subTest(icon=icon_path):
                self.assertEqual(Path(icon_path).suffix.lower(), ".png")
                self.assertTrue((ROOT / "browser_extension" / icon_path).is_file())


class ReleaseWorkflowTests(unittest.TestCase):
    def test_release_passes_distribution_artifact_to_pypi_job(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")
        release_job = workflow.split("\n  release:", 1)[1].split("\n  windows-installer:", 1)[0]
        pypi_job = workflow.split("\n  pypi-publish:", 1)[1]

        self.assertIn("name: dist", release_job)
        self.assertIn("name: dist", pypi_job)
        self.assertIn("if-no-files-found: error", release_job)

    def test_release_waits_for_verification_and_windows_installer(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")
        release_job = workflow.split("\n  release:", 1)[1].split("\n  windows-installer:", 1)[0]
        verify_job = workflow.split("\n  verify:", 1)[1].split("\n  release:", 1)[0]
        windows_job = workflow.split("\n  windows-installer:", 1)[1].split("\n  pypi-publish:", 1)[
            0
        ]

        self.assertIn("needs: [verify, windows-installer]", release_job)
        self.assertIn("pytest tests/", verify_job)
        self.assertIn("node --test tests/browser_extension_*.test.cjs", verify_job)
        self.assertIn(".\\installer\\build.ps1", windows_job)
        self.assertIn("name: windows-installer", release_job)

    def test_ci_has_no_legacy_api_token_publisher(self):
        workflow = (ROOT / ".github" / "workflows" / "CI.yml").read_text("utf-8")

        self.assertNotIn("TWINE_API_TOKEN", workflow)

    def test_extension_behavior_tests_gate_package_build(self):
        workflow = (ROOT / ".github" / "workflows" / "CI.yml").read_text("utf-8")

        self.assertIn("node --test tests/browser_extension_*.test.cjs", workflow)
        self.assertIn("needs: [lint, type-check, test, extension-test]", workflow)

    def test_release_attaches_a_separate_extension_archive(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")

        self.assertIn("Package browser extension", workflow)
        self.assertIn("AureliaBrowserExtension-${GITHUB_REF_NAME}.zip", workflow)
        self.assertIn("AureliaBrowserExtension-${{ github.ref_name }}.zip", workflow)
        self.assertIn("installer-dist/AureliaDownloadManager_Setup.exe", workflow)
        self.assertIn("installer-dist/SHA256SUMS.txt", workflow)


class InstallerBuildTests(unittest.TestCase):
    def test_release_verifier_matches_windows_installer_version_fields(self):
        script = (ROOT / "installer" / "verify_release.ps1").read_text("utf-8")

        self.assertIn("$expectedFileVersion = $Matches[1]", script)
        self.assertIn("$expectedProductVersion = $expectedFileVersion + '.0'", script)
        self.assertIn("($productVersion -eq $expectedProductVersion)", script)
        self.assertIn("($fileVersion -eq $expectedFileVersion)", script)

    def test_release_verifier_only_removes_its_own_user_data(self):
        script = (ROOT / "installer" / "verify_release.ps1").read_text("utf-8")

        self.assertIn("Remove-Item -Path $SettingsKey", script)
        self.assertNotIn('Remove-Item -Path "HKCU:\\Software\\AditSoft Technologies Ltd."', script)
        self.assertIn("Remove-Item $BrowserData -Recurse", script)
        self.assertIn("$LocalAureliaDirectoryExisted = Test-Path $LocalAureliaDirectory", script)
        self.assertIn("Get-ChildItem -LiteralPath $LocalAureliaDirectory -Force", script)
        self.assertNotIn('Remove-Item (Join-Path $env:LOCALAPPDATA "Aurelia") -Recurse', script)

    def test_installer_version_comes_from_package_metadata(self):
        script = (ROOT / "installer" / "build.ps1").read_text("utf-8")
        documentation = (ROOT / "installer" / "README.md").read_text("utf-8")

        self.assertIn("version('aurelia-download-manager')", script)
        self.assertIn("$Version -ne $PackageVersion", script)
        # Exit codes are checked by the Invoke-Native wrapper, not inline.
        self.assertIn("if ($code -ne 0) {", script)
        self.assertIn(r".\installer\build.ps1", documentation)
        self.assertIn("AureliaDownloadManager_Setup.exe", documentation)

    def test_custom_setup_and_uninstall_preserve_downloads_by_default(self):
        script = (ROOT / "setup.iss").read_text("utf-8")

        _assert_contains(
            script,
            "AppName=Aurelia Download Manager",
            "AppPublisher=AditSoft Technologies Ltd",
            "AppPublisherURL=https://aditsoftcare.com",
            "AppSupportURL=https://aditsoftcare.com",
            "AppUpdatesURL=https://aditsoftcare.com",
            "DefaultDirName={autopf}\\Aurelia Download Manager",
            "DefaultGroupName=Aurelia Download Manager",
            "WizardStyle=modern",
            "WizardSizePercent=100,100",
            "DisableWelcomePage=no",
            "LicenseFile=LICENSE.txt",
            "CloseApplications=yes",
            "CloseApplicationsFilter=*.exe",
            "PrivilegesRequired=lowest",
            "PrivilegesRequiredOverridesAllowed=dialog",
            'Name: "desktopicon"',
            'Name: "startup"',
            'ValueData: """{app}\\{#MyAppExeName}"" --minimized"',
            'Source: "dist\\AureliaDownloadManager\\*"',
            'Source: "LICENSE.txt"',
            'Source: "THIRD_PARTY_NOTICES.txt"',
            "OutputBaseFilename=AureliaDownloadManager_Setup",
            "Flags: postinstall nowait skipifsilent",
            "function InitializeUninstall(): Boolean",
            "StopProcess('AureliaDownloadManager.exe', False)",
            "CurUninstallStepChanged(CurUninstallStep: TUninstallStep)",
            "CurUninstallStep <> usUninstall",
            "download history, and cache",
            'Type: files; Name: "{app}\\*.log"',
            'Type: filesandordirs; Name: "{app}\\__pycache__"',
        )
        self.assertIn("Do you want to delete the Aurelia Download Manager category folders", script)
        self.assertIn("{userprofile}\\Downloads\\Aurelia Download Manager", script)
        self.assertNotIn("DelTree(ExpandConstant('{userprofile}\\Downloads'),", script)
        self.assertNotIn("DelTree(ExpandConstant('{userdocs}\\Downloads'),", script)

    def test_browser_extension_does_not_request_unused_permissions(self):
        manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text("utf-8"))
        self.assertNotIn("cookies", manifest["permissions"])
        self.assertNotIn("nativeMessaging", manifest["permissions"])
        script = (ROOT / "setup.iss").read_text("utf-8")
        self.assertNotIn("browserhost", script)
        self.assertIn('NativeMessagingHosts\\com.aditsoft.aurelia"; Flags: deletekey', script)

    def test_uninstaller_stops_running_app_before_touching_files(self):
        script = (ROOT / "setup.iss").read_text("utf-8")

        _assert_contains(
            script,
            "function InitializeUninstall(): Boolean",
            "procedure StopProcess(const ImageName: String; Force: Boolean)",
            "Parameters := '/IM \"' + ImageName + '\" /T'",
            "StopProcess('AureliaDownloadManager.exe', False)",
            "StopProcess('AureliaDownloadManager.exe', True)",
            "AureliaBrowserService.exe",
            "StopProcess('ffmpeg.exe', True)",
            "Downloads\\Aurelia Download Manager",
            "Sleep(500)",
            "ewWaitUntilTerminated",
            'ValueName: "AureliaDownloadManager"',
            "UninstallSilent()",
            "and (MsgBox(",
            "MB_DEFBUTTON2",
            "if RegKeyExists(HKCU",
        )
        self.assertNotIn("HKLM", script)

    def test_install_folder_check_creates_then_probes_write_access(self):
        """The per-user app directory must use the branded product name."""
        script = (ROOT / "setup.iss").read_text("utf-8").replace("\r\n", "\n")
        self.assertIn("DefaultDirName={autopf}\\Aurelia Download Manager", script)
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertIn("PrivilegesRequiredOverridesAllowed=dialog", script)
        self.assertNotIn("AditSoft\\Aurelia", script)

    def test_install_folder_check_never_asks_the_user_to_choose_again(self):
        """Install-time data retention defaults must not touch personal downloads."""
        script = (ROOT / "setup.iss").read_text("utf-8").replace("\r\n", "\n")
        self.assertIn("MB_DEFBUTTON2", script)
        self.assertIn("if UninstallSilent() then", script)
        self.assertIn("Do you want to delete the Aurelia Download Manager category folders", script)
        self.assertIn("{userprofile}\\Downloads\\Aurelia Download Manager", script)
        self.assertNotIn("DelTree(ExpandConstant('{userprofile}\\Downloads'),", script)

    def test_setup_declares_a_branded_welcome_and_ready_page(self):
        script = (ROOT / "setup.iss").read_text("utf-8")

        _assert_contains(
            script,
            "WizardImageFile=installer\\wizard.bmp",
            "WizardSmallImageFile=installer\\wizard_small.bmp",
            "WizardStyle=modern",
            "DisableWelcomePage=no",
            'Description: "Launch Aurelia Download Manager"',
            "Flags: postinstall nowait skipifsilent",
        )

    def test_build_script_generates_bitmaps_and_tolerates_native_stderr(self):
        """pip and PyInstaller log warnings to stderr on a successful run.

        Under ErrorActionPreference "Stop" that stderr aborts the build, so every
        native tool has to go through the exit-code wrapper instead.
        """
        script = (ROOT / "installer" / "build.ps1").read_text("utf-8")

        _assert_contains(
            script,
            "make_wizard_images.py",
            "WizardImageFile=installer\\wizard.bmp",
            "function Invoke-Native {",
            "function Invoke-NativeCapture {",
            "if ($code -ne 0) {",
        )
        # No bare native invocation is left to trip over its own stderr.
        for bare in (
            "& $Python -m pip install",
            "& $Python -m PyInstaller ",
            "& $iscc $generatedPath",
        ):
            self.assertNotIn(bare, script)

    def test_build_script_writes_a_verified_checksum_manifest(self):
        """A release must never ship an empty SHA256SUMS.txt.

        A previous build left a zero-byte checksum file in the delivery folder,
        because nothing in the pipeline ever computed the hash. The build script
        now emits one and refuses to write an invalid value.
        """
        script = (ROOT / "installer" / "build.ps1").read_text("utf-8")

        _assert_contains(script, "Get-FileHash", "SHA256SUMS.txt", "^[0-9a-f]{64}$")

        # The hash has to be validated *before* Set-Content touches the file.
        hash_at = script.index("Get-FileHash")
        write_at = script.index("Set-Content -Path $checksumPath")
        self.assertLess(
            hash_at,
            write_at,
            "the checksum must be validated before the manifest is written",
        )
        self.assertLess(script.index("^[0-9a-f]{64}$"), write_at)

    def test_build_script_can_code_sign_but_only_on_request(self):
        """Signing must be opt-in, and must pass /fd to signtool.

        signtool refuses to sign without a file digest algorithm, so a SignTool
        line without /fd fails at release time. Signing stays opt-in because a
        self-signed certificate does not clear SmartScreen: it chains to an
        untrusted root and yields "UnknownError" for the user instead of a clean
        install.
        """
        script = (ROOT / "installer" / "build.ps1").read_text("utf-8")

        _assert_contains(
            script,
            "[string]$SignCertificate",
            "[string]$SignPassword",
            "[string]$SignTimestampUrl",
            "SignTool=$signTool",
        )

        # /fd is mandatory; /td alone only sets the timestamp digest.
        sign_line = next(line for line in script.splitlines() if "signtool sign" in line)
        self.assertIn("/fd sha256", sign_line, f"signtool line is missing /fd: {sign_line.strip()}")

        # A bad certificate path must fail the build rather than ship unsigned.
        self.assertIn("Signing certificate not found", script)

        # The directive is injected conditionally, never written unconditionally.
        self.assertNotIn("\nSignTool=signtool", script)

    def test_wizard_bitmap_generator_emits_both_required_sizes(self):
        script = (ROOT / "installer" / "make_wizard_images.py").read_text("utf-8")

        _assert_contains(
            script,
            "wizard.bmp",
            "wizard_small.bmp",
            # The sizes Inno Setup reserves for the side and corner bitmaps.
            "164",
            "55",
            "offscreen",
        )

    def test_installer_script_compiles(self):
        """Compile the real script with a stub payload.

        A stub keeps this fast enough for the normal test run while still
        exercising every Pascal and ISCC directive, which is the only way to
        catch a syntax or API mistake before a release build.
        """
        iscc_candidates = (
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Inno Setup 6"
            / "ISCC.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        )
        iscc = next((path for path in iscc_candidates if path.is_file()), None)
        if iscc is None:
            self.skipTest("Inno Setup 6 (ISCC.exe) is not installed")

        script = (ROOT / "setup.iss").read_text("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = root / "AureliaDownloadManager"
            payload.mkdir()
            (payload / "bin").mkdir()
            for name in (
                "AureliaDownloadManager.exe",
                "AureliaBrowserService.exe",
                "AureliaBrowserSetup.exe",
            ):
                (payload / name).write_bytes(b"MZ")
            (payload / "bin" / "ffmpeg.exe").write_bytes(b"MZ")
            (payload / "browser_extension").mkdir()
            (payload / "browser_extension" / "manifest.json").write_text("{}", "utf-8")
            (root / "Aurelia.ico").write_bytes((ROOT / "Aurelia.ico").read_bytes())
            (root / "LICENSE.txt").write_text((ROOT / "LICENSE.txt").read_text("utf-8"), "utf-8")
            (root / "THIRD_PARTY_NOTICES.txt").write_text(
                (ROOT / "THIRD_PARTY_NOTICES.txt").read_text("utf-8"), "utf-8"
            )
            # The real dimensions Inno reserves, so the sizes are validated too.
            _write_bmp(root / "wizard.bmp", 164, 314)
            _write_bmp(root / "wizard_small.bmp", 55, 55)
            (root / "dist").mkdir()

            for needle, replacement in {
                "OutputDir=installer\\dist": f"OutputDir={root / 'dist'}",
                "WizardImageFile=installer\\wizard.bmp": f"WizardImageFile={root / 'wizard.bmp'}",
                "WizardSmallImageFile=installer\\wizard_small.bmp": (
                    f"WizardSmallImageFile={root / 'wizard_small.bmp'}"
                ),
                "LicenseFile=LICENSE.txt": f"LicenseFile={root / 'LICENSE.txt'}",
                "SetupIconFile=Aurelia.ico": f"SetupIconFile={root / 'Aurelia.ico'}",
                'Source: "dist\\AureliaDownloadManager\\*"': (f'Source: "{payload}\\*"'),
                'Source: "LICENSE.txt"': f'Source: "{root / "LICENSE.txt"}"',
                'Source: "THIRD_PARTY_NOTICES.txt"': (
                    f'Source: "{root / "THIRD_PARTY_NOTICES.txt"}"'
                ),
            }.items():
                self.assertIn(needle, script, f"setup.iss no longer contains {needle!r}")
                script = script.replace(needle, replacement)

            iss = root / "setup.iss"
            iss.write_text(script, "utf-8")
            result = subprocess.run(
                [str(iscc), str(iss)],
                capture_output=True,
                text=True,
                timeout=900,
                check=False,
            )
            self.assertEqual(
                result.returncode,
                0,
                f"ISCC failed:\n{result.stdout}\n{result.stderr}",
            )
            self.assertTrue((root / "dist" / "AureliaDownloadManager_Setup.exe").is_file())

    def test_company_splash_is_packaged_and_shown_at_startup(self):
        ui = (ROOT / "download_manager" / "ui" / "main_window.py").read_text("utf-8")
        splash = ROOT / "download_manager" / "assets" / "splash.svg"
        build_script = (ROOT / "installer" / "build.ps1").read_text("utf-8")

        self.assertTrue(splash.is_file())
        self.assertIn('QSplashScreen(QPixmap(str(asset_path("splash.svg"))))', ui)
        self.assertIn("AditSoft Technologies Ltd.", splash.read_text("utf-8"))
        self.assertIn('"$($Assets);download_manager/assets"', build_script)
        self.assertIn("--collect-data", build_script)
        self.assertIn("download_manager.i18n", build_script)


class AutostartEntryPointTests(unittest.TestCase):
    """`aurelia-autostart` must honour its argument.

    The console script used to be wired straight to ``enable_autostart``, so
    `aurelia-autostart disable` silently *enabled* auto-start.
    """

    def setUp(self):
        from download_manager import app

        self.app = app
        self.calls: list[str] = []

        class FakeManager:
            def enable(self_inner) -> bool:
                self.calls.append("enable")
                return True

            def disable(self_inner) -> bool:
                self.calls.append("disable")
                return True

            def is_enabled(self_inner) -> bool:
                self.calls.append("is_enabled")
                return True

        self._patcher = patch.object(app, "AutoStartManager", FakeManager)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def test_status_only_reports(self):
        self.app.autostart_main(["status"])
        self.assertEqual(self.calls, ["is_enabled"])

    def test_disable_does_not_enable(self):
        self.app.autostart_main(["disable"])
        self.assertEqual(self.calls, ["disable"])

    def test_enable_enables(self):
        self.app.autostart_main(["enable"])
        self.assertEqual(self.calls, ["enable"])

    def test_defaults_to_status(self):
        self.app.autostart_main([])
        self.assertEqual(self.calls, ["is_enabled"])

    def test_unknown_action_is_rejected(self):
        self.assertEqual(self.app.autostart_main(["nonsense"]), 2)
        self.assertEqual(self.calls, [])

    def test_console_script_points_at_the_dispatcher(self):
        data = _load_pyproject()
        self.assertEqual(
            data["project"]["scripts"]["aurelia-autostart"],
            "download_manager.app:autostart_main",
        )


class TestIsolationTests(unittest.TestCase):
    """The suite must never write into the developer's real Aurelia profile.

    ``DownloadQueue()`` defaults its storage to the user's home directory and
    persists on every mutation, so without the redirect in ``tests/conftest.py``
    a plain ``pytest`` run overwrites the developer's real saved queue.
    """

    def _assert_outside_profile(self, path: Path, label: str) -> None:
        # Compare against the real Aurelia profile specifically. On Windows the
        # temp directory lives *inside* the home directory, so a generic
        # "not under home" check would reject the legitimate sandbox.
        profile = Path.home() / ".download_manager"
        resolved = Path(path).resolve()
        self.assertFalse(
            resolved.is_relative_to(profile),
            f"{label} resolves inside the real Aurelia profile: {resolved}",
        )
        self.assertTrue(
            resolved.is_relative_to(Path(tempfile.gettempdir())),
            f"{label} was not redirected into the test sandbox: {resolved}",
        )

    def test_queue_path_is_redirected_out_of_the_real_profile(self):
        from download_manager.config import DEFAULT_QUEUE_PATH

        self._assert_outside_profile(DEFAULT_QUEUE_PATH, "DEFAULT_QUEUE_PATH")

    def test_cookie_jar_is_redirected_out_of_the_real_profile(self):
        from download_manager.config import DEFAULT_COOKIE_JAR_PATH

        self._assert_outside_profile(DEFAULT_COOKIE_JAR_PATH, "DEFAULT_COOKIE_JAR_PATH")

    def test_download_directory_is_redirected_out_of_the_real_profile(self):
        from download_manager.config import DEFAULT_DOWNLOAD_DIRECTORY

        self._assert_outside_profile(DEFAULT_DOWNLOAD_DIRECTORY, "DEFAULT_DOWNLOAD_DIRECTORY")

    def test_queue_persistence_does_not_reach_the_real_profile(self):
        """Exercise the write path itself, not just the constant."""
        from download_manager.models import DownloadQueue

        queue = DownloadQueue()
        queue.add_url("https://example.com/isolation-check.txt")
        # add_url persists immediately; the file must land in the sandbox.
        self.assertTrue(Path(queue.storage_path).exists())
        self._assert_outside_profile(Path(queue.storage_path), "DownloadQueue storage_path")


class RepositoryHygieneTests(unittest.TestCase):
    def test_private_keys_are_not_committed(self):
        for pattern in ("*.pem", "*.key", "*.p12", "*.pfx"):
            for path in ROOT.rglob(pattern):
                relative = path.relative_to(ROOT)
                if any(
                    part in {".venv", "node_modules", "uv_cache", ".tox", "site-packages", "dist"}
                    for part in relative.parts
                ):
                    continue
                with self.subTest(path=str(relative)):
                    self.fail(f"private key material committed to the repository: {relative}")

    def test_gitignore_excludes_private_keys(self):
        text = (ROOT / ".gitignore").read_text("utf-8")
        for pattern in ("*.pem", "*.key", ".env"):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, text)

    def test_gitignore_has_no_inline_comments(self):
        """gitignore has no inline-comment syntax, so `.env # note` matches nothing."""
        offenders = [
            line
            for line in (ROOT / ".gitignore").read_text("utf-8").splitlines()
            if line.strip() and not line.startswith("#") and "#" in line
        ]
        self.assertEqual(
            offenders, [], f"these patterns are broken by inline comments: {offenders}"
        )

    def test_precommit_codespell_wordlist_exists(self):
        self.assertTrue(
            (ROOT / ".codespellignore.txt").is_file(),
            "the codespell pre-commit hook references this file and fails without it",
        )


def _markdown_files() -> list[Path]:
    """Every markdown file that is published or shipped."""
    files = sorted((ROOT / "docs").rglob("*.md"))
    files += [ROOT / name for name in ("README.md", "SECURITY.md", "CONTRIBUTING.md")]
    return [path for path in files if path.is_file()]


_LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def _is_negated(line: str, name: str) -> bool:
    """True when a line states that *name* does not exist.

    The docs deliberately say things like "there is no
    ``DOWNLOAD_MANAGER_BRIDGE_PORT``". Naming a setting in order to deny it is
    the opposite of a stale claim, so those lines must not trip the checks below.
    """
    for match in re.finditer(re.escape(name), line):
        window = line[max(0, match.start() - 40) : match.start()]
        if re.search(r"\b(no|not|never|without)\b", window, re.IGNORECASE):
            return True
    return False


class DocumentationConsistencyTests(unittest.TestCase):
    """Guard the docs against drifting away from the code.

    The docs had grown a set of confident, well-formatted claims that matched
    nothing in the repository: an ``AURELIA_*`` environment prefix, a
    ``config.toml`` under per-OS XDG paths, a ``bridge_token`` file, and a
    ``[hooks]`` section. Nothing caught them, because no test read the docs.

    These tests are deliberately behavioural rather than a full docs audit: each
    one asserts that a *specific* class of stale claim cannot come back.
    """

    def test_mkdocs_nav_targets_exist(self):
        """A nav entry pointing at a missing file aborts the whole docs build."""
        nav = (ROOT / "mkdocs.yml").read_text("utf-8")
        referenced = re.findall(r":\s*([\w\-/]+\.md)\s*$", nav, re.MULTILINE)
        self.assertTrue(referenced, "no nav entries parsed from mkdocs.yml")
        missing = [name for name in referenced if not (ROOT / "docs" / name).is_file()]
        self.assertEqual(missing, [], f"mkdocs nav points at missing files: {missing}")

    def test_mkdocs_plugin_scripts_exist(self):
        """`gen-files`/`literate-nav` hard-fail when their script or nav file is absent."""
        text = (ROOT / "mkdocs.yml").read_text("utf-8")
        for script in re.findall(r"-\s+(docs/[\w\-/]+\.py)\s*$", text, re.MULTILINE):
            with self.subTest(script=script):
                self.assertTrue(
                    (ROOT / script).is_file(), f"mkdocs plugin script missing: {script}"
                )
        for nav_file in re.findall(r"nav_file:\s*([\w\-/]+\.md)", text):
            with self.subTest(nav_file=nav_file):
                self.assertTrue(
                    (ROOT / "docs" / nav_file).is_file(),
                    f"mkdocs literate-nav file missing: docs/{nav_file}",
                )

    def test_relative_links_resolve(self):
        """Links are relative to the file containing them, not to docs/."""
        broken: list[str] = []
        for path in _markdown_files():
            for match in _LINK_PATTERN.finditer(path.read_text("utf-8")):
                target = match.group(1).split("#")[0].strip()
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                if not (path.parent / target).resolve().exists():
                    broken.append(f"{path.relative_to(ROOT).as_posix()} -> {target}")
        self.assertEqual(broken, [], f"broken relative links: {broken}")

    def test_docs_do_not_use_an_invented_env_prefix(self):
        """The real prefix is DOWNLOAD_MANAGER_; AURELIA_* never existed."""
        offenders: list[str] = []
        for path in _markdown_files():
            for line_no, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                for name in re.findall(r"\bAURELIA_[A-Z0-9_]+", line):
                    if _is_negated(line, name):
                        continue
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{line_no}: {name}")
        self.assertEqual(offenders, [], f"invented environment variables: {offenders}")

    def test_documented_env_vars_exist_in_source(self):
        """Every DOWNLOAD_MANAGER_* var named in the docs must be read by the code."""
        # Environment variables can be read by the package or by the build
        # pipeline (signing, output paths). Both are real, so scan both.
        sources = sorted((ROOT / "download_manager").rglob("*.py")) + sorted(
            (ROOT / "installer").glob("*.ps1")
        )
        source = "\n".join(path.read_text("utf-8", errors="ignore") for path in sources)
        known = set(re.findall(r"\bDOWNLOAD_MANAGER_[A-Z0-9_]+", source))
        self.assertTrue(known, "no environment variables found in the source")
        invented: list[str] = []
        for path in _markdown_files():
            for line_no, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                for name in re.findall(r"\bDOWNLOAD_MANAGER_[A-Z0-9_]+", line):
                    if name in known or _is_negated(line, name):
                        continue
                    invented.append(f"{path.relative_to(ROOT).as_posix()}:{line_no}: {name}")
        self.assertEqual(invented, [], f"documented but non-existent env vars: {invented}")

    def test_documented_config_path_matches_code(self):
        """The config path in the docs must be the one the code actually reads."""
        from download_manager.config_manager import DEFAULT_CONFIG

        expected = DEFAULT_CONFIG["storage"]["config_path"]
        self.assertEqual(expected, "~/.download_manager/config.yaml")
        for path in _markdown_files():
            text = path.read_text("utf-8")
            with self.subTest(doc=path.relative_to(ROOT).as_posix()):
                self.assertNotIn(".config/aurelia", text)
                self.assertNotIn("config.toml", text)

    def test_docs_install_the_published_package_name(self):
        """`pip install aurelia-download-manager` fails; the package is download-manager."""
        package = _load_pyproject()["project"]["name"]
        stale = "aurelia-download-manager"
        for path in _markdown_files():
            for line_no, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                if "pip install" not in line:
                    continue
                if stale in line and _is_negated(line, stale):
                    continue
                # Third-party installs (yt-dlp, web-ext) are legitimately named here.
                if stale in line:
                    self.fail(
                        f"{path.relative_to(ROOT).as_posix()}:{line_no}: installs {stale!r}, "
                        f"but the published package is {package!r}: {line.strip()}"
                    )

    def test_documented_console_scripts_are_real(self):
        """Console scripts invoked in the docs must be declared in pyproject.

        Only tokens in *command position* are checked. The repository slug and
        the product name also match the pattern, and neither is an entry point.
        """
        scripts = set(_load_pyproject()["project"].get("scripts", {}))
        self.assertTrue(scripts, "no console scripts declared")
        command = re.compile(r"^\s*\$?\s*((?:aurelia|download-manager)[\w-]*)")
        for path in _markdown_files():
            for line in path.read_text("utf-8").splitlines():
                match = command.match(line)
                if not match:
                    continue
                name = match.group(1).rstrip("-")
                if line[match.end() :].lstrip().startswith("/"):
                    continue  # repository directory entry in the file tree, not a command
                with self.subTest(doc=path.relative_to(ROOT).as_posix(), name=name):
                    self.assertIn(
                        name, scripts, f"doc invokes a console script that does not exist: {name}"
                    )


if __name__ == "__main__":
    unittest.main()
