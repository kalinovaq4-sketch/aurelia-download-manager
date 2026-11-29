"""Download categories, mirroring IDM's category system.

A category is a named bucket (Video, Music, Documents, Compressed, Programs,
General) with an associated set of file extensions and an optional output
directory.  Items are auto-classified by extension so the UI can group and
filter them the way IDM does.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from .filename import filename_from_url

MEDIA_HOSTNAMES = frozenset(
    {
        "youtube.com",
        "youtu.be",
        "tiktok.com",
        "instagram.com",
        "facebook.com",
        "fb.watch",
        "twitter.com",
        "x.com",
        "reddit.com",
        "redditmedia.com",
        "vimeo.com",
        "twitch.tv",
        "soundcloud.com",
        "dailymotion.com",
        "tumblr.com",
    }
)

DEFAULT_CATEGORIES: dict[str, tuple[str, ...]] = {
    "Video": (
        ".mp4",
        ".mkv",
        ".avi",
        ".mov",
        ".wmv",
        ".flv",
        ".webm",
        ".m4v",
        ".mpg",
        ".mpeg",
        ".m3u8",
        ".mpd",
    ),
    "Music": (".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".opus"),
    "Documents": (
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".txt",
        ".rtf",
        ".csv",
    ),
    "Compressed": (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"),
    "Programs": (".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage"),
    "Images": (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".tiff"),
}

CATEGORY_ALIASES = {"Audio": "Music", "Other": "General"}
CATEGORY_NAMES = frozenset((*DEFAULT_CATEGORIES, "General"))

# Category options for UI dropdowns (value, translation_key)
CATEGORY_OPTIONS = (
    ("", "category.all"),
    ("Video", "category.videos"),
    ("Music", "category.audio"),
    ("Documents", "category.documents"),
    ("Compressed", "category.archives"),
    ("Programs", "category.software"),
    ("Images", "category.images"),
    ("General", "category.other"),
)
CATEGORY_LABEL_KEYS = dict(CATEGORY_OPTIONS)


def normalize_category(category: str | None) -> str:
    candidate = str(category or "").strip()
    candidate = CATEGORY_ALIASES.get(candidate, candidate)
    return candidate if candidate in CATEGORY_NAMES else "General"


def classify(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    for name, extensions in DEFAULT_CATEGORIES.items():
        if suffix in extensions:
            return name
    return "General"


def category_directory(output_dir: str | Path, category: str) -> Path:
    """Create the Aurelia category folder beneath a selected download root."""
    root = Path(output_dir)
    if root.name == "Aurelia Download Manager":
        category_root = root
    else:
        category_root = root / "Aurelia Download Manager"
    target = category_root / normalize_category(category)
    target.mkdir(parents=True, exist_ok=True)
    return target


def category_for_url(url: str) -> str:
    try:
        name = filename_from_url(url)
    except Exception:
        name = url.rsplit("/", 1)[-1]
    category = classify(name)
    if category != "General":
        return category

    hostname = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if any(hostname == domain or hostname.endswith("." + domain) for domain in MEDIA_HOSTNAMES):
        return "Video"
    return "General"
