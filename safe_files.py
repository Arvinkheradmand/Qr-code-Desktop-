"""Resource-aware validation for untrusted image/vector inputs."""
from __future__ import annotations

import ctypes
import os
import re
import xml.etree.ElementTree as ET

MIB = 1024 * 1024
MAX_FILE_BYTES = 200 * MIB
MAX_SVG_ELEMENTS = 50_000
MAX_SVG_DEPTH = 128
MAX_SVG_ATTRIBUTE_CHARS = 8 * MIB
MAX_SVG_PATH_CHARS = 8 * MIB


def available_memory_bytes() -> int:
    """Best-effort available physical memory estimate across desktop platforms."""
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_size > 0:
            return int(pages * page_size)
    except (AttributeError, OSError, ValueError):
        pass
    if os.name == "nt":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullAvailPhys)
        except (AttributeError, OSError, TypeError):
            pass
    return 512 * MIB


def max_svg_bytes() -> int:
    """SVG allowance adapts to available RAM instead of using a tiny fixed cap."""
    return min(64 * MIB, max(4 * MIB, int(available_memory_bytes() * 0.015)))


def validate_svg_bytes(data: bytes, *, require_viewbox: bool = False) -> str:
    """Reject active, external, malformed, or pathologically complex SVG input."""
    if not isinstance(data, bytes) or not data:
        raise ValueError("The SVG file is empty.")
    if len(data) > max_svg_bytes():
        raise ValueError(
            f"This device can safely process an SVG of up to "
            f"{max_svg_bytes() // MIB} MB at the moment. Available-memory limits "
            "adjust automatically; this is not a fixed 2 MB restriction."
        )
    if b"\x00" in data:
        raise ValueError("The SVG contains binary or invalid text data.")
    try:
        source = data.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError("SVG files must use valid UTF-8 text encoding.") from exc

    if re.search(r"<!DOCTYPE|<!ENTITY|<\s*(script|foreignObject|iframe|object|embed|audio|video)\b",
                 source, re.I):
        raise ValueError("The SVG contains active or external or embedded content.")
    if re.search(r"\bon[a-z][a-z0-9_-]*\s*=", source, re.I):
        raise ValueError("SVG event-handler attributes are not allowed.")
    if re.search(r"\b(?:href|src)\s*=", source, re.I):
        raise ValueError("External or embedded SVG resources are not allowed.")
    if re.search(r"url\s*\(\s*(?!#)", source, re.I):
        raise ValueError("External SVG resource references are not allowed.")
    if re.search(r"@import|javascript\s*:|vbscript\s*:|file\s*:", source, re.I):
        raise ValueError("The SVG contains a forbidden resource or script reference.")

    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed SVG/XML: {exc}") from exc
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        raise ValueError("The document root must be an SVG element.")
    if require_viewbox and not root.attrib.get("viewBox"):
        raise ValueError("The SVG logo must define a viewBox.")

    count = 0
    attr_chars = 0
    path_chars = 0
    filter_count = 0
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_SVG_ELEMENTS:
            raise ValueError("The SVG contains too many vector elements.")
        if depth > MAX_SVG_DEPTH:
            raise ValueError("The SVG nesting is too deep.")
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag in {"script", "foreignobject", "iframe", "object", "embed",
                   "audio", "video"}:
            raise ValueError("The SVG contains active or external or embedded content.")
        if tag == "filter":
            filter_count += 1
            if filter_count > 16:
                raise ValueError("The SVG defines too many rendering filters.")
        if tag == "fegaussianblur":
            raw_blur = node.attrib.get("stdDeviation", "0").replace(",", " ").split()
            try:
                if any(float(value) > 50 or float(value) < 0 for value in raw_blur):
                    raise ValueError("The SVG blur filter is too expensive to render safely.")
            except ValueError as exc:
                if "too expensive" in str(exc):
                    raise
                raise ValueError("The SVG blur filter has invalid parameters.") from exc
        for key, value in node.attrib.items():
            local_key = key.rsplit("}", 1)[-1].lower()
            attr_chars += len(key) + len(value)
            if local_key.startswith("on") or local_key in {"href", "src"}:
                raise ValueError("The SVG contains a forbidden active or external attribute.")
            if local_key == "d":
                path_chars += len(value)
            if attr_chars > MAX_SVG_ATTRIBUTE_CHARS:
                raise ValueError("The SVG attribute data is too complex to render safely.")
            if path_chars > MAX_SVG_PATH_CHARS:
                raise ValueError("The SVG vector paths are too complex to render safely.")
        stack.extend((child, depth + 1) for child in list(node))

    viewbox = root.attrib.get("viewBox")
    if viewbox:
        try:
            values = [float(part) for part in re.split(r"[\s,]+", viewbox.strip())]
            if len(values) != 4 or not all(map(lambda n: n == n and abs(n) != float("inf"), values)):
                raise ValueError
            _, _, width, height = values
            if width <= 0 or height <= 0 or max(width, height) > 100_000:
                raise ValueError
            if max(width / height, height / width) > 1000:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            raise ValueError("The SVG viewBox has invalid or extreme dimensions.")

    return source
