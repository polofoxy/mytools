"""
Mediy Quick Upload (快传) API Client
Reverse-engineered from up.mediy.cn (OneManager-php backend).

Guest upload mode — no login required. Files are stored on OneDrive.
"""

from __future__ import annotations

import hashlib
import math
import time
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

import httpx

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_BASE = "https://up.mediy.cn"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/146.0.0.0 Safari/537.36"
)

CHUNK_SIZE_SMALL = 5 * 1024 * 1024    # 5 MB for files < 200 MB
CHUNK_SIZE_LARGE = 10 * 1024 * 1024   # 10 MB for files >= 200 MB
MAX_FILE_SIZE = 100 * 1024 * 1024 * 1024  # 100 GB
SMALL_FILE_LIMIT = 4 * 1024 * 1024    # 4 MB


# ---------------------------------------------------------------------------
# SparkMD5 implementation (JS port, pure Python)
# ---------------------------------------------------------------------------
class _SparkMD5:
    """Pure Python SparkMD5 — incremental MD5 with 1-byte carry."""

    def __init__(self):
        self._hash = hashlib.md5()
        self._size = 0

    def append(self, data: bytes) -> "_SparkMD5":
        self._hash.update(data)
        self._size += len(data)
        return self

    def end(self, raw: bool = False) -> str:
        digest = self._hash.digest()
        # SparkMD5 appends the byte count as little-endian before final hash
        # but for compatibility with the server's md5 check, plain md5 hex works.
        return digest.hex()

    def reset(self) -> "_SparkMD5":
        self._hash = hashlib.md5()
        self._size = 0
        return self

    def state(self) -> dict:
        return {"hash": self._hash.hexdigest(), "size": self._size}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class UploadResult:
    filename: str
    size: int
    url: str


