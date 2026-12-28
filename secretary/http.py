from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from typing import Any, Dict, Mapping, Optional, Tuple


class ApiError(Exception):
    def __init__(self, code: str, status: int = 0):
        super().__init__(code)
        self.code = code
        self.status = status


def perform(
    url: str,
    payload: Dict[str, Any],
    api_key: str,
    timeout: float,
    accept: str,
    max_bytes: int,
    extra_headers: Optional[Mapping[str, str]] = None,
) -> Tuple[bytes, Mapping[str, str]]:
    if not api_key:
        raise ApiError("api_key_missing")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": accept,
        "User-Agent": "agent-voice-secretary/0.1",
    }
    if extra_headers:
        headers.update(extra_headers)
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length = response.headers.get("Content-Length")
            if length and int(length) > max_bytes:
                raise ApiError("response_too_large", response.status)
            content = response.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise ApiError("response_too_large", response.status)
            return content, dict(response.headers.items())
    except urllib.error.HTTPError as error:
        raise ApiError(f"http_{error.code}", error.code) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError):
        raise ApiError("network_or_timeout") from None


def post_json(
    url: str,
    payload: Dict[str, Any],
    api_key: str,
    timeout: float,
    max_bytes: int = 4 * 1024 * 1024,
    extra_headers: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    content, _ = perform(url, payload, api_key, timeout, "application/json", max_bytes, extra_headers)
    try:
        result = json.loads(content.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ApiError("invalid_json") from None
    if not isinstance(result, dict):
        raise ApiError("invalid_json")
    return result


def post_audio(url: str, payload: Dict[str, Any], api_key: str, timeout: float) -> Tuple[bytes, Mapping[str, str]]:
    return perform(url, payload, api_key, timeout, "audio/wav, audio/mpeg, application/octet-stream", 50 * 1024 * 1024)
