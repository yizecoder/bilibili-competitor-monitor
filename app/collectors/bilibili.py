from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import httpx

from app.config import Settings, get_settings

MIXIN_KEY_ENC_TAB = [
    46,
    47,
    18,
    2,
    53,
    8,
    23,
    32,
    15,
    50,
    10,
    31,
    58,
    3,
    45,
    35,
    27,
    43,
    5,
    49,
    33,
    9,
    42,
    19,
    29,
    28,
    14,
    39,
    12,
    38,
    41,
    13,
    37,
    48,
    7,
    16,
    24,
    55,
    40,
    61,
    26,
    17,
    0,
    1,
    60,
    51,
    30,
    4,
    22,
    25,
    54,
    21,
    56,
    59,
    6,
    63,
    57,
    62,
    11,
    36,
    20,
    34,
    44,
    52,
]


class BilibiliError(RuntimeError):
    """B站接口返回的可读异常。"""


class BilibiliAuthError(BilibiliError):
    pass


class BilibiliRiskControlError(BilibiliError):
    pass


class BilibiliRateLimitError(BilibiliError):
    pass


def parse_uid(value: str) -> str:
    value = value.strip()
    if value.isdigit():
        return value
    match = re.search(r"space\.bilibili\.com/(\d+)", value)
    if not match:
        raise ValueError("请输入B站UID或形如 https://space.bilibili.com/123 的主页地址")
    return match.group(1)


def _mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    return "".join(raw[index] for index in MIXIN_KEY_ENC_TAB if index < len(raw))[:32]


def sign_wbi(params: dict[str, Any], img_key: str, sub_key: str) -> dict[str, Any]:
    """按B站网页当前使用的WBI规则签名参数。"""
    signed = dict(params)
    signed["wts"] = int(time.time())
    sanitized = {
        key: re.sub(r"[!'()*]", "", str(value))
        for key, value in sorted(signed.items())
        if value is not None
    }
    query = urlencode(sanitized, quote_via=quote)
    sanitized["w_rid"] = hashlib.md5(
        (query + _mixin_key(img_key, sub_key)).encode("utf-8")
    ).hexdigest()
    return sanitized


def load_netscape_cookie_header(path: str | Path) -> str:
    """读取Netscape cookies.txt，只保留未过期的B站Cookie。"""
    cookie_path = Path(path).expanduser().resolve()
    if not cookie_path.is_file():
        raise BilibiliAuthError(f"Cookie文件不存在：{cookie_path}")
    now = int(time.time())
    cookies: dict[str, str] = {}
    for raw_line in cookie_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_") :]
        elif line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain, _include_subdomains, _path, _secure, expires, name, value = parts[:7]
        if not domain.lstrip(".").endswith("bilibili.com") or not name or not value:
            continue
        try:
            expires_at = int(expires)
        except ValueError:
            expires_at = 0
        if expires_at and expires_at < now:
            continue
        cookies[name] = value
    if not cookies:
        raise BilibiliAuthError("Cookie文件中没有可用的B站Cookie")
    return "; ".join(f"{name}={value}" for name, value in cookies.items())


