"""
LanZou Cloud (蓝奏云) API Client
Reverse-engineered from woozooo.com web interface.

All endpoints are undocumented — use at your own risk in test environments only.
"""

from __future__ import annotations

import re
import math
import pickle
import time
from pathlib import PurePosixPath
from dataclasses import dataclass, field
from typing import Optional

import httpx

# ---------------------------------------------------------------------------
# Config — fill in config.py (copied from config.example.py)
# ---------------------------------------------------------------------------
try:
    from .config import LANZOU_COOKIE, USER_AGENT
except ImportError:
    LANZOU_COOKIE = ""
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/146.0.0.0 Safari/537.36"
    )

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_DOUPLOAD = "https://pc.woozooo.com/doupload.php"
_MYDISK = "https://pc.woozooo.com/mydisk.php"
_ACCOUNT = "https://pc.woozooo.com/account.php"
_FILEUP = "https://pc.woozooo.com/fileup.php"
_HOST = "https://pan.lanzouo.com"

_FALLBACK_DOMAINS = [
    "lanzouw.com", "lanzoui.com", "lanzoux.com",
    "lanzous.com", "lanzouf.com", "lanzouq.com",
]

# Allowed extensions for upload
ALLOWED_EXT = {
    "ppt", "xapk", "ke", "azw", "cpk", "gho", "dwg", "db", "docx", "deb",
    "e", "ttf", "xls", "bat", "crx", "rpm", "txf", "pdf", "apk", "ipa",
    "txt", "mobi", "osk", "dmg", "rp", "osz", "jar", "ttc", "z", "w3x",
    "xlsx", "cetrainer", "ct", "rar", "mp3", "pptx", "mobileconfig", "epub",
    "imazingapp", "doc", "iso", "img", "appimage", "7z", "rplib", "lolgezi",
    "exe", "azw3", "zip", "conf", "tar", "dll", "flac", "xpa", "lua", "cad",
    "hwt", "accdb", "ce", "xmind", "enc", "bds", "bdi", "ssf", "it", "gz",
}

# Error codes
FAILED = -1
SUCCESS = 0
ID_ERROR = 1
PASSWORD_ERROR = 2
LACK_PASSWORD = 3
ZIP_ERROR = 4
MKDIR_ERROR = 5
URL_INVALID = 6
FILE_CANCELLED = 7
PATH_ERROR = 8
NETWORK_ERROR = 9
CAPTCHA_ERROR = 10
OFFICIAL_LIMITED = 11
NOT_LOGIN = 12
TASK_CANCELED = 13


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class LanzouFile:
    id: str
    name: str
    size: str
    time: str
    downs: str
    has_password: bool
    has_desc: bool


@dataclass
class LanzouFolder:
    id: str
    name: str
    has_password: bool
    description: str


@dataclass
class ShareInfo:
    url: str
    has_password: bool
    password: str
    description: str = ""


# ---------------------------------------------------------------------------
# Anti-crawler cookie computation
# ---------------------------------------------------------------------------
_UNSBOX_IDX = [
    15, 35, 29, 24, 33, 16, 1, 38, 10, 9, 19, 31, 40, 27, 22, 23,
    25, 13, 6, 11, 39, 18, 20, 8, 14, 21, 32, 26, 2, 30, 7, 4,
    17, 5, 3, 28, 34, 37, 12, 36,
]
_XOR_KEY = "3000176000856006061501533003690027800375"


def _unsbox(arg1: str) -> str:
    s = list(arg1)
    for i in range(40):
        s[_UNSBOX_IDX[i] - 1], s[i] = s[i], s[_UNSBOX_IDX[i] - 1]
    return "".join(s)


