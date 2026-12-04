from __future__ import annotations

import base64
import binascii
import hashlib
import socket
import tempfile
from dataclasses import replace
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from markdown_it.common.normalize_url import normalizeLink
from mddocx.config import ImageConfig, ResourcePolicy
from mddocx.diagnostics import Diagnostic, MddocxError
from mddocx.input_versions import read_input_bytes, record_missing_input, tracking_inputs
from mddocx.output import atomic_write_bytes
from .media import MediaInfo
from .models import ResourceFallback, ResourceRequest, ResourceResolution, ResolvedImage
from .network import validate_remote_url
from .paths import local_image_path
from .preparation import prepare_image


_IMAGE_MIMES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}


class _SafeRedirectHandler(HTTPRedirectHandler):
    def __init__(self, resolver: "ResourceResolver") -> None:
        super().__init__()
        self.resolver = resolver
        self.count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.count += 1
        if self.count > self.resolver.policy.max_redirects:
            raise MddocxError(
                Diagnostic("error", "RESOURCE210", "Remote resource exceeded redirect limit.")
            )
        target = urljoin(req.full_url, newurl)
        self.resolver._validate_remote_url(target)
        return super().redirect_request(req, fp, code, msg, headers, target)


class ResourceResolver:
    def __init__(self, base_dir: Path, policy: ResourcePolicy, images: ImageConfig | None = None):
        self.base_dir = base_dir.resolve()
        self.policy = policy
        self.images = images or ImageConfig()
        self._temp = tempfile.TemporaryDirectory(prefix="mddocx-")
        self.temp_dir = Path(self._temp.name)
        self._remote_images: dict[str, ResolvedImage] = {}
        self._local_snapshots: dict[Path, Path] = {}
        self.cache_dir = (
            Path(policy.cache_directory).expanduser().resolve() if policy.cache_directory else None
        )
        if self.cache_dir and policy.cache_remote_resources:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def close(self) -> None:
        self._temp.cleanup()

    def resolve(self, source: str) -> Path:
        """Compatibility API: resolve an image or raise its diagnostic."""
        result = self.resolve_image(ResourceRequest(source=source))
        if isinstance(result, ResourceFallback):
            raise MddocxError(result.diagnostic)
        return result.path

    def resolve_image(self, request: ResourceRequest) -> ResourceResolution:
        """Resolve an image without making ordinary conversion failures fatal."""
        try:
            cached = self._remote_images.get(request.source)
            if cached is not None and self.policy.allow_remote_resources:
                return replace(cached, from_cache=True)
            path, info, source_url, from_cache = self._acquire(request.source)
            result = ResolvedImage(
                path=path,
                source_url=source_url,
                media_type=info.media_type,
                format=info.format,  # type: ignore[arg-type]
                width_px=info.width,
                height_px=info.height,
                frame_count=info.frames,
                from_cache=from_cache,
            )
            if source_url is not None and self.policy.cache_remote_resources:
                self._remote_images[request.source] = replace(result)
            return result
        except MddocxError as exc:
            diagnostic = exc.diagnostic
            diagnostic.source_file = request.source_file
            diagnostic.line = request.line
            mode = getattr(self.policy, "image_failure", "clickable_fallback")
            if mode == "error":
                raise
            diagnostic.severity = "warning"
            return ResourceFallback(
                request.source, self._fallback_reason(diagnostic.code), diagnostic
            )

    def _acquire(self, source: str) -> tuple[Path, MediaInfo, str | None, bool]:
        try:
            parsed = urlparse(source)
        except ValueError as exc:
            raise MddocxError(
                Diagnostic("error", "RESOURCE208", "Malformed image resource URL.")
            ) from exc
        if parsed.scheme.lower() == "data":
            path = self._resolve_data_uri(source)
        elif parsed.scheme or parsed.netloc:
            return self._resolve_remote(source)
        else:
            path = self._resolve_local(source)
        prepared, info = self._prepare_image(path)
        return prepared, info, None, False

    @staticmethod
    def _fallback_reason(code: str) -> str:
        return {
            "RESOURCE201": "blocked",
            "RESOURCE204": "not_found",
            "RESOURCE205": "too_large",
            "RESOURCE206": "not_image",
            "RESOURCE207": "http_error",
            "RESOURCE212": "timeout",
            "IMAGE204": "invalid_image",
            "IMAGE201": "unsupported_format",
            "IMAGE202": "unsupported_format",
            "IMAGE203": "unsupported_format",
        }.get(code, "invalid_image")

    def _resolve_data_uri(self, source: str) -> Path:
        """Decode a bounded inline image without treating it as a remote resource."""
        try:
            metadata, payload = source.split(",", 1)
        except ValueError as exc:
            raise MddocxError(
                Diagnostic("error", "IMAGE210", "Malformed image data URI: missing payload.")
            ) from exc

        parts = metadata[5:].split(";")
        mime = parts[0].lower()
        parameters = {part.lower() for part in parts[1:] if part}
        if mime not in _IMAGE_MIMES:
            raise MddocxError(
                Diagnostic("error", "IMAGE201", f"Unsupported inline image MIME type: {mime}")
            )
        if "base64" not in parameters:
            raise MddocxError(
                Diagnostic("error", "IMAGE210", "Inline images must use Base64-encoded data URIs.")
            )

        compact = "".join(payload.split())
        # Check the maximum possible decoded length before allocating the byte buffer.
        if (len(compact) * 3) // 4 > self.policy.max_resource_size + 2:
            raise MddocxError(
                Diagnostic("error", "RESOURCE205", "Inline image exceeds configured size limit.")
            )
        try:
            data = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise MddocxError(
                Diagnostic("error", "IMAGE210", "Inline image contains invalid Base64 data.")
            ) from exc
        if len(data) > self.policy.max_resource_size:
            raise MddocxError(
                Diagnostic("error", "RESOURCE205", "Inline image exceeds configured size limit.")
            )

        suffix = _IMAGE_MIMES[mime]
        target = self.temp_dir / f"{hashlib.sha256(data).hexdigest()}{suffix}"
        if not target.exists():
            target.write_bytes(data)
        return target

    def _resolve_local(self, source: str) -> Path:
        candidate = local_image_path(self.base_dir, source)
        try:
            candidate.relative_to(self.base_dir)
        except ValueError as exc:
            raise MddocxError(
                Diagnostic("error", "RESOURCE203", "Resource path escapes the Markdown directory.")
            ) from exc
        if not candidate.is_file():
            record_missing_input(candidate)
            raise MddocxError(Diagnostic("error", "RESOURCE204", f"Resource not found: {source}"))
        if candidate.stat().st_size > self.policy.max_resource_size:
            raise MddocxError(
                Diagnostic("error", "RESOURCE205", "Resource exceeds configured size limit.")
            )
        if not tracking_inputs():
            return candidate
        if candidate in self._local_snapshots:
            return self._local_snapshots[candidate]
        data = read_input_bytes(candidate, max_bytes=self.policy.max_resource_size)
        if len(data) > self.policy.max_resource_size:
            raise MddocxError(
                Diagnostic("error", "RESOURCE205", "Resource exceeds configured size limit.")
            )
        snapshot = self.temp_dir / hashlib.sha256(data).hexdigest() / candidate.name
        snapshot.parent.mkdir(exist_ok=True)
        snapshot.write_bytes(data)
        self._local_snapshots[candidate] = snapshot
        return snapshot

    def _resolve_remote(self, source: str) -> tuple[Path, MediaInfo, str, bool]:
        if not self.policy.allow_remote_resources:
            raise MddocxError(
                Diagnostic(
                    "error",
                    "RESOURCE201",
                    "Remote resources are blocked by the active resource policy.",
                    remediation=(
                        "Allow remote resources in configuration or use "
                        "--allow-remote-resources for this render."
                    ),
                )
            )
        source = normalizeLink(source)
        self._validate_remote_url(source)
        # Prepared images depend on conversion settings as well as the source URL.
        cache_signature = (
            f"v2:{self.images.svg_conversion}:{self.images.svg_dpi}:"
            f"{self.images.webp_conversion}:{source}"
        )
        cache_key = hashlib.sha256(cache_signature.encode("utf-8")).hexdigest()
        if self.cache_dir and self.policy.cache_remote_resources:
            for cached in sorted(self.cache_dir.glob(f"{cache_key}.*")):
                try:
                    if (
                        not cached.is_file()
                        or cached.stat().st_size > self.policy.max_resource_size
                    ):
                        continue
                    prepared, info = self._prepare_image(cached)
                except (OSError, MddocxError):
                    # A damaged or concurrently removed entry must not poison the URL.
                    continue
                return prepared, info, source, True

        handler = _SafeRedirectHandler(self)
        opener = build_opener(handler)
        req = Request(source, headers={"User-Agent": "mddocx-native (image fetch)"})
        try:
            with opener.open(req, timeout=self.policy.timeout_seconds) as response:
                final_url = response.geturl()
                self._validate_remote_url(final_url)
                target = self.temp_dir / f"{cache_key}.download"
                total = 0
                with target.open("wb") as f:
                    while True:
                        chunk = response.read(64 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > self.policy.max_resource_size:
                            f.close()
                            target.unlink(missing_ok=True)
                            raise MddocxError(
                                Diagnostic(
                                    "error",
                                    "RESOURCE205",
                                    "Remote resource exceeds configured size limit.",
                                )
                            )
                        f.write(chunk)
        except MddocxError:
            raise
        except (TimeoutError, socket.timeout) as exc:
            raise MddocxError(
                Diagnostic("error", "RESOURCE212", f"Remote image timed out: {source}")
            ) from exc
        except (HTTPError, URLError, HTTPException, OSError) as exc:
            raise MddocxError(
                Diagnostic("error", "RESOURCE207", f"Unable to download remote resource: {source}")
            ) from exc
        try:
            prepared, info = self._prepare_image(target)
        except MddocxError:
            target.unlink(missing_ok=True)
            raise
        if self.cache_dir and self.policy.cache_remote_resources:
            # Cache keys include the canonical final URL and response validators.
            validators = "|".join(
                (
                    final_url,
                    response.headers.get("ETag", ""),
                    response.headers.get("Last-Modified", ""),
                )
            )
            validated_key = hashlib.sha256(validators.encode("utf-8")).hexdigest()[:16]
            cached = self.cache_dir / f"{cache_key}.{validated_key}{info.suffix}"
            atomic_write_bytes(cached, prepared.read_bytes())
            prepared = cached
        return prepared, info, final_url, False

    def _validate_remote_url(self, url: str) -> None:
        validate_remote_url(url, self.policy)

    def _prepare_image(self, path: Path) -> tuple[Path, MediaInfo]:
        return prepare_image(path, temp_dir=self.temp_dir, policy=self.policy, images=self.images)
