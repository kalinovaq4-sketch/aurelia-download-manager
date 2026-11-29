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

"""User-facing media conversion built on FFmpeg.

Aurelia could merge streams and strip watermarks, but it could not convert a
finished file. This module fills that gap: container changes, audio extraction,
and resolution presets.

Playback-oriented profiles land on H.264/AAC for the same reason the download
path does -- see ``AGENTS.md``; HEVC in an MP4 is undecodable on a lot of Windows
players. AVI uses MPEG-4 video and MP3 audio for broader legacy compatibility.

Conversion is staged through ``<name>.converting`` and moved into place only on
success, mirroring how segment assembly stages through ``<name>.merging``. A
failed convert therefore never leaves a truncated file that looks complete.
"""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from .ffmpeg_tools import (
    find_ffmpeg,
    find_ffprobe,
    get_hw_encoder_options,
    preferred_h264_encoder,
    probe_streams,
)

logger = logging.getLogger(__name__)

#: Receives a 0.0-1.0 completion fraction. May be called with repeated values.
ProgressCallback = Callable[[float], None]

VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".ts"}
)
AUDIO_EXTENSIONS = frozenset({".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav"})


class ConversionError(Exception):
    """Raised when a conversion cannot be started or fails."""


@dataclass(frozen=True)
class ConversionProfile:
    """A named conversion target.

    Only the fields relevant to a given profile need to be populated; audio-only
    profiles leave the video fields at their defaults.
    """

    key: str
    label: str
    extension: str
    container: str
    audio_only: bool = False
    video_codec: str | None = "libx264"
    audio_codec: str | None = "aac"
    height: int | None = None
    crf: int = 21
    preset: str = "ultrafast"
    audio_bitrate: str = "192k"
    audio_sample_rate: int | None = None
    audio_channels: int | None = None
    id3v2_version: str | None = None
    #: Bitrates offered in the UI. Empty means the codec is lossless or
    #: variable-rate, so a bitrate choice would be meaningless.
    bitrate_options: tuple[str, ...] = ()

    def allows_bitrate_choice(self) -> bool:
        return bool(self.bitrate_options)


#: Lossless formats are excluded here: picking a bitrate for them is nonsense.
BITRATE_PRESETS: dict[str, tuple[str, ...]] = {
    "libmp3lame": ("128k", "192k", "320k"),
    "aac": ("128k", "192k", "256k"),
    "libopus": ("64k", "96k", "128k", "192k"),
}

_CODEC_NAMES = {
    "libx264": "h264",
    "h264_nvenc": "h264",
    "h264_qsv": "h264",
    "h264_amf": "h264",
    "libmp3lame": "mp3",
    "aac": "aac",
    "libopus": "opus",
    "pcm_s16le": "pcm_s16le",
}


_BASE_PROFILES = (
    ConversionProfile("mp4", "MP4 (H.264 / AAC)", ".mp4", "mp4"),
    ConversionProfile("mkv", "MKV (H.264 / AAC)", ".mkv", "mkv"),
    ConversionProfile(
        "avi",
        "AVI (MPEG-4 / MP3)",
        ".avi",
        "avi",
        video_codec="mpeg4",
        audio_codec="libmp3lame",
    ),
    ConversionProfile(
        "mp3", "MP3 audio only", ".mp3", "mp3", audio_only=True, audio_codec="libmp3lame"
    ),
    ConversionProfile("m4a", "M4A audio only", ".m4a", "ipod", audio_only=True, audio_codec="aac"),
    ConversionProfile(
        "flac", "FLAC audio only (lossless)", ".flac", "flac", audio_only=True, audio_codec="flac"
    ),
    ConversionProfile(
        "wav",
        "WAV audio only (uncompressed)",
        ".wav",
        "wav",
        audio_only=True,
        audio_codec="pcm_s16le",
    ),
    ConversionProfile(
        "opus", "Opus audio only", ".opus", "opus", audio_only=True, audio_codec="libopus"
    ),
    ConversionProfile("1080p", "MP4 1080p", ".mp4", "mp4", height=1080),
    ConversionProfile("720p", "MP4 720p", ".mp4", "mp4", height=720),
    ConversionProfile("480p", "MP4 480p", ".mp4", "mp4", height=480),
)

#: Bitrate choices are derived from the codec so they can never drift from it.
PROFILES: dict[str, ConversionProfile] = {
    profile.key: replace(
        profile, bitrate_options=BITRATE_PRESETS.get(profile.audio_codec or "", ())
    )
    for profile in _BASE_PROFILES
}


