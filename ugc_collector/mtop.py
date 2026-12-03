"""MTOP H5 签名、令牌换发与风控检测。"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any
from urllib.parse import urlencode

H5_APP_KEY = "12574478"
GATEWAY = "https://h5api.m.taobao.com/h5"
RISK_KEYWORDS = ("RGV587", "FAIL_SYS_USER_VALIDATE", "滑块", "验证码", "异常请求", "访问被拒绝", "请先登录")


class RiskTriggeredError(RuntimeError):
    """触发验证码、滑块或风控拦截，必须立即停止。"""


class LoginRequiredError(RuntimeError):
    """未登录或会话过期，需要用户在 Chrome 中重新登录。"""


def token_of(h5_tk: str | None) -> str:
    if not h5_tk or "_" not in h5_tk:
        raise LoginRequiredError("缺少有效的 _m_h5_tk Cookie，请先在 Chrome 中访问并登录淘宝。")
    return h5_tk.split("_", 1)[0]


def build_mtop_url(
    api: str,
    version: str,
    data: dict[str, Any],
    token: str,
    timestamp_ms: int | None = None,
) -> str:
    ts = str(timestamp_ms if timestamp_ms is not None else int(time.time() * 1000))
    data_json = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    sign_src = f"{token}&{ts}&{H5_APP_KEY}&{data_json}"
    sign = hashlib.md5(sign_src.encode("utf-8")).hexdigest()
    query = {
        "jsv": "2.6.1",
        "appKey": H5_APP_KEY,
        "t": ts,
        "sign": sign,
        "api": api,
        "v": version,
        "type": "originaljson",
        "dataType": "json",
        "data": data_json,
    }
    return f"{GATEWAY}/{api}/{version}/?{urlencode(query)}"


def is_token_error(resp_json: dict[str, Any]) -> bool:
    ret = resp_json.get("ret", [])
    if not isinstance(ret, list):
        return False
    for item in ret:
        if isinstance(item, str):
            up = item.upper()
            if ("FAIL_SYS" in up and "TOKEN" in up) or "ILLEGAL_ACCESS" in up or "ILEGAL_ACCESS" in up:
                return True
    return False


def is_session_expired(resp_json: dict[str, Any]) -> bool:
    ret = resp_json.get("ret", [])
    return isinstance(ret, list) and any(isinstance(r, str) and "SESSION_EXPIRED" in r.upper() for r in ret)


def _extract_verify_url(payload_text: str, fallback_url: str = "") -> str:
    m = re.search(r'"(?:url|verify_url|h5url|rgv587url)"\s*:\s*"(https?:[^"]+)"', payload_text)
    if m:
        return m.group(1).replace("\\u0026", "&").replace("\\/", "/")
    return fallback_url


def check_risk_text(payload_text: str, page_url: str = "") -> None:
    for kw in RISK_KEYWORDS:
        if kw in payload_text:
            verify_url = _extract_verify_url(payload_text, page_url)
            if verify_url:
                raise RiskTriggeredError(
                    f"检测到风控/滑块验证（{kw}），请手动打开并在 Chrome 完成滑块验证后继续：{verify_url}"
                )
            raise RiskTriggeredError(f"检测到风控/验证信号（{kw}），已立即中止采集。")


def extract_h5_cookies(headers: Any) -> dict[str, str]:
    found: dict[str, str] = {}
    try:
        items = list(headers.multi_items())
    except Exception:
        items = list(headers.items()) if hasattr(headers, "items") else []
    for k, v in items:
        if str(k).lower() != "set-cookie":
            continue
        cookie_part = str(v).split(";", 1)[0]
        if "=" in cookie_part:
            name, val = cookie_part.split("=", 1)
            name = name.strip()
            if name in ("_m_h5_tk", "_m_h5_tk_enc"):
                found[name] = val.strip()
    return found
