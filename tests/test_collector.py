import hashlib
from unittest.mock import patch

import httpx
import pytest

from app.collectors.bilibili import (
    BilibiliCollector,
    load_netscape_cookie_header,
    parse_uid,
    sign_wbi,
)
from app.config import Settings


def test_parse_uid_accepts_uid_and_space_url():
    assert parse_uid("3706955719772347") == "3706955719772347"
    assert (
        parse_uid("https://space.bilibili.com/3706955719772347?spm_id_from=333")
        == "3706955719772347"
    )


def test_parse_uid_rejects_unknown_url():
    with pytest.raises(ValueError):
        parse_uid("https://example.com/123")


def test_load_netscape_cookie_header(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        ".bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\ttest-session\n"
        "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t0\tbili_jct\ttest-csrf\n"
        ".example.com\tTRUE\t/\tTRUE\t0\tignored\tvalue\n",
        encoding="utf-8",
    )
    result = load_netscape_cookie_header(cookie_file)
    assert result == "SESSDATA=test-session; bili_jct=test-csrf"


def test_wbi_sign_is_stable_and_filters_forbidden_characters():
    with patch("app.collectors.bilibili.time.time", return_value=1700000000):
        result = sign_wbi(
            {"mid": "123", "keyword": "a!b(c)"},
            "7cd084941338484aae1ad9425b84077c",
            "4932caff0ff746eab6f01bf08b70ac45",
        )
    assert result["wts"] == "1700000000"
    assert result["keyword"] == "abc"
    raw = "keyword=abc&mid=123&wts=1700000000"
    # 校验结果确实是MD5十六进制值，而不是透传参数。
    assert len(result["w_rid"]) == 32
    int(result["w_rid"], 16)
    assert result["w_rid"] != hashlib.md5(raw.encode()).hexdigest()


@pytest.mark.asyncio
async def test_get_video_normalizes_metrics():
    payload = {
        "code": 0,
        "data": {
            "aid": 1,
            "bvid": "BV1TEST",
            "cid": 2,
            "title": "测试视频",
            "desc": "简介",
            "pic": "https://example.com/cover.jpg",
            "pubdate": 1700000000,
            "duration": 60,
            "tname": "知识",
            "owner": {"mid": 123},
            "stat": {"view": 100, "like": 8, "coin": 3, "favorite": 5, "reply": 2},
        },
    }

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    collector = BilibiliCollector(Settings(bilibili_requests_per_second=5), client=client)
    result = await collector.get_video("BV1TEST")
    assert result["title"] == "测试视频"
    assert result["metrics"]["views"] == 100
    assert result["metrics"]["shares"] == 0
    await client.aclose()