def get_profile(key: str) -> ConversionProfile:
    """Look up a profile by key."""
    try:
        return PROFILES[key]
    except KeyError:
        valid = ", ".join(sorted(PROFILES))
        raise ConversionError(
            f"Unknown conversion profile '{key}'. Expected one of: {valid}"
        ) from None


def default_target(
    source: Path, profile: ConversionProfile, audio_bitrate: str | None = None
) -> Path:
    """Return the output path for *source*, never overwriting the input.

    The name reflects whatever distinguishes this conversion from another one to
    the same source: its resolution, or its chosen bitrate. Without that, doing
    720p and then 1080p -- or MP3 at 320k and then 128k -- silently collides on a
    single output file.
    """
    if profile.height:
        return source.with_name(f"{source.stem} ({profile.height}p){profile.extension}")
    if audio_bitrate and profile.allows_bitrate_choice():
        return source.with_name(f"{source.stem} ({audio_bitrate}){profile.extension}")
    return source.with_name(f"{source.stem} (converted){profile.extension}")


def build_command(
    ffmpeg_path: str,
    source: Path,
    target: Path,
    profile: ConversionProfile,
    overwrite: bool = False,
    audio_bitrate: str | None = None,
    stream_copy: bool = False,
    video_encoder: str | None = None,
) -> list[str]:
    """Assemble the FFmpeg argv for one conversion.

    Kept separate from execution so the exact arguments can be asserted in tests
    without needing FFmpeg installed.
    """
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-nostdin",
        "-y" if overwrite else "-n",
        "-progress",
        "pipe:1",
        "-nostats",
        "-stats_period",
        "0.25",
        "-i",
        str(source),
    ]

    if profile.audio_only:
        command += [
            "-map",
            "0:a:0?",
            "-vn",
            "-c:a",
            "copy" if stream_copy else profile.audio_codec or "aac",
        ]
        if not stream_copy:
            if profile.audio_codec == "libmp3lame":
                command += ["-threads", "0", "-compression_level", "2"]
            command += ["-b:a", audio_bitrate or profile.audio_bitrate]
            if profile.audio_sample_rate is not None:
                command += ["-ar", str(profile.audio_sample_rate)]
            if profile.audio_channels is not None:
                command += ["-ac", str(profile.audio_channels)]
        if profile.id3v2_version is not None:
            command += ["-id3v2_version", profile.id3v2_version]
    else:
        if stream_copy:
            command += ["-map", "0:v:0?", "-map", "0:a:0?", "-sn", "-dn", "-c", "copy"]
        else:
            encoder = video_encoder or profile.video_codec
            if encoder:
                command += ["-c:v", encoder]
                if encoder == "libx264":
                    command += [
                        "-preset",
                        profile.preset,
                        "-crf",
                        str(profile.crf),
                        "-threads",
                        "0",
                    ]
                else:
                    # Hardware encoders (NVENC, QSV, AMF)
                    hw_options = get_hw_encoder_options(encoder, profile.crf)
                    command.extend(hw_options)
                if profile.height:
                    command += ["-vf", f"scale=-2:{profile.height}"]
            command += ["-c:a", profile.audio_codec or "aac"]
            if audio_bitrate is not None:
                command += ["-b:a", audio_bitrate]
        if profile.container == "mp4":
            # Puts the index at the front so the file starts playing before it
            # has finished downloading to the player.
            command += ["-movflags", "+faststart"]

    command.append(str(target))
    return command


def _can_stream_copy(
    profile: ConversionProfile,
    streams: dict[str, dict[str, str]],
    audio_bitrate: str | None,
) -> bool:
    """Determine if stream copy (remux without re-encode) is possible."""
    if profile.audio_only:
        audio = streams.get("audio")
        expected_codec = _CODEC_NAMES.get(profile.audio_codec or "")
        if (
            audio is None
            or expected_codec != audio.get("codec_name")
            or (
                profile.audio_sample_rate is not None
                and audio.get("sample_rate") != str(profile.audio_sample_rate)
            )
            or (
                profile.audio_channels is not None
                and audio.get("channels") != str(profile.audio_channels)
            )
        ):
            return False
        target_bitrate = audio_bitrate or profile.audio_bitrate
        if target_bitrate.endswith("k"):
            try:
                return int(audio.get("bit_rate", "0")) == int(target_bitrate[:-1]) * 1000
            except ValueError:
                return False
        return False

    # For video: only stream copy if no scaling, same container, and codecs match
    if (
        profile.height is not None
        or audio_bitrate is not None
        or profile.container not in {"mp4", "mkv", "mov"}
    ):
        return False
    video = streams.get("video")
    if video is None or _CODEC_NAMES.get(profile.video_codec or "") != video.get("codec_name"):
        return False
    audio = streams.get("audio")
    return audio is None or _CODEC_NAMES.get(profile.audio_codec or "") == audio.get("codec_name")


