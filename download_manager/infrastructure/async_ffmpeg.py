from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from ..core.cancel_token import CancelToken
from ..exceptions import CancelledError, ConversionError

logger = logging.getLogger(__name__)


class AsyncFFmpeg:
    def __init__(self, ffmpeg_path: str | None = None):
        self._ffmpeg_path = ffmpeg_path

    def resolve_ffmpeg(self) -> str | None:
        if self._ffmpeg_path is None:
            import shutil

            self._ffmpeg_path = shutil.which("ffmpeg")
        return self._ffmpeg_path

    async def run(
        self,
        args: list[str],
        progress: Callable[[float], None] | None = None,
        cancel: CancelToken | None = None,
        duration: float | None = None,
    ) -> tuple[int, str, str]:
        ffmpeg_path = self.resolve_ffmpeg()
        if ffmpeg_path is None:
            raise ConversionError("FFmpeg not found")

        command = [ffmpeg_path] + args

        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        assert process.stdout is not None
        assert process.stderr is not None
        stderr_lines: list[str] = []

        try:
            while True:
                if cancel and cancel.is_cancelled:
                    process.kill()
                    await process.wait()
                    raise CancelledError("Conversion cancelled")

                # Read stdout for progress
                line = await process.stdout.readline()
                if not line:
                    break
                line_str = line.decode("utf-8", errors="replace").strip()
                if progress and duration and duration > 0:
                    elapsed = self._parse_progress(line_str)
                    if elapsed is not None:
                        progress(min(1.0, elapsed / duration))

            # Read remaining stderr
            stderr_data = await process.stderr.read()
            stderr_str = stderr_data.decode("utf-8", errors="replace")
            stderr_lines = stderr_str.splitlines()

            await process.wait()

            if process.returncode != 0:
                tail = stderr_lines[-5:] if stderr_lines else []
                raise ConversionError(
                    f"FFmpeg exited with status {process.returncode}"
                    + (" " + " | ".join(tail) if tail else "")
                )

            return process.returncode, "", "\n".join(stderr_lines)

        except BaseException:
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise

    def _parse_progress(self, line: str) -> float | None:
        key, _, value = line.partition("=")
        if key not in {"out_time_us", "out_time_ms"}:
            return None
        try:
            return int(value) / 1_000_000
        except (TypeError, ValueError):
            return None