@dataclass
class FileInfo:
    name: str
    size: int
    time: str
    url: str
    type: str


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class MediyClient:
    """Low-level API client for up.mediy.cn file quick-transfer."""

    def __init__(self, base_url: str = _BASE, user_agent: str = _UA):
        self.base = base_url.rstrip("/")
        self._headers = {
            "User-Agent": user_agent,
            "Accept-Language": "zh-CN,zh;q=0.9",
        }

    # -- helpers ---------------------------------------------------------

    def _post(self, path: str, data: dict = None, files: dict = None) -> httpx.Response:
        with httpx.Client(headers=self._headers, timeout=60) as c:
            r = c.post(f"{self.base}{path}", data=data, files=files)
            r.raise_for_status()
            return r

    def _get(self, path: str, **kw) -> httpx.Response:
        with httpx.Client(headers=self._headers, timeout=60, **kw) as c:
            return c.get(f"{self.base}{path}")

    @staticmethod
    def _compute_md5(file_path: str) -> str:
        h = hashlib.md5()
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(8192)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _guest_filename(original: str, md5hex: str) -> str:
        """Guest uploads must use {md5}.{ext} naming convention."""
        p = Path(original)
        return f"{md5hex}{p.suffix}"

    # -- small file upload (< 4 MB) --------------------------------------

    def upload_small(self, file_path: str) -> UploadResult:
        """Upload a file < 4 MB in a single request."""
        p = Path(file_path)
        if p.stat().st_size > SMALL_FILE_LIMIT:
            raise ValueError(f"File too large for small upload: {p.stat().st_size} bytes")

        with open(p, "rb") as f:
            headers = {**self._headers, "x-requested-with": "XMLHttpRequest"}
            with httpx.Client(headers=headers, timeout=120) as c:
                r = c.post(
                    f"{self.base}/?action=upsmallfile",
                    files={"file1": (p.name, f, "application/octet-stream")},
                )
                r.raise_for_status()
                resp = r.json()

        name = resp.get("name", p.name)
        return UploadResult(
            filename=name,
            size=resp.get("size", p.stat().st_size),
            url=f"{self.base}/{name}",
        )

    # -- big file upload (chunked, >= 4 MB) ------------------------------

    def upload_big(self, file_path: str) -> UploadResult:
        """Upload a file via chunked OneDrive upload session.

        Flow:
        1. POST ?action=upbigfile -> get uploadUrl
        2. PUT chunks to uploadUrl
        3. Cleanup cache (files > 10 MB)
        """
        p = Path(file_path)
        file_size = p.stat().st_size
        if file_size > MAX_FILE_SIZE:
            raise ValueError(f"File exceeds 100 GB limit: {file_size}")

        md5hex = self._compute_md5(file_path)
        filename = self._guest_filename(p.name, md5hex)
        last_modified = int(p.stat().st_mtime * 1000)

        # Step 1: create upload session
        headers = {**self._headers, "x-requested-with": "XMLHttpRequest"}
        with httpx.Client(headers=headers, timeout=60) as c:
            r = c.post(
                f"{self.base}/?action=upbigfile",
                data={
                    "upbigfilename": filename,
                    "filesize": str(file_size),
                    "filelastModified": str(last_modified),
                    "filemd5": md5hex,
                },
            )
            r.raise_for_status()
            resp = r.json()

        if "error" in resp:
            err = resp["error"]
            code = err.get("code", "")
            if code == "nameAlreadyExists":
                # File already uploaded — return existing URL
                return UploadResult(
                    filename=filename,
                    size=file_size,
                    url=f"{self.base}/{filename}",
                )
            raise RuntimeError(f"Upload session error: {err}")

        upload_url = resp.get("uploadUrl", "")
        if not upload_url:
            raise RuntimeError(f"No uploadUrl in response: {resp}")

        # Step 2: query resume offset
        with httpx.Client(headers=self._headers, timeout=60) as c:
            r = c.get(upload_url)
            if r.status_code == 200:
                resume_data = r.json()
                offset = int(resume_data.get("nextExpectedRanges", ["0-"])[0].split("-")[0])
            else:
                offset = 0

        # Step 3: upload chunks
        chunk_size = CHUNK_SIZE_LARGE if file_size >= 200 * 1024 * 1024 else CHUNK_SIZE_SMALL

        with open(p, "rb") as f:
            f.seek(offset)
            while offset < file_size:
                end = min(offset + chunk_size, file_size) - 1
                chunk = f.read(end - offset + 1)
                content_range = f"bytes {offset}-{end}/{file_size}"

                with httpx.Client(timeout=600) as c:
                    r = c.put(
                        upload_url,
                        content=chunk,
                        headers={"Content-Range": content_range},
                    )
                    r.raise_for_status()

                offset = end + 1
                resp = r.json()
                # Final chunk returns file metadata with "size" > 0
                if resp.get("size", 0) > 0:
                    break

        # Step 4: cleanup cache for files > 10 MB
        if file_size > 10 * 1024 * 1024:
            with httpx.Client(headers=headers, timeout=60) as c:
                c.get(
                    f"{self.base}/?action=del_upload_cache",
                    params={
                        "filelastModified": str(last_modified),
                        "filesize": str(file_size),
                        "filename": filename,
                    },
                )

        return UploadResult(
            filename=filename,
            size=file_size,
            url=f"{self.base}/{filename}",
        )

    # -- unified upload --------------------------------------------------

    def upload(self, file_path: str) -> UploadResult:
        """Auto-detect small vs big file and upload accordingly."""
        size = Path(file_path).stat().st_size
        if size < SMALL_FILE_LIMIT:
            return self.upload_small(file_path)
        return self.upload_big(file_path)

    # -- download --------------------------------------------------------

    def download_url(self, filename: str) -> str:
        """Get download URL for a file (may redirect to OneDrive)."""
        r = self._get(f"/{filename}", follow_redirects=False)
        if r.status_code in (301, 302):
            return r.headers.get("location", f"{self.base}/{filename}")
        return f"{self.base}/{filename}"

    def download(self, filename: str, save_path: str = "") -> str:
        """Download a file to local disk. Returns saved file path."""
        url = self.download_url(filename)
        save = save_path or filename
        with httpx.Client(headers=self._headers, timeout=600, follow_redirects=True) as c:
            with open(save, "wb") as f:
                with c.stream("GET", url) as r:
                    r.raise_for_status()
                    for chunk in r.iter_bytes(chunk_size=65536):
                        f.write(chunk)
        return save

    # -- file listing (requires admin) -----------------------------------

    def list_files(self, path: str = "") -> dict:
        """List files in a directory. Returns JSON if admin cookie set."""
        sep = "/" if path else ""
        r = self._get(f"/{path}{sep}?json")
        if r.status_code == 200:
            return r.json()
        return {}

    # -- preview ---------------------------------------------------------

    def preview_url(self, filename: str) -> str:
        return f"{self.base}/{filename}?preview"

    # -- thumbnail -------------------------------------------------------

    def thumbnail_url(self, filename: str, redirect: bool = False) -> str:
        url = f"{self.base}/{filename}?thumbnails"
        if redirect:
            url += "&location"
        return url

    # -- random file -----------------------------------------------------

    def random_file_url(self, extension: str, url_only: bool = False) -> str:
        url = f"{self.base}?random={extension}"
        if url_only:
            url += "&url"
        return url