def _compute_acw_sc_v2(arg1: str) -> str:
    s = _unsbox(arg1)
    key = _XOR_KEY
    result = ""
    for i in range(0, len(s), 5):
        seg = int(s[i : i + 5], 16)
        k = int(key[i : i + 5], 16)
        result += f"{seg ^ k:08x}"
    return result


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class LanzouClient:
    """Low-level API client for LanZou Cloud."""

    def __init__(
        self,
        cookie: str = LANZOU_COOKIE,
        user_agent: str = USER_AGENT,
        host: str = _HOST,
    ):
        self.cookie = cookie
        self.host = host
        self._headers = {
            "User-Agent": user_agent,
            "Referer": "https://pc.woozooo.com/mydisk.php",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        self._cookies = self._parse_cookie(cookie)

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _parse_cookie(raw: str) -> dict:
        c: dict = {}
        if not raw:
            return c
        for pair in raw.split(";"):
            pair = pair.strip()
            if "=" in pair:
                k, v = pair.split("=", 1)
                c[k.strip()] = v.strip()
        return c

    def _post(self, url: str, data: dict) -> dict:
        with httpx.Client(cookies=self._cookies, headers=self._headers, timeout=30) as c:
            r = c.post(url, data=data)
            r.raise_for_status()
            return r.json()

    def _get(self, url: str, **kw) -> httpx.Response:
        with httpx.Client(cookies=self._cookies, headers=self._headers, timeout=30, **kw) as c:
            return c.get(url)

    def _check_login(self) -> bool:
        r = self._get(_ACCOUNT)
        return "网盘用户登录" not in r.text

    # -- auth ------------------------------------------------------------

    def login(self, uid: str, pwd: str) -> dict:
        """Login by username/password. Returns cookie dict on success."""
        r = self._get(_ACCOUNT)
        m = re.search(r'name="formhash" value="(.+?)"', r.text)
        if not m:
            raise RuntimeError("Cannot extract formhash from account page")
        formhash = m.group(1)

        with httpx.Client(headers={**self._headers, "User-Agent": (
            "Mozilla/5.0 (Linux; Android 5.0; SM-G900P Build/LRX21T) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/82.0.4051.0 Mobile Safari/537.36"
        )}, timeout=30) as c:
            r = c.post(_MYDISK, data={
                "task": "3", "setSessionId": "", "setToken": "",
                "setSig": "", "setScene": "", "uid": uid,
                "pwd": pwd, "formhash": formhash,
            })
            r.raise_for_status()
            data = r.json()
            if "成功" not in str(data.get("info", "")):
                raise RuntimeError(f"Login failed: {data}")
            cookies = {k: v for k, v in c.cookies.items()}
            self._cookies = cookies
            return cookies

    def logout(self) -> bool:
        r = self._get(f"{_ACCOUNT}?action=logout")
        return "退出系统成功" in r.text

    # -- file / folder listing -------------------------------------------

    def list_files(self, folder_id: int = -1, page: int = 1) -> list[LanzouFile]:
        data = self._post(_DOUPLOAD, {"task": 5, "folder_id": folder_id, "pg": page})
        if data.get("zt") != 1:
            return []
        return [
            LanzouFile(
                id=t["id"], name=t["name_all"], size=t["size"],
                time=t["time"], downs=t["downs"],
                has_password=t["onof"] == "1",
                has_desc=t["is_des"] == "1",
            )
            for t in data.get("text", [])
        ]

    def list_folders(self, folder_id: int = -1) -> list[LanzouFolder]:
        url = f"{_DOUPLOAD}?uid={self._cookies.get('ylogin', '')}"
        data = self._post(url, {"task": 47, "folder_id": folder_id})
        if data.get("zt") != 1:
            return []
        return [
            LanzouFolder(
                id=i["folderid"], name=i["name"],
                has_password=False,
                description=i.get("folder_des", ""),
            )
            for i in data.get("info", [])
        ]

    # -- folder ops ------------------------------------------------------

    def mkdir(self, parent_id: int, name: str, description: str = "") -> bool:
        name = name.replace(" ", "_")
        data = self._post(_DOUPLOAD, {
            "task": 2, "parent_id": parent_id,
            "folder_name": name, "folder_description": description,
        })
        return data.get("zt") == 1

    def delete_folder(self, folder_id: int) -> bool:
        data = self._post(_DOUPLOAD, {"task": 3, "folder_id": folder_id})
        return data.get("zt") == 1

    def set_folder_info(self, folder_id: int, name: str, description: str = "") -> bool:
        data = self._post(_DOUPLOAD, {
            "task": 4, "folder_id": folder_id,
            "folder_name": name, "folder_description": description,
        })
        return data.get("zt") == 1

    def set_folder_password(self, folder_id: int, password: str, enable: bool = True) -> bool:
        data = self._post(_DOUPLOAD, {
            "task": 16, "folder_id": folder_id,
            "shows": 1 if enable else 0, "shownames": password,
        })
        return data.get("zt") == 1

    def get_folder_share_info(self, folder_id: int) -> ShareInfo:
        data = self._post(_DOUPLOAD, {"task": 18, "folder_id": folder_id})
        info = data.get("info", {})
        return ShareInfo(
            url=info.get("new_url", ""),
            has_password=info.get("onof") == "1",
            password=info.get("pwd", ""),
            description=info.get("des", ""),
        )

    # -- file ops --------------------------------------------------------

    def delete_file(self, file_id: int) -> bool:
        data = self._post(_DOUPLOAD, {"task": 6, "file_id": file_id})
        return data.get("zt") == 1

    def rename_file(self, file_id: int, new_name: str) -> bool:
        data = self._post(_DOUPLOAD, {
            "task": 46, "file_id": file_id,
            "file_name": new_name, "type": 2,
        })
        return data.get("zt") == 1

    def move_file(self, file_id: int, target_folder_id: int) -> bool:
        data = self._post(_DOUPLOAD, {
            "task": 20, "file_id": file_id,
            "folder_id": target_folder_id,
        })
        return data.get("zt") == 1

    def set_file_password(self, file_id: int, password: str, enable: bool = True) -> bool:
        data = self._post(_DOUPLOAD, {
            "task": 23, "file_id": file_id,
            "shows": 1 if enable else 0, "shownames": password,
        })
        return data.get("zt") == 1

    def set_file_description(self, file_id: int, desc: str) -> bool:
        data = self._post(_DOUPLOAD, {"task": 11, "file_id": file_id, "desc": desc})
        return data.get("zt") == 1

    def get_file_share_info(self, file_id: int) -> ShareInfo:
        data1 = self._post(_DOUPLOAD, {"task": 22, "file_id": file_id})
        info = data1.get("info", {})
        f_id = info.get("f_id", "")
        is_newd = info.get("is_newd", "")
        data2 = self._post(_DOUPLOAD, {"task": 12, "file_id": file_id})
        desc = data2.get("info", "")
        return ShareInfo(
            url=f"{is_newd}/{f_id}" if f_id != "i" else "",
            has_password=info.get("onof") == "1",
            password=info.get("pwd", ""),
            description=desc,
        )

    def get_move_folders(self) -> list[dict]:
        data = self._post(_DOUPLOAD, {"task": 19, "file_id": -1})
        return data.get("info", [])

    # -- upload ----------------------------------------------------------

    def upload_file(
        self,
        file_path: str,
        folder_id: int = -1,
        max_size_mb: int = 100,
    ) -> Optional[str]:
        """Upload a file. Returns share URL on success."""
        from pathlib import Path
        import hashlib

        p = Path(file_path)
        if not p.exists():
            raise FileNotFoundError(file_path)

        ext = p.suffix.lstrip(".").lower()
        original_name = p.name
        upload_name = original_name

        # Format restriction bypass: rename + pickle tail
        needs_rename = ext not in ALLOWED_EXT
        if needs_rename:
            fake_ext = "zip"
            upload_name = f"{p.stem}.{fake_ext}"

        file_size = p.stat().st_size

        # Chunked upload for big files
        if file_size > max_size_mb * 1024 * 1024:
            return self._upload_big_file(p, folder_id, max_size_mb, upload_name, original_name, needs_rename)

        with httpx.Client(cookies=self._cookies, headers=self._headers, timeout=3600) as c:
            with open(p, "rb") as f:
                content = f.read()
                if needs_rename:
                    tail = pickle.dumps({"name": original_name})
                    content = content + b"\x00" * (512 - len(tail)) + tail

            files = {"upload_file": (upload_name, content, "application/octet-stream")}
            data = {
                "task": "1", "vie": "2", "ve": "2",
                "id": "WU_FILE_0",
                "folder_id_bb_n": str(folder_id),
                "name": upload_name,
            }
            r = c.post(_FILEUP, data=data, files=files)
            r.raise_for_status()
            resp = r.json()

        if resp.get("zt") != 1:
            raise RuntimeError(f"Upload failed: {resp}")

        text = resp.get("text", [{}])[0]
        f_id = text.get("f_id", "")
        is_newd = text.get("is_newd", "")
        return f"{is_newd}/{f_id}" if f_id != "i" else ""

    def _upload_big_file(
        self, p, folder_id, max_size_mb, upload_name, original_name, needs_rename
    ) -> Optional[str]:
        """Split large file into chunks and upload sequentially."""
        file_size = p.stat().st_size
        chunk_size = max_size_mb * 1024 * 1024 - 1  # slightly under limit
        num_chunks = math.ceil(file_size / chunk_size)
        share_urls: list[str] = []

        with open(p, "rb") as f:
            for i in range(num_chunks):
                chunk = f.read(chunk_size)
                part_name = f"part_{i+1}_of_{num_chunks}_{upload_name}"

                with httpx.Client(cookies=self._cookies, headers=self._headers, timeout=3600) as c:
                    files = {"upload_file": (part_name, chunk, "application/octet-stream")}
                    data = {
                        "task": "1", "vie": "2", "ve": "2",
                        "id": f"WU_FILE_{i}",
                        "folder_id_bb_n": str(folder_id),
                        "name": part_name,
                    }
                    r = c.post(_FILEUP, data=data, files=files)
                    r.raise_for_status()
                    resp = r.json()
                    if resp.get("zt") != 1:
                        raise RuntimeError(f"Chunk {i+1} upload failed: {resp}")
                    text = resp.get("text", [{}])[0]
                    f_id = text.get("f_id", "")
                    is_newd = text.get("is_newd", "")
                    if f_id != "i":
                        share_urls.append(f"{is_newd}/{f_id}")

        # Upload record file
        record = pickle.dumps({
            "name": original_name, "size": file_size,
            "uploaded": file_size, "parts": num_chunks,
        })
        record_name = f"{upload_name}.record"
        with httpx.Client(cookies=self._cookies, headers=self._headers, timeout=3600) as c:
            files = {"upload_file": (record_name, record, "application/octet-stream")}
            data = {
                "task": "1", "vie": "2", "ve": "2",
                "id": "WU_FILE_R",
                "folder_id_bb_n": str(folder_id),
                "name": record_name,
            }
            r = c.post(_FILEUP, data=data, files=files)
            r.raise_for_status()

        return share_urls[0] if share_urls else None

    # -- download link extraction ----------------------------------------

    def get_download_url(self, share_url: str, password: str = "") -> str:
        """Extract direct download URL from a share link."""
        # Step 1: fetch share page
        r = self._get(share_url)
        html = r.text

        if "文件取消" in html or "文件不存在" in html:
            raise RuntimeError("File cancelled or does not exist")

        # Anti-crawler
        if "acw_sc__v2" in html:
            m = re.search(r"arg1='([0-9A-Z]+)'", html)
            if m:
                acw_val = _compute_acw_sc_v2(m.group(1))
                self._cookies["acw_sc__v2"] = acw_val
                r = self._get(share_url)
                html = r.text

        host = self._resolve_host(share_url)

        # Password-protected
        if "pwdload" in html or "passwddiv" in html or "输入密码" in html:
            m = re.search(r"sign=(\w+?)&", html)
            if not m:
                raise RuntimeError("Cannot extract sign from password page")
            sign = m.group(1)
            data = self._post(f"{host}/ajaxm.php", {
                "action": "downprocess", "sign": sign,
                "p": password, "kd": 1,
            })
        elif "?webpage=" in share_url or "ajaxdata" in html:
            ajaxdata = re.search(r"var ajaxdata\s*=\s*'(.+?)';", html)
            websign = re.search(r"var a?websigna?\s*=\s*'(.+?)';", html)
            websignkey = re.search(r"var c?websignkeyc?\s*=\s*'(.+?)';", html)
            sign_m = re.search(r"sign=(\w+?)&", html)
            sign = sign_m.group(1) if sign_m else ""
            data = self._post(f"{host}/ajaxm.php", {
                "action": "downprocess",
                "signs": ajaxdata.group(1) if ajaxdata else "",
                "sign": sign, "ves": 1,
                "websign": websign.group(1) if websign else "",
                "websignkey": websignkey.group(1) if websignkey else "",
            })
        else:
            # iframe flow
            m = re.search(r'<iframe.*?src="(.+?)"', html)
            if not m:
                raise RuntimeError("Cannot extract iframe from share page")
            iframe_url = f"{host}/{m.group(1).lstrip('/')}"
            r2 = self._get(iframe_url)
            iframe_html = r2.text
            sign_m = re.search(r"'sign':(.+?),", iframe_html)
            if sign_m:
                sign_val = sign_m.group(1).strip().strip("'\"")
                if len(sign_val) > 20:
                    var_m = re.search(
                        rf"var {re.escape(sign_val)}\s*=\s*'(.+?)';", iframe_html
                    )
                    sign_val = var_m.group(1) if var_m else sign_val
            else:
                raise RuntimeError("Cannot extract sign from iframe")
            data = self._post(f"{host}/ajaxm.php", {
                "action": "downprocess", "sign": sign_val, "ves": 1,
            })

        if data.get("zt") != 1:
            raise RuntimeError(f"Download link extraction failed: {data}")

        dom = data.get("dom", "")
        url = data.get("url", "")
        intermediate = f"{dom}/file/{url}"

        # Follow redirect
        dl_cookies = {"down_ip": "1"}
        if "acw_sc__v2" in self._cookies:
            dl_cookies["acw_sc__v2"] = self._cookies["acw_sc__v2"]

        with httpx.Client(
            cookies=dl_cookies,
            headers={**self._headers, "Referer": "https://developer.lanzoug.com"},
            timeout=30, follow_redirects=False,
        ) as c:
            r = c.get(intermediate)
            if r.status_code in (301, 302):
                return r.headers.get("location", intermediate)

        # Captcha fallback
        if "网络异常" in r.text:
            ft = re.search(r"'file':'(.+?)'", r.text)
            fs = re.search(r"'sign':'(.+?)'", r.text)
            if ft and fs:
                time.sleep(2)
                cap_data = self._post("https://vip.d0.baidupan.com/file/ajax.php", {
                    "file": ft.group(1), "el": 2, "sign": fs.group(1),
                })
                return cap_data.get("url", "")

        return intermediate

    def _resolve_host(self, url: str) -> str:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}"

    # -- recycle bin -----------------------------------------------------

    def _get_formhash(self, url: str) -> str:
        r = self._get(url)
        m = re.search(r'name="formhash" value="(.+?)"', r.text)
        return m.group(1) if m else ""

    def list_recycle(self) -> httpx.Response:
        return self._get(f"{_MYDISK}?item=recycle&action=files")

    def restore_file(self, file_id: int) -> bool:
        fh = self._get_formhash(f"{_MYDISK}?item=recycle&action=file_restore&file_id={file_id}")
        data = self._post(f"{_MYDISK}?item=recycle", {
            "action": "file_restore", "task": "file_restore",
            "file_id": file_id, "formhash": fh,
        })
        return "恢复成功" in str(data)

    def restore_folder(self, folder_id: int) -> bool:
        fh = self._get_formhash(f"{_MYDISK}?item=recycle&action=folder_restore&folder_id={folder_id}")
        data = self._post(f"{_MYDISK}?item=recycle", {
            "action": "folder_restore", "task": "folder_restore",
            "folder_id": folder_id, "formhash": fh,
        })
        return True

    def delete_recycle_file(self, file_id: int) -> bool:
        fh = self._get_formhash(f"{_MYDISK}?item=recycle&action=file_delete_complete&file_id={file_id}")
        data = self._post(f"{_MYDISK}?item=recycle", {
            "action": "file_delete_complete", "task": "file_delete_complete",
            "file_id": file_id, "formhash": fh,
        })
        return True

    def clean_recycle(self) -> bool:
        fh = self._get_formhash(f"{_MYDISK}?item=recycle&action=files")
        data = self._post(f"{_MYDISK}?item=recycle", {
            "action": "delete_all", "task": "delete_all", "formhash": fh,
        })
        return "清空回收站成功" in str(data)
