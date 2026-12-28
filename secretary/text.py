from __future__ import annotations

import re
import unicodedata
from typing import Any, List


def redact_sensitive(text: Any) -> str:
    value = str(text or "")
    patterns = [
        (r"(?i)authorization\s*:\s*bearer\s+[^\s`]+", "Authorization: Bearer [已隐藏]"),
        (r"(?i)\bbearer\s+[a-z0-9._~+/\-]{12,}", "Bearer [已隐藏]"),
        (r"(?i)\b(?:sk|pk)[-_][a-z0-9_-]{12,}\b", "[密钥已隐藏]"),
        (r"(?i)\b(api[-_ ]?key|password|passwd|secret|access[-_ ]?token)\s*[:=]\s*[^\s,;。，`]+", r"\1=[已隐藏]"),
    ]
    for pattern, replacement in patterns:
        value = re.sub(pattern, replacement, value)
    return value


def speech_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", redact_sensitive(value))
    text = re.sub(r"```[\s\S]*?```", "。代码内容已省略。", text)
    text = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*(?:[-*+] |\d+[.)]\s+)", "。", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*>\s?", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s*\|\s*", "，", text)
    text = re.sub(r"\s*\n\s*", "。", text)
    text = re.sub(r"[\t ]+", " ", text)
    text = re.sub(r"[。，,;；:：]{2,}", lambda match: match.group(0)[-1], text)
    text = re.sub(r"\s+([，。！？；：,.!?;:])", r"\1", text)
    return text.strip(" 。\n\t")


def shorten(value: Any, limit: int = 160) -> str:
    text = speech_text(value)
    if len(text) <= limit:
        return text
    candidate = text[:limit]
    cuts = [candidate.rfind(mark) for mark in "。！？；，.!?;,"]
    cut = max(cuts)
    if cut >= max(20, int(limit * 0.55)):
        return candidate[: cut + 1].rstrip("，,；; ")
    return candidate[: limit - 1].rstrip("，,；;：: ") + "…"


def local_briefing(source_name: str, summary: str) -> str:
    return f"{source_name} 有结果了。{speech_text(summary)}"


def speech_chunks(value: Any, limit: int) -> List[str]:
    text = str(value or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[。！？；.!?;])", text)
    chunks: List[str] = []
    current = ""
    for sentence in sentences:
        piece = sentence.strip()
        if not piece:
            continue
        while len(piece) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(piece[:limit].strip())
            piece = piece[limit:].strip()
        if not current:
            current = piece
        elif len(current) + len(piece) <= limit:
            current += piece
        else:
            chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk]
