from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from .structured_logging import get_logger

logger = get_logger(__name__)


class HealthStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


@dataclass
class HealthCheckResult:
    name: str
    status: HealthStatus
    message: str = ""
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass
class HealthReport:
    status: HealthStatus
    checks: list[HealthCheckResult] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    version: str = "unknown"

    @property
    def is_healthy(self) -> bool:
        return self.status == HealthStatus.HEALTHY

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "version": self.version,
            "timestamp": self.timestamp,
            "checks": [
                {
                    "name": c.name,
                    "status": c.status.value,
                    "message": c.message,
                    "duration_ms": c.duration_ms,
                    "metadata": c.metadata,
                }
                for c in self.checks
            ],
        }


class HealthChecker:
    """Application health checker with multiple check types."""

    def __init__(self, version: str = "unknown"):
        self._version = version
        self._checks: dict[str, Callable[[], HealthCheckResult]] = {}
        self._async_checks: dict[str, Callable[[], Any]] = {}

    def register_check(self, name: str, check_fn: Callable[[], HealthCheckResult]) -> None:
        """Register a synchronous health check."""
        self._checks[name] = check_fn

    def register_async_check(self, name: str, check_fn: Callable[[], Any]) -> None:
        """Register an asynchronous health check."""
        self._async_checks[name] = check_fn

    def run_checks(self) -> HealthReport:
        """Run all registered health checks synchronously."""
        results = []

        for name, check_fn in self._checks.items():
            start = time.perf_counter()
            try:
                result = check_fn()
                result.duration_ms = (time.perf_counter() - start) * 1000
                results.append(result)
            except Exception as e:
                results.append(
                    HealthCheckResult(
                        name=name,
                        status=HealthStatus.UNHEALTHY,
                        message=f"Check failed: {e}",
                        duration_ms=(time.perf_counter() - start) * 1000,
                    )
                )

        overall_status = self._compute_overall_status(results)
        return HealthReport(status=overall_status, checks=results, version=self._version)

    async def run_checks_async(self) -> HealthReport:
        """Run all registered health checks asynchronously."""
        results = []

        # Run sync checks
        for name, check_fn in self._checks.items():
            start = time.perf_counter()
            try:
                result = check_fn()
                result.duration_ms = (time.perf_counter() - start) * 1000
                results.append(result)
            except Exception as e:
                results.append(
                    HealthCheckResult(
                        name=name,
                        status=HealthStatus.UNHEALTHY,
                        message=f"Check failed: {e}",
                        duration_ms=(time.perf_counter() - start) * 1000,
                    )
                )

        # Run async checks
        for name, check_fn in self._async_checks.items():
            start = time.perf_counter()
            try:
                result = await check_fn()
                if isinstance(result, HealthCheckResult):
                    result.duration_ms = (time.perf_counter() - start) * 1000
                    results.append(result)
                else:
                    results.append(
                        HealthCheckResult(
                            name=name,
                            status=HealthStatus.HEALTHY,
                            message="OK",
                            duration_ms=(time.perf_counter() - start) * 1000,
                        )
                    )
            except Exception as e:
                results.append(
                    HealthCheckResult(
                        name=name,
                        status=HealthStatus.UNHEALTHY,
                        message=f"Check failed: {e}",
                        duration_ms=(time.perf_counter() - start) * 1000,
                    )
                )

        overall_status = self._compute_overall_status(results)
        return HealthReport(status=overall_status, checks=results, version=self._version)

    def _compute_overall_status(self, results: list[HealthCheckResult]) -> HealthStatus:
        if not results:
            return HealthStatus.HEALTHY

        has_unhealthy = any(r.status == HealthStatus.UNHEALTHY for r in results)
        has_degraded = any(r.status == HealthStatus.DEGRADED for r in results)

        if has_unhealthy:
            return HealthStatus.UNHEALTHY
        if has_degraded:
            return HealthStatus.DEGRADED
        return HealthStatus.HEALTHY


# Built-in health checks
def create_disk_space_check(
    path: Path, min_free_gb: float = 1.0
) -> Callable[[], HealthCheckResult]:
    """Create a disk space health check."""

    def check() -> HealthCheckResult:
        import shutil

        total, used, free = shutil.disk_usage(path)
        free_gb = free / (1024**3)

        if free_gb < min_free_gb:
            return HealthCheckResult(
                name="disk_space",
                status=HealthStatus.UNHEALTHY,
                message=f"Insufficient disk space: {free_gb:.2f}GB free (minimum {min_free_gb}GB)",
                metadata={"free_gb": free_gb, "total_gb": total / (1024**3)},
            )

        status = HealthStatus.HEALTHY if free_gb > min_free_gb * 2 else HealthStatus.DEGRADED
        return HealthCheckResult(
            name="disk_space",
            status=status,
            message=f"Disk space OK: {free_gb:.2f}GB free",
            metadata={"free_gb": free_gb, "total_gb": total / (1024**3)},
        )

    return check