def _probe_duration_with_ffprobe(source: Path, ffprobe_path: str) -> float | None:
    result = subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(source),
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        return None
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError):
        return None
    return duration if duration > 0 else None


def _probe_duration_with_ffmpeg(source: Path, ffmpeg_path: str) -> float | None:
    """Read the duration from *ffmpeg* itself.

    Needed because the packaged app bundles only ``ffmpeg.exe``. ``imageio_ffmpeg``
    ships no ``ffprobe`` alongside it, so relying on ffprobe alone would mean
    conversion progress never displays for end users. ``ffmpeg -i`` exits
    non-zero here by design -- it is a probe, not a transcode -- so the banner is
    parsed out of stderr and the exit status ignored.
    """
    result = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-i", str(source)],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    match = re.search(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)", result.stderr or "")
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    try:
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (TypeError, ValueError):
        return None
    return duration if duration > 0 else None


def probe_duration(
    source: Path,
    ffprobe_path: str | None = None,
    ffmpeg_path: str | None = None,
) -> float | None:
    """Return the media duration in seconds, or None when it cannot be read.

    Duration is only needed to turn FFmpeg's absolute progress into a fraction;
    a conversion without it still runs, it just reports indeterminate progress.
    """
    if ffprobe_path is None:
        ffprobe_path = find_ffprobe()
    if ffprobe_path is not None:
        duration = _probe_duration_with_ffprobe(source, ffprobe_path)
        if duration is not None:
            return duration

    if ffmpeg_path is None:
        ffmpeg_path = find_ffmpeg()
    if ffmpeg_path is None:
        return None
    return _probe_duration_with_ffmpeg(source, ffmpeg_path)


def _parse_progress(line: str) -> float | None:
    """Extract elapsed seconds from one ``-progress`` line.

    FFmpeg's ``out_time_us`` (and, confusingly, ``out_time_ms``) are both in
    microseconds despite the name.
    """
    key, _, value = line.partition("=")
    if key not in {"out_time_us", "out_time_ms"}:
        return None
    try:
        return int(value) / 1_000_000
    except (TypeError, ValueError):
        return None


