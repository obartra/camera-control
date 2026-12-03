import re
import struct
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


class ProbeError(ValueError):
    pass


class ProbeLimit(ProbeError):
    pass


def probe_mp4(store, obj, budget=262144):
    """Read box headers and timing fields; skip media payload and large indexes."""
    remaining, calls, movie_duration, codec = budget, 0, None, None

    def read(offset, length):
        nonlocal remaining, calls
        if length < 0 or offset < 0 or offset + length > obj.size:
            raise ProbeError("Truncated MP4")
        remaining -= length
        calls += 1
        if remaining < 0 or calls > 256:
            raise ProbeLimit("Metadata probe limit reached")
        stream = store.read(obj.key, offset, offset + length - 1, obj.etag)
        try:
            data = stream.read(length)
        finally:
            stream.close()
        if len(data) != length:
            raise ProbeError("Truncated MP4")
        return data

    saw_ftyp, saw_moov = False, False

    def boxes(begin, end, depth=0):
        nonlocal movie_duration, codec, saw_ftyp, saw_moov
        if depth > 8:
            raise ProbeLimit("Nested metadata limit reached")
        pos = begin
        while pos < end:
            if end - pos < 8:
                raise ProbeError("Invalid box boundary")
            head = read(pos, 8)
            size, kind = struct.unpack(">I4s", head)
            header = 8
            if size == 1:
                size = struct.unpack(">Q", read(pos + 8, 8))[0]
                header = 16
            elif size == 0:
                size = end - pos
            if size < header or pos + size > end:
                raise ProbeError("Invalid box size")
            payload, available = pos + header, size - header
            if kind == b"ftyp" and depth == 0:
                saw_ftyp = True
            if kind == b"moov" and depth == 0:
                saw_moov = True
            if kind in {b"moov", b"trak", b"mdia", b"minf", b"stbl"}:
                boxes(payload, pos + size, depth + 1)
            elif kind == b"mvhd":
                p = read(payload, min(available, 32))
                if not p or p[0] not in {0, 1}:
                    raise ProbeError("Unknown movie header")
                off = 20 if p[0] == 1 else 12
                width = 8 if p[0] == 1 else 4
                if len(p) < off + 4 + width:
                    raise ProbeError("Truncated movie timing")
                scale = int.from_bytes(p[off : off + 4], "big")
                ticks = int.from_bytes(p[off + 4 : off + 4 + width], "big")
                if not scale or ticks in {0, 2 ** (width * 8) - 1}:
                    raise ProbeError("Unknown duration")
                movie_duration = ticks / scale
            elif kind == b"stsd" and available >= 16:
                fmt = read(payload, 16)[12:16].decode("ascii", "replace")
                if fmt in {"avc1", "avc3", "hvc1", "hev1", "av01", "vp09"}:
                    codec = fmt
            pos += size

    boxes(0, obj.size)
    if (
        not saw_ftyp
        or not saw_moov
        or not movie_duration
        or not 0 < movie_duration < 86400
    ):
        raise ProbeError("Missing or invalid MP4 timing")
    return movie_duration, codec or "unknown"


def recording_start(key, tz_name, uploaded, duration):
    stamps = re.findall(r"(?<!\d)(20\d{12})(?!\d)", key.rsplit("/", 1)[-1])
    if not stamps:
        raise ValueError("Unrecognized filename timestamp")
    naive = datetime.strptime(stamps[0], "%Y%m%d%H%M%S")
    tz = ZoneInfo(tz_name)
    candidates = set()
    for fold in (0, 1):
        aware = naive.replace(tzinfo=tz, fold=fold)
        utc = aware.astimezone(timezone.utc)
        if utc.astimezone(tz).replace(tzinfo=None) == naive:
            candidates.add(utc.timestamp())
    if not candidates:
        raise ValueError("Timestamp falls in a nonexistent local hour")
    if len(candidates) == 2:
        # Upload time is evidence, not proof: delayed uploads can make both folds plausible.
        plausible = [t for t in candidates if -120 <= uploaded - (t + duration) <= 600]
        if len(plausible) != 1:
            raise ValueError(
                "Ambiguous DST timestamp; timezone/clock evidence required"
            )
        return plausible[0], "DST fold inferred from upload timing"
    result = candidates.pop()
    note = "Camera clock may be ahead" if result > uploaded + 120 else None
    return result, note


def day_bounds(day, tz_name):
    d = date.fromisoformat(day)
    tz = ZoneInfo(tz_name)
    return (
        datetime.combine(d, time.min, tz).timestamp(),
        datetime.combine(d + timedelta(days=1), time.min, tz).timestamp(),
    )


def timeline(rows, start, end, now):
    clips = []
    for row in rows:
        r = dict(row)
        if r["start"] < end and r["end"] > start:
            clips.append(
                {
                    k: r[k]
                    for k in (
                        "id",
                        "start",
                        "end",
                        "duration",
                        "size",
                        "codec",
                        "timestamp_note",
                    )
                }
            )
    clips.sort(key=lambda c: (c["start"], c["id"]))
    gaps, coverage, cursor = [], 0, start
    past_end = max(start, min(end, now))
    for c in clips:
        a, b = max(start, c["start"]), min(past_end, c["end"])
        if a >= past_end or b <= start:
            continue
        if a - cursor > 3:
            gaps.append({"start": cursor, "end": a})
        coverage += max(0, b - max(cursor, a))
        cursor = max(cursor, b)
    if past_end - cursor > 3:
        gaps.append({"start": cursor, "end": past_end})
    return {
        "clips": clips,
        "gaps": gaps,
        "start": start,
        "end": end,
        "covered_seconds": coverage,
        "now": now,
    }
