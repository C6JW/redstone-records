"""Pure-Python NBT reader and SNBT serializer (zero external dependencies)."""
from __future__ import annotations

import gzip
import io
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ByteTag:
    value: int

@dataclass
class ShortTag:
    value: int

@dataclass
class IntTag:
    value: int

@dataclass
class LongTag:
    value: int

@dataclass
class FloatTag:
    value: float

@dataclass
class DoubleTag:
    value: float

@dataclass
class ByteArrayTag:
    values: list[int]

@dataclass
class IntArrayTag:
    values: list[int]

@dataclass
class LongArrayTag:
    values: list[int]


def _read_str(buf: io.BytesIO) -> str:
    n = struct.unpack(">H", buf.read(2))[0]
    return buf.read(n).decode("utf-8", errors="replace")


def _read_payload(buf: io.BytesIO, tag_type: int) -> Any:
    if tag_type == 1:
        return ByteTag(struct.unpack(">b", buf.read(1))[0])
    if tag_type == 2:
        return ShortTag(struct.unpack(">h", buf.read(2))[0])
    if tag_type == 3:
        return IntTag(struct.unpack(">i", buf.read(4))[0])
    if tag_type == 4:
        return LongTag(struct.unpack(">q", buf.read(8))[0])
    if tag_type == 5:
        return FloatTag(struct.unpack(">f", buf.read(4))[0])
    if tag_type == 6:
        return DoubleTag(struct.unpack(">d", buf.read(8))[0])
    if tag_type == 7:
        n = struct.unpack(">i", buf.read(4))[0]
        return ByteArrayTag(list(struct.unpack(f">{n}b", buf.read(n))))
    if tag_type == 8:
        return _read_str(buf)
    if tag_type == 9:
        elem_type = struct.unpack(">b", buf.read(1))[0]
        n = struct.unpack(">i", buf.read(4))[0]
        return [_read_payload(buf, elem_type) for _ in range(max(0, n))]
    if tag_type == 10:
        out: dict[str, Any] = {}
        while True:
            t = struct.unpack(">b", buf.read(1))[0]
            if t == 0:
                break
            name = _read_str(buf)
            out[name] = _read_payload(buf, t)
        return out
    if tag_type == 11:
        n = struct.unpack(">i", buf.read(4))[0]
        return IntArrayTag(list(struct.unpack(f">{n}i", buf.read(4 * n))))
    if tag_type == 12:
        n = struct.unpack(">i", buf.read(4))[0]
        return LongArrayTag(list(struct.unpack(f">{n}q", buf.read(8 * n))))
    raise ValueError(f"Unknown NBT tag type: {tag_type}")


def read_nbt_bytes(raw: bytes) -> dict[str, Any]:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    buf = io.BytesIO(raw)
    root_type = struct.unpack(">b", buf.read(1))[0]
    if root_type != 10:
        raise ValueError(f"Expected root TAG_Compound (10), got {root_type}")
    _ = _read_str(buf)
    return _read_payload(buf, 10)


def read_nbt_file(path: str | Path) -> dict[str, Any]:
    return read_nbt_bytes(Path(path).read_bytes())


def unwrap(v: Any) -> Any:
    if isinstance(v, (ByteTag, ShortTag, IntTag, LongTag, FloatTag, DoubleTag)):
        return v.value
    if isinstance(v, (ByteArrayTag, IntArrayTag, LongArrayTag)):
        return v.values
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    if isinstance(v, dict):
        return {k: unwrap(val) for k, val in v.items()}
    return v


def _escape_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_snbt(v: Any) -> str:
    if isinstance(v, ByteTag):
        return f"{v.value}b"
    if isinstance(v, ShortTag):
        return f"{v.value}s"
    if isinstance(v, IntTag):
        return f"{v.value}"
    if isinstance(v, LongTag):
        return f"{v.value}L"
    if isinstance(v, FloatTag):
        return f"{v.value}f"
    if isinstance(v, DoubleTag):
        return f"{v.value}d"
    if isinstance(v, ByteArrayTag):
        return "[B;" + ",".join(f"{x}b" for x in v.values) + "]"
    if isinstance(v, IntArrayTag):
        return "[I;" + ",".join(str(x) for x in v.values) + "]"
    if isinstance(v, LongArrayTag):
        return "[L;" + ",".join(f"{x}L" for x in v.values) + "]"
    if isinstance(v, str):
        return _escape_str(v)
    if isinstance(v, list):
        return "[" + ",".join(to_snbt(x) for x in v) + "]"
    if isinstance(v, dict):
        parts = []
        for k, val in v.items():
            key_str = k if k.replace("_", "").isalnum() else _escape_str(k)
            parts.append(f"{key_str}:{to_snbt(val)}")
        return "{" + ",".join(parts) + "}"
    if isinstance(v, bool):
        return "1b" if v else "0b"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return f"{v}d"
    return _escape_str(str(v))