class BilibiliCollector:
    API = "https://api.bilibili.com"

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
            ),
            "Referer": "https://www.bilibili.com/",
            "Accept": "application/json, text/plain, */*",
        }
        cookie_header = self.settings.bilibili_cookie.strip()
        if not cookie_header and self.settings.bilibili_cookies_file:
            cookie_header = load_netscape_cookie_header(self.settings.bilibili_cookies_file)
        if cookie_header:
            headers["Cookie"] = cookie_header
        self.client = client or httpx.AsyncClient(
            headers=headers, timeout=20, follow_redirects=True
        )
        self._owns_client = client is None
        self._lock = asyncio.Lock()
        self._device_lock = asyncio.Lock()
        self._last_request = 0.0
        self._wbi_keys: tuple[str, str] | None = None
        self._device_ready = bool(cookie_header)

    async def __aenter__(self) -> BilibiliCollector:
        return self

    async def __aexit__(self, *_args) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def _throttle(self) -> None:
        interval = 1 / self.settings.bilibili_requests_per_second
        async with self._lock:
            wait = interval - (time.monotonic() - self._last_request)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    async def _ensure_device_cookies(self) -> None:
        """为匿名客户端初始化B站公开设备Cookie，降低无标识请求触发风控的概率。"""
        if self._device_ready:
            return
        async with self._device_lock:
            if self._device_ready:
                return
            response = await self.client.get(f"{self.API}/x/frontend/finger/spi")
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") or {}
            if data.get("b_3"):
                self.client.cookies.set("buvid3", data["b_3"], domain=".bilibili.com")
            if data.get("b_4"):
                self.client.cookies.set("buvid4", data["b_4"], domain=".bilibili.com")
            self.client.cookies.set("b_nut", str(int(time.time())), domain=".bilibili.com")
            self.client.cookies.set(
                "_uuid", f"{str(uuid.uuid4()).upper()}infoc", domain=".bilibili.com"
            )
            self.client.cookies.set(
                "b_lsid",
                f"{secrets.token_hex(4).upper()}_{int(time.time()):X}",
                domain=".bilibili.com",
            )
            self._device_ready = True

    async def _request_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        api_envelope: bool = True,
        allowed_codes: set[int] | None = None,
    ) -> Any:
        last_error: Exception | None = None
        await self._ensure_device_cookies()
        for attempt in range(self.settings.bilibili_max_retries):
            await self._throttle()
            try:
                response = await self.client.get(url, params=params)
                if response.status_code == 429:
                    raise BilibiliRateLimitError("触发B站限流：HTTP 429")
                if response.status_code == 412:
                    raise BilibiliRiskControlError("触发B站风控：HTTP 412")
                response.raise_for_status()
                payload = response.json()
                if not api_envelope:
                    return payload
                code = int(payload.get("code", 0))
                if code == 0 or (allowed_codes and code in allowed_codes):
                    return payload.get("data")
                message = payload.get("message") or payload.get("msg") or "未知错误"
                if code in {-101, -111}:
                    raise BilibiliAuthError(f"B站登录凭证无效：{message}")
                if code in {-352, -412}:
                    raise BilibiliRiskControlError(f"B站风控拦截：{message}")
                raise BilibiliError(f"B站接口错误 {code}：{message}")
            except BilibiliRiskControlError:
                # 相同指纹重复请求不会解除风控，立即停止并等待人工更新凭证。
                raise
            except (httpx.HTTPError, BilibiliRateLimitError) as exc:
                last_error = exc
                if attempt + 1 >= self.settings.bilibili_max_retries:
                    break
                await asyncio.sleep(min(2**attempt * 1.5, 20))
        raise BilibiliError(f"B站请求失败：{last_error}") from last_error

    async def _get_wbi_keys(self, refresh: bool = False) -> tuple[str, str]:
        if self._wbi_keys and not refresh:
            return self._wbi_keys
        # 匿名请求返回-101，但data仍包含公开WBI密钥，不能将其误判为失败。
        data = await self._request_json(f"{self.API}/x/web-interface/nav", allowed_codes={-101})
        wbi_img = data.get("wbi_img") or {}
        try:
            img_key = PurePosixPath(urlparse(wbi_img["img_url"]).path).stem
            sub_key = PurePosixPath(urlparse(wbi_img["sub_url"]).path).stem
        except (KeyError, TypeError) as exc:
            raise BilibiliError("无法从导航接口取得WBI密钥") from exc
        self._wbi_keys = (img_key, sub_key)
        return self._wbi_keys

    async def _wbi_get(self, path: str, params: dict[str, Any]) -> Any:
        img_key, sub_key = await self._get_wbi_keys()
        return await self._request_json(f"{self.API}{path}", sign_wbi(params, img_key, sub_key))

    async def get_account(self, uid: str) -> dict[str, Any]:
        # card接口匿名可用；acc/info要求浏览器指纹，服务端定时任务容易触发-352。
        card_data, relation, stats, navnum = await asyncio.gather(
            self._request_json(f"{self.API}/x/web-interface/card", {"mid": uid}),
            self._request_json(f"{self.API}/x/relation/stat", {"vmid": uid}),
            self._request_json(f"{self.API}/x/space/upstat", {"mid": uid}),
            self._request_json(f"{self.API}/x/space/navnum", {"mid": uid}),
            return_exceptions=True,
        )
        if isinstance(card_data, Exception):
            raise card_data
        relation = {} if isinstance(relation, Exception) else relation
        stats = {} if isinstance(stats, Exception) else stats
        navnum = {} if isinstance(navnum, Exception) else navnum
        card = (card_data or {}).get("card") or {}
        archive = (stats or {}).get("archive") or {}
        return {
            "uid": str(card.get("mid", uid)),
            "name": card.get("name"),
            "face": card.get("face"),
            "sign": card.get("sign"),
            "following": int((relation or {}).get("following") or 0),
            "followers": int(
                (relation or {}).get("follower") or (card_data or {}).get("follower") or 0
            ),
            "likes": int((stats or {}).get("likes") or (card_data or {}).get("like_num") or 0),
            "views": int(archive.get("view") or 0),
            "video_count": int(
                (navnum or {}).get("video") or (card_data or {}).get("archive_count") or 0
            ),
            "raw": {
                "card": card_data,
                "relation": relation,
                "stats": stats,
                "navnum": navnum,
            },
        }

    async def list_videos(self, uid: str, limit: int = 100) -> list[dict[str, Any]]:
        videos: list[dict[str, Any]] = []
        page = 1
        while len(videos) < limit:
            # 空间页真实请求固定使用25条；更大的ps更容易触发-352。
            page_size = min(25, limit - len(videos))
            data = await self._wbi_get(
                "/x/space/wbi/arc/search",
                {
                    "mid": uid,
                    "pn": page,
                    "ps": page_size,
                    "order": "pubdate",
                    "index": page,
                    "order_avoided": "true",
                    "platform": "web",
                    "web_location": 333.1387,
                },
            )
            page_videos = ((data or {}).get("list") or {}).get("vlist") or []
            videos.extend(page_videos)
            if len(page_videos) < page_size:
                break
            page += 1
        return videos[:limit]

    async def get_video(self, bvid: str) -> dict[str, Any]:
        data = await self._request_json(f"{self.API}/x/web-interface/view", {"bvid": bvid})
        stat = data.get("stat") or {}
        pages = data.get("pages") or []
        return {
            "aid": data.get("aid"),
            "bvid": data.get("bvid", bvid),
            "cid": data.get("cid") or (pages[0].get("cid") if pages else None),
            "title": data.get("title") or "",
            "description": data.get("desc") or "",
            "cover_url": data.get("pic"),
            "published_at": int(data.get("pubdate") or 0),
            "duration_seconds": int(data.get("duration") or 0),
            "category": data.get("tname"),
            "owner_uid": str((data.get("owner") or {}).get("mid") or ""),
            "metrics": {
                "views": int(stat.get("view") or 0),
                "likes": int(stat.get("like") or 0),
                "coins": int(stat.get("coin") or 0),
                "favorites": int(stat.get("favorite") or 0),
                "replies": int(stat.get("reply") or 0),
                "danmaku": int(stat.get("danmaku") or 0),
                "shares": int(stat.get("share") or 0),
            },
            "raw": data,
        }

    async def get_tags(self, bvid: str) -> list[str]:
        try:
            data = await self._request_json(f"{self.API}/x/tag/archive/tags", {"bvid": bvid})
            return [str(item.get("tag_name")) for item in (data or []) if item.get("tag_name")]
        except BilibiliError:
            return []

    async def get_subtitles(self, bvid: str, cid: int | None) -> list[dict[str, str]]:
        if not cid:
            return []
        try:
            data = await self._wbi_get("/x/player/wbi/v2", {"bvid": bvid, "cid": cid})
            tracks = ((data or {}).get("subtitle") or {}).get("subtitles") or []
        except BilibiliError:
            return []
        result: list[dict[str, str]] = []
        for track in tracks:
            url = track.get("subtitle_url")
            if not url:
                continue
            if url.startswith("//"):
                url = "https:" + url
            try:
                payload = await self._request_json(url, api_envelope=False)
                content = "\n".join(
                    str(line.get("content", "")).strip()
                    for line in payload.get("body", [])
                    if line.get("content")
                )
                if content:
                    result.append(
                        {
                            "language": track.get("lan") or "unknown",
                            "source_url": url,
                            "content": content,
                        }
                    )
            except (BilibiliError, httpx.HTTPError, ValueError):
                continue
        return result

    async def get_top_comments(self, aid: int | None, limit: int = 20) -> list[dict[str, Any]]:
        if not aid:
            return []
        try:
            data = await self._wbi_get(
                "/x/v2/reply/wbi/main",
                {
                    "oid": aid,
                    "type": 1,
                    "mode": 3,
                    "pagination_str": json.dumps({"offset": ""}, separators=(",", ":")),
                    "plat": 1,
                    "web_location": 1315875,
                },
            )
        except BilibiliError:
            return []
        replies = (data or {}).get("replies") or []
        result = []
        for item in sorted(replies, key=lambda row: row.get("like", 0), reverse=True)[:limit]:
            result.append(
                {
                    "rpid": str(item.get("rpid")),
                    "author_name": ((item.get("member") or {}).get("uname")),
                    "message": ((item.get("content") or {}).get("message") or ""),
                    "likes": int(item.get("like") or 0),
                    "published_at": int(item.get("ctime") or 0),
                }
            )
        return result
