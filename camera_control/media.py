import re
import struct
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


class ProbeError(ValueError):
    pass


class ProbeLimit(ProbeError):
    pass


def probe_mp4(store, obj, budget=262144):
    """Bounded header-only probe, including Reolink fragmented MP4 timing."""
    remaining, calls = budget, 0
    cache = []
    tracks, defaults, fragments = {}, {}, {}
    movie_duration, codec = None, None
    saw_ftyp = saw_moov = False

    def read(offset, length):
        nonlocal remaining, calls
        if length < 0 or offset < 0 or offset + length > obj.size:
            raise ProbeError("Truncated MP4")
        for start, data in reversed(cache):
            if start <= offset and offset + length <= start + len(data):
                return data[offset - start : offset - start + length]
        if length > remaining or calls >= 256:
            raise ProbeLimit("Metadata probe limit reached")
        # A small read-ahead covers a whole fragment header with one ranged read.
        # Tiny explicitly supplied budgets retain exact reads for ordinary MP4s.
        amount = min(
            max(length, 1024 if budget >= 262144 else length),
            remaining,
            obj.size - offset,
        )
        stream = store.read(obj.key, offset, offset + amount - 1, obj.etag)
        try:
            data = bytearray()
            while len(data) < amount:
                chunk = stream.read(amount - len(data))
                if not chunk:
                    break
                data.extend(chunk)
        finally:
            stream.close()
        remaining -= amount
        calls += 1
        if len(data) != amount:
            raise ProbeError("Truncated MP4")
        cache.append((offset, bytes(data)))
        return bytes(data[:length])

    def boxes(begin, end):
        pos = begin
        count = 0
        while pos < end:
            count += 1
            if count > 10000 or end - pos < 8:
                raise ProbeError("Invalid box boundary")
            size, kind = struct.unpack(">I4s", read(pos, 8))
            header = 8
            if size == 1:
                size = int.from_bytes(read(pos + 8, 8), "big")
                header = 16
            elif size == 0:
                size = end - pos
            if size < header or pos + size > end:
                raise ProbeError("Invalid box size")
            yield kind, pos + header, pos + size
            pos += size

    def timing(payload, end):
        version = read(payload, 1)[0]
        if version not in (0, 1):
            raise ProbeError("Unknown timing version")
        off, width = (20, 8) if version else (12, 4)
        if payload + off + 4 + width > end:
            raise ProbeError("Truncated timing")
        scale = int.from_bytes(read(payload + off, 4), "big")
        ticks = int.from_bytes(read(payload + off + 4, width), "big")
        return scale, ticks if ticks != 2 ** (width * 8) - 1 else 0

    def metadata(begin, end, track=None, depth=0):
        nonlocal movie_duration, codec
        if depth > 8:
            raise ProbeLimit("Nested metadata limit reached")
        for kind, a, b in boxes(begin, end):
            if kind == b"trak":
                t = {}
                metadata(a, b, t, depth + 1)
                if "id" in t:
                    tracks[t["id"]] = t
            elif kind in (b"mdia", b"minf", b"stbl", b"mvex"):
                metadata(a, b, track, depth + 1)
            elif kind == b"mvhd":
                scale, ticks = timing(a, b)
                if not scale:
                    raise ProbeError("Invalid movie timescale")
                movie_duration = ticks / scale if ticks else None
            elif kind == b"mdhd" and track is not None:
                track["scale"], _ = timing(a, b)
            elif kind == b"tkhd" and track is not None:
                off = 20 if read(a, 1)[0] == 1 else 12
                track["id"] = int.from_bytes(read(a + off, 4), "big")
            elif kind == b"hdlr" and track is not None:
                track["video"] = read(a + 8, 4) == b"vide"
            elif kind == b"stsd" and b - a >= 16:
                fmt = read(a + 12, 4).decode("ascii", "replace")
                if fmt in {"avc1", "avc3", "hvc1", "hev1", "av01", "vp09"}:
                    codec = fmt
            elif kind == b"trex" and b - a >= 20:
                tid = int.from_bytes(read(a + 4, 4), "big")
                defaults[tid] = int.from_bytes(read(a + 12, 4), "big")

    def fragment(begin, end):
        for kind, a, b in boxes(begin, end):
            if kind != b"traf":
                continue
            tid, base, default, spans = None, None, None, []
            for k, p, q in boxes(a, b):
                if k == b"tfhd":
                    flags = int.from_bytes(read(p, 4), "big") & 0xFFFFFF
                    tid = int.from_bytes(read(p + 4, 4), "big")
                    off = p + 8 + (8 if flags & 1 else 0) + (4 if flags & 2 else 0)
                    if flags & 8:
                        default = int.from_bytes(read(off, 4), "big")
                elif k == b"tfdt":
                    version = read(p, 1)[0]
                    if version not in (0, 1):
                        raise ProbeError("Unknown fragment timing")
                    base = int.from_bytes(read(p + 4, 8 if version else 4), "big")
                elif k == b"trun":
                    spans.append((p, q))
            if tid is None or tid not in tracks:
                raise ProbeError("Unknown fragment track")
            duration = 0
            for p, q in spans:
                flags = int.from_bytes(read(p, 4), "big") & 0xFFFFFF
                count = int.from_bytes(read(p + 4, 4), "big")
                if count > 1000000:
                    raise ProbeLimit("Fragment sample limit")
                offset = p + 8 + (4 if flags & 1 else 0) + (4 if flags & 4 else 0)
                stride = sum(4 for flag in (0x100, 0x200, 0x400, 0x800) if flags & flag)
                if offset + stride * count > q:
                    raise ProbeError("Truncated sample table")
                if flags & 0x100:
                    raw = read(offset, stride * count)
                    duration += sum(
                        int.from_bytes(raw[i * stride : i * stride + 4], "big")
                        for i in range(count)
                    )
                else:
                    per_sample = default if default is not None else defaults.get(tid)
                    if not per_sample:
                        raise ProbeError("Unknown sample duration")
                    duration += per_sample * count
            if duration <= 0:
                raise ProbeError("Empty fragment")
            prior = fragments.get(tid)
            if base is None:
                base = prior[1] if prior else 0
            if prior and base < prior[1] - 1:
                raise ProbeError("Nonmonotonic fragment timing")
            fragments[tid] = (prior[0] if prior else base, base + duration)

    for kind, a, b in boxes(0, obj.size):
        if kind == b"ftyp":
            saw_ftyp = True
        elif kind == b"moov":
            saw_moov = True
            metadata(a, b)
        elif kind == b"moof":
            fragment(a, b)
    if fragments:
        lengths = [
            (end - start) / tracks[tid]["scale"]
            for tid, (start, end) in fragments.items()
            if tracks[tid].get("video") and tracks[tid].get("scale")
        ]
        if not lengths:
            raise ProbeError("Missing fragmented video timing")
        movie_duration = max(lengths)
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
