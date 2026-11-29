from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from ..core.cancel_token import CancelToken
from ..exceptions import CancelledError, ConversionError
from ..protocols import ConverterProtocol

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".ts"}
)
AUDIO_EXTENSIONS = frozenset({".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav"})


@dataclass(frozen=True)
class ConversionProfile:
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
    bitrate_options: tuple[str, ...] = ()

    def allows_bitrate_choice(self) -> bool:
        return bool(self.bitrate_options)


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

PROFILES: dict[str, ConversionProfile] = {
    profile.key: replace(
        profile, bitrate_options=BITRATE_PRESETS.get(profile.audio_codec or "", ())
    )
    for profile in _BASE_PROFILES
}


def get_profile(key: str) -> ConversionProfile:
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
                    hw_options = get_hw_encoder_options(encoder, profile.crf)
                    command.extend(hw_options)
                if profile.height:
                    command += ["-vf", f"scale=-2:{profile.height}"]
            command += ["-c:a", profile.audio_codec or "aac"]
            if audio_bitrate is not None:
                command += ["-b:a", audio_bitrate]
        if profile.container == "mp4":
            command += ["-movflags", "+faststart"]

    command.append(str(target))
    return command


def _can_stream_copy(
    profile: ConversionProfile,
    streams: dict[str, dict[str, str]],
    audio_bitrate: str | None,
) -> bool:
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
    key, _, value = line.partition("=")
    if key not in {"out_time_us", "out_time_ms"}:
        return None
    try:
        return int(value) / 1_000_000
    except (TypeError, ValueError):
        return None


def find_ffmpeg() -> str | None:
    import shutil

    return shutil.which("ffmpeg")


def find_ffprobe() -> str | None:
    import shutil

    return shutil.which("ffprobe")


def preferred_h264_encoder(ffmpeg_path: str) -> str:
    result = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    encoders = result.stdout
    if "h264_nvenc" in encoders:
        return "h264_nvenc"
    if "h264_qsv" in encoders:
        return "h264_qsv"
    if "h264_amf" in encoders:
        return "h264_amf"
    return "libx264"


def get_hw_encoder_options(encoder: str, crf: int) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-preset", "p4", "-cq", str(crf), "-rc", "vbr"]
    if encoder == "h264_qsv":
        return ["-preset", "veryfast", "-global_quality", str(crf)]
    if encoder == "h264_amf":
        return ["-quality", "balanced", "-qp_i", str(crf), "-qp_p", str(crf + 2)]
    return []


def probe_streams(source: Path, ffprobe_path: str) -> dict[str, dict[str, str]]:
    import json

    result = subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,bit_rate,sample_rate,channels",
            "-of",
            "json",
            str(source),
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        return {}
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}
    streams: dict[str, dict[str, str]] = {}
    for stream in data.get("streams", []):
        codec_type = stream.get("codec_type")
        if codec_type in ("video", "audio"):
            streams[codec_type] = {
                "codec_name": stream.get("codec_name", ""),
                "bit_rate": str(stream.get("bit_rate", 0)),
                "sample_rate": str(stream.get("sample_rate", 0)),
                "channels": str(stream.get("channels", 0)),
            }
    return streams


class ConversionService(ConverterProtocol):
    def __init__(self) -> None:
        self._ffmpeg_path: str | None = None
        self._ffprobe_path: str | None = None

    def is_available(self) -> bool:
        return self.resolve_ffmpeg() is not None

    def resolve_ffmpeg(self) -> str | None:
        if self._ffmpeg_path is None:
            self._ffmpeg_path = find_ffmpeg()
        return self._ffmpeg_path

    def resolve_ffprobe(self) -> str | None:
        if self._ffprobe_path is None:
            self._ffprobe_path = find_ffprobe()
        return self._ffprobe_path

    def suggest_profiles(self, source: Path) -> list[str]:
        if source.suffix.lower() in AUDIO_EXTENSIONS:
            return [p.key for p in PROFILES.values() if p.audio_only]
        if source.suffix.lower() in VIDEO_EXTENSIONS:
            return list(PROFILES.keys())
        return ["mp4", "mp3"]

    async def convert(
        self,
        source: Path,
        profile: str,
        progress: Callable[[float], None] | None = None,
        cancel: CancelToken | None = None,
        audio_bitrate: str | None = None,
    ) -> Path:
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

        target = default_target(source, resolved, audio_bitrate)
        if target.resolve() == source.resolve():
            raise ConversionError("Refusing to overwrite the source file.")
        if target.exists():
            raise ConversionError(f"Target already exists: {target}")
        if cancel and cancel.is_cancelled:
            raise CancelledError("Conversion cancelled")

        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.with_name(f"{target.stem}.converting{target.suffix}")
        ffprobe_path = self.resolve_ffprobe()
        if ffprobe_path is None:
            raise ConversionError(
                "FFprobe is not available. Install FFmpeg or the imageio-ffmpeg package.",
                source=source,
                profile=profile,
            )
        duration = probe_duration(source, ffprobe_path, ffmpeg_path)
        streams = probe_streams(source, ffprobe_path)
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

        loop = asyncio.get_event_loop()

        def run_conversion() -> Path:
            for attempt, command in enumerate(commands):
                try:
                    self._execute(command, duration, progress, cancel)
                    if not staging.is_file() or staging.stat().st_size <= 0:
                        raise ConversionError("FFmpeg did not produce a valid output file.")
                    break
                except ConversionError:
                    staging.unlink(missing_ok=True)
                    if attempt + 1 == len(commands):
                        raise
                    logger.info("FFmpeg conversion path failed; trying the next fallback")
            if cancel and cancel.is_cancelled:
                raise CancelledError("Conversion cancelled")
            if not staging.is_file() or staging.stat().st_size <= 0:
                raise ConversionError("FFmpeg did not produce a valid output file.")
            staging.replace(target)
            return target

        try:
            return await loop.run_in_executor(None, run_conversion)
        except BaseException:
            staging.unlink(missing_ok=True)
            raise

    def _execute(
        self,
        command: list[str],
        duration: float | None,
        progress: Callable[[float], None] | None,
        cancel: CancelToken | None,
    ) -> None:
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
                    if cancel and cancel.is_cancelled:
                        process.kill()
                        raise CancelledError("Conversion cancelled")
                    if progress is None or duration is None:
                        continue
                    elapsed = _parse_progress(line.strip())
                    if elapsed is not None:
                        progress(min(1.0, elapsed / duration))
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

            if progress is not None and duration is not None:
                progress(1.0)


def conversion_profiles() -> list[ConversionProfile]:
    return list(PROFILES.values())