def create_ffmpeg_check(ffmpeg_path: str | None = None) -> Callable[[], HealthCheckResult]:
    """Create an FFmpeg availability check."""

    def check() -> HealthCheckResult:
        import shutil
        import subprocess

        path = ffmpeg_path or shutil.which("ffmpeg")
        if not path:
            return HealthCheckResult(
                name="ffmpeg",
                status=HealthStatus.UNHEALTHY,
                message="FFmpeg not found in PATH",
            )

        try:
            result = subprocess.run(
                [path, "-version"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=5,
            )
            if result.returncode != 0:
                return HealthCheckResult(
                    name="ffmpeg",
                    status=HealthStatus.UNHEALTHY,
                    message=f"FFmpeg returned error: {result.stderr}",
                )

            version_line = result.stdout.split("\n")[0]
            return HealthCheckResult(
                name="ffmpeg",
                status=HealthStatus.HEALTHY,
                message="FFmpeg available",
                metadata={"path": path, "version": version_line},
            )
        except Exception as e:
            return HealthCheckResult(
                name="ffmpeg",
                status=HealthStatus.UNHEALTHY,
                message=f"FFmpeg check failed: {e}",
            )

    return check


def create_network_check(
    url: str = "https://www.google.com", timeout: float = 5.0
) -> Callable[[], HealthCheckResult]:
    """Create a network connectivity check."""

    def check() -> HealthCheckResult:
        import urllib.error
        import urllib.request

        start = time.perf_counter()
        try:
            req = urllib.request.Request(url, method="HEAD")
            req.add_header("User-Agent", "HealthCheck/1.0")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                latency_ms = (time.perf_counter() - start) * 1000
                if resp.status < 400:
                    return HealthCheckResult(
                        name="network",
                        status=HealthStatus.HEALTHY,
                        message=f"Network OK ({latency_ms:.0f}ms)",
                        metadata={"latency_ms": latency_ms, "status": resp.status},
                    )
                else:
                    return HealthCheckResult(
                        name="network",
                        status=HealthStatus.DEGRADED,
                        message=f"Network returned {resp.status}",
                        metadata={"latency_ms": latency_ms, "status": resp.status},
                    )
        except urllib.error.URLError as e:
            return HealthCheckResult(
                name="network",
                status=HealthStatus.UNHEALTHY,
                message=f"Network unreachable: {e}",
            )
        except Exception as e:
            return HealthCheckResult(
                name="network",
                status=HealthStatus.UNHEALTHY,
                message=f"Network check failed: {e}",
            )

    return check


def create_queue_check(queue_path: Path) -> Callable[[], HealthCheckResult]:
    """Create a queue file health check."""

    def check() -> HealthCheckResult:
        if not queue_path.exists():
            return HealthCheckResult(
                name="queue_file",
                status=HealthStatus.HEALTHY,
                message="Queue file does not exist (empty queue)",
            )

        try:
            with queue_path.open("r") as f:
                data = json.load(f)

            item_count = len(data) if isinstance(data, list) else 0
            return HealthCheckResult(
                name="queue_file",
                status=HealthStatus.HEALTHY,
                message=f"Queue file OK ({item_count} items)",
                metadata={"item_count": item_count, "path": str(queue_path)},
            )
        except json.JSONDecodeError as e:
            return HealthCheckResult(
                name="queue_file",
                status=HealthStatus.UNHEALTHY,
                message=f"Queue file corrupted: {e}",
                metadata={"path": str(queue_path)},
            )
        except Exception as e:
            return HealthCheckResult(
                name="queue_file",
                status=HealthStatus.UNHEALTHY,
                message=f"Queue check failed: {e}",
            )

    return check


# Global health checker
_health_checker: HealthChecker | None = None


def get_health_checker(version: str = "unknown") -> HealthChecker:
    global _health_checker
    if _health_checker is None:
        _health_checker = HealthChecker(version)
        # Register default checks
        from download_manager.config_v2 import get_settings

        settings = get_settings()

        _health_checker.register_check(
            "disk_space", create_disk_space_check(settings.output_directory)
        )
        _health_checker.register_check("ffmpeg", create_ffmpeg_check())
        _health_checker.register_check("network", create_network_check())
        _health_checker.register_check("queue_file", create_queue_check(settings.queue_path))
    return _health_checker
