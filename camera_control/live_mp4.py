"""Bounded fMP4 normalization for read-only observation of growing uploads.

Reolink omits tfdt and uses absolute tfhd offsets. HLS needs a decode clock and
fragment-relative offsets. Encoded samples are copied byte-for-byte, never decoded.
"""
import struct

MAX_BOX = 8_000_000


def box(kind, data):
    return struct.pack('>I4s', len(data) + 8, kind) + data


def boxes(data):
    pos = 0
    while pos < len(data):
        if len(data) - pos < 8:
            raise ValueError('truncated_box')
        length, kind = struct.unpack_from('>I4s', data, pos)
        if not 8 <= length <= MAX_BOX or pos + length > len(data):
            raise ValueError('invalid_box')
        yield kind, data[pos + 8:pos + length]
        pos += length


def u32(data, offset):
    if offset + 4 > len(data):
        raise ValueError('truncated_metadata')
    return struct.unpack_from('>I', data, offset)[0]


def init_tracks(init):
    tracks, defaults = {}, {}
    for kind, moov in boxes(init):
        if kind != b'moov':
            continue
        for k, body in boxes(moov):
            if k == b'mvex':
                for t, d in boxes(body):
                    if t == b'trex':
                        defaults[u32(d, 4)] = (u32(d, 12), u32(d, 16))
            if k != b'trak':
                continue
            tid = scale = None
            video = False
            for t, d in boxes(body):
                if t == b'tkhd':
                    tid = u32(d, 20 if d[0] == 1 else 12)
                if t == b'mdia':
                    for m, v in boxes(d):
                        if m == b'mdhd':
                            scale = u32(v, 20 if v[0] == 1 else 12)
                        if m == b'hdlr':
                            video = v[8:12] == b'vide'
            if tid and scale:
                tracks[tid] = {'scale': scale, 'video': video}
    if not tracks or len(tracks) > 4 or not any(t['video'] for t in tracks.values()):
        raise ValueError('unsupported_tracks')
    for tid, t in tracks.items():
        t['duration'], t['size'] = defaults.get(tid, (0, 0))
    return tracks


def normalize(moof, mdat, source_offset, tracks, clocks):
    """Return standalone moof+mdat, video duration, next track clocks.

    source_offset points to the original moof box. Only complete boxes accepted;
    reject unusual offset layouts rather than publish possibly wrong footage.
    """
    if len(moof) > MAX_BOX or len(mdat) > MAX_BOX:
        raise ValueError('fragment_too_large')
    if list(boxes(mdat))[0][0] != b'mdat':
        raise ValueError('missing_mdat')
    trafs, other, next_clocks, duration = [], [], dict(clocks), None
    media_start = source_offset + len(moof) + 8
    for kind, body in boxes(moof[8:]):
        if kind != b'traf':
            if kind == b'mfhd':
                other.append(box(kind, body))
            continue
        fields = list(boxes(body))
        headers = [d for k, d in fields if k == b'tfhd']
        if len(headers) != 1:
            raise ValueError('missing_track_header')
        h = headers[0]
        flags, tid = u32(h, 0), u32(h, 4)
        if tid not in tracks:
            raise ValueError('unknown_track')
        p = 8
        base = source_offset
        if flags & 1:
            if len(h) < p + 8:
                raise ValueError('truncated_base_offset')
            base = int.from_bytes(h[p:p + 8], 'big'); p += 8
        rest = h[p:]
        if flags & 2:
            p += 4
        default_duration, default_size = tracks[tid]['duration'], tracks[tid]['size']
        if flags & 8:
            default_duration = u32(h, p); p += 4
        if flags & 16:
            default_size = u32(h, p)
        new_h = struct.pack('>II', (flags & ~1) | 0x020000, tid) + rest
        runs, total, implicit_offset = [], 0, None
        for k, d in fields:
            if k != b'trun':
                continue
            fl, count = u32(d, 0), u32(d, 4)
            if not 0 < count <= 10000:
                raise ValueError('invalid_sample_count')
            pos = 8
            if fl & 1:
                offset = struct.unpack_from('>i', d, pos)[0]; pos += 4
                relative = base + offset - media_start
            else:
                relative = implicit_offset if implicit_offset is not None else base - media_start
            tail = d[pos:]
            if fl & 4:
                pos += 4
            stride = 4 * sum(bool(fl & f) for f in (0x100, 0x200, 0x400, 0x800))
            if pos + count * stride != len(d):
                raise ValueError('invalid_sample_table')
            nbytes = ticks = 0
            for i in range(count):
                q = pos + i * stride
                sample_duration = u32(d, q) if fl & 0x100 else default_duration
                q += 4 if fl & 0x100 else 0
                sample_size = u32(d, q) if fl & 0x200 else default_size
                if not sample_duration or not sample_size:
                    raise ValueError('unknown_sample_layout')
                ticks += sample_duration; nbytes += sample_size
            if relative < 0 or relative + nbytes > len(mdat) - 8:
                raise ValueError('sample_outside_fragment')
            implicit_offset = relative + nbytes
            total += ticks
            runs.append((fl | 1, count, relative, tail))
        if not runs:
            raise ValueError('missing_samples')
        start = clocks.get(tid, 0)
        next_clocks[tid] = start + total
        if tracks[tid]['video']:
            duration = total / tracks[tid]['scale']
        trafs.append((new_h, start, runs))
    if duration is None or not 0 < duration <= 10:
        raise ValueError('unsupported_fragment_duration')

    def render(offset):
        result = b''.join(other)
        for h, start, runs in trafs:
            data = box(b'tfhd', h) + box(b'tfdt', b'\x01\0\0\0' + struct.pack('>Q', start))
            for fl, count, relative, tail in runs:
                data += box(b'trun', struct.pack('>IIi', fl, count, offset + relative) + tail)
            result += box(b'traf', data)
        return box(b'moof', result)
    sized = render(0)
    return render(len(sized) + 8) + mdat, duration, next_clocks


def canonical_init(data):
    """HLS ISO6 initialization, stable across recordings with the same codecs.

    Per-recording creation/modification/duration fields are not stream identity.
    Preserve all codec/sample descriptions and track IDs unchanged.
    """
    def movie(payload):
        output = b''
        for kind, body in boxes(payload):
            if kind in (b'trak', b'mdia'):
                body = movie(body)
            elif kind in (b'mvhd', b'tkhd', b'mdhd'):
                body = bytearray(body)
                if not body or body[0] not in (0, 1):
                    raise ValueError('unsupported_init_clock')
                version = body[0]
                clock_end = 20 if version else 12
                duration_start = (28 if version else 20) if kind == b'tkhd' else (24 if version else 16)
                width = 8 if version else 4
                if len(body) < duration_start + width:
                    raise ValueError('truncated_init_clock')
                body[4:clock_end] = bytes(clock_end-4)
                body[duration_start:duration_start+width] = bytes(width)
                body = bytes(body)
            output += box(kind, body)
        return output
    result = box(b'ftyp', b'iso6' + bytes(4) + b'iso6mp41')
    found = False
    for kind, body in boxes(data):
        if kind == b'moov':
            result += box(kind, movie(body)); found = True
    if not found:
        raise ValueError('missing_movie_header')
    return result