class MediaConverter:
    """Runs conversions off the UI thread with progress and cancellation."""

    def __init__(
        self,
        ffmpeg_path: str | None = None,
        ffprobe_path: str | None = None,
    ) -> None:
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path

    def is_available(self) -> bool:
        """Whether a usable FFmpeg binary can be located."""
        return self.resolve_ffmpeg() is not None

    def resolve_ffmpeg(self) -> str | None:
        if self.ffmpeg_path is None:
            self.ffmpeg_path = find_ffmpeg()
        return self.ffmpeg_path

    def resolve_ffprobe(self) -> str | None:
        if self.ffprobe_path is None:
            self.ffprobe_path = find_ffprobe()
        return self.ffprobe_path

    def run(
        self,
        source: Path,
        profile: ConversionProfile | str,
        target: Path | None = None,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        overwrite: bool = False,
        audio_bitrate: str | None = None,
    ) -> Path:
        """Convert *source* and return the path of the finished file.

        Raises :class:`ConversionError` when FFmpeg is unavailable, the target
        already exists, or the conversion fails. ``InterruptedError`` is raised
        on cancellation.
        """
        resolved = get_profile(profile) if isinstance(profile, str) else profile

        if audio_bitrate is not None and audio_bitrate not in resolved.bitrate_options:
            expected = ", ".join(resolved.bitrate_options) or "none for this format"
            raise ConversionError(
                f"{audio_bitrate!r} is not a valid bitrate for {resolved.key} (expected {expected})"
            )

        ffmpeg_path = self.resolve_ffmpeg()
        if ffmpeg_path is None:
            raise ConversionError(
                "FFmpeg is not available. Install FFmpeg or the imageio-ffmpeg "
                "package to convert media files."
            )

        source = Path(source)
        if not source.is_file():
            raise ConversionError(f"Source file does not exist: {source}")

        target = (
            Path(target) if target is not None else default_target(source, resolved, audio_bitrate)
        )
        if target.resolve() == source.resolve():
            raise ConversionError("Refusing to overwrite the source file.")
        if target.exists() and not overwrite:
            raise ConversionError(f"Target already exists: {target}")
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Conversion cancelled")

        target.parent.mkdir(parents=True, exist_ok=True)
        # The staging file has to keep the real extension: FFmpeg infers the
        # output format from it, so a trailing ".converting" would make every
        # conversion fail with "unable to choose an output format".
        staging = target.with_name(f"{target.stem}.converting{target.suffix}")
        duration = probe_duration(source, self.resolve_ffprobe(), ffmpeg_path)
        streams = probe_streams(source, self.resolve_ffprobe())
        commands: list[list[str]] = []
        if _can_stream_copy(resolved, streams, audio_bitrate):
            commands.append(
                build_command(
                    ffmpeg_path,
                    source,
                    staging,
                    resolved,
                    overwrite=True,
                    audio_bitrate=audio_bitrate,
                    stream_copy=True,
                )
            )

        hardware_encoder = (
            preferred_h264_encoder(ffmpeg_path)
            if not resolved.audio_only and resolved.video_codec == "libx264"
            else "libx264"
        )
        commands.append(
            build_command(
                ffmpeg_path,
                source,
                staging,
                resolved,
                overwrite=True,
                audio_bitrate=audio_bitrate,
                video_encoder=hardware_encoder,
            )
        )
        if hardware_encoder != "libx264":
            commands.append(
                build_command(
                    ffmpeg_path,
                    source,
                    staging,
                    resolved,
                    overwrite=True,
                    audio_bitrate=audio_bitrate,
                    video_encoder="libx264",
                )
            )

        try:
            for attempt, command in enumerate(commands):
                try:
                    self._execute(command, duration, progress_callback, cancel_event)
                    if not staging.is_file() or staging.stat().st_size <= 0:
                        raise ConversionError("FFmpeg did not produce a valid output file.")
                    break
                except ConversionError:
                    staging.unlink(missing_ok=True)
                    if attempt + 1 == len(commands):
                        raise
                    logger.info("FFmpeg conversion path failed; trying the next fallback")
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Conversion cancelled")
            if not staging.is_file() or staging.stat().st_size <= 0:
                raise ConversionError("FFmpeg did not produce a valid output file.")
            staging.replace(target)
        except BaseException:
            # A cancelled or failed convert must not leave a half-written file
            # behind that looks like a finished download.
            staging.unlink(missing_ok=True)
            raise

        logger.info("Converted %s -> %s (%s)", source.name, target.name, resolved.key)
        return target

    def _execute(
        self,
        command: list[str],
        duration: float | None,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> None:
        """Drive FFmpeg, streaming progress and honouring cancellation."""
        # FFmpeg's real diagnostics go to a file rather than a pipe: a full pipe
        # buffer would deadlock the process while we are busy reading progress.
        with tempfile.TemporaryFile(mode="w+b") as diagnostics:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=diagnostics,
                text=True,
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert process.stdout is not None
            try:
                for line in process.stdout:
                    if cancel_event is not None and cancel_event.is_set():
                        process.kill()
                        raise InterruptedError("Conversion cancelled")
                    if progress_callback is None or duration is None:
                        continue
                    elapsed = _parse_progress(line.strip())
                    if elapsed is not None:
                        progress_callback(min(1.0, elapsed / duration))
            finally:
                process.wait()
                process.stdout.close()

            returncode = process.returncode

            if returncode != 0:
                diagnostics.seek(0)
                detail = diagnostics.read().decode("utf-8", "replace").strip()
                tail = detail.splitlines()[-5:] if detail else []
                raise ConversionError(
                    "FFmpeg exited with status "
                    f"{returncode}." + (" " + " | ".join(tail) if tail else "")
                )

            if progress_callback is not None and duration is not None:
                progress_callback(1.0)


def conversion_profiles() -> list[ConversionProfile]:
    """Profiles that make sense for a given source file."""
    return list(PROFILES.values())


def suggest_profiles(source: Path | str) -> list[ConversionProfile]:
    """Return the profiles worth offering for *source*.

    Audio extraction is pointless on a file that is already audio, and video
    transcoding is pointless on a file with no video stream.
    """
    path = Path(source)
    if path.suffix.lower() in AUDIO_EXTENSIONS:
        return [profile for profile in PROFILES.values() if profile.audio_only]
    if path.suffix.lower() in VIDEO_EXTENSIONS:
        return list(PROFILES.values())
    return [PROFILES["mp4"], PROFILES["mp3"]]
