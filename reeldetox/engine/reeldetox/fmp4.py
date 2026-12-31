"""Split a byte stream of fragmented MP4 into an init segment and whole fragments.

The browser may append media in arbitrary slices, so boxes are reassembled here.
"""
import struct


class NotMp4(ValueError):
    pass


_TOP = {b"ftyp", b"styp", b"moov", b"moof", b"mdat", b"sidx", b"emsg", b"prft",
        b"free", b"skip", b"mfra", b"uuid", b"ssix", b"pdin", b"meta", b"wide"}


class BoxSplitter:
    def __init__(self):
        self.buf = bytearray()
        self.ftyp = b""
        self.moof = None

    def reset(self):
        """MediaSource abort(): drop a half-received box."""
        self.buf.clear()
        self.moof = None

    def feed(self, data):
        self.buf += data
        out = []
        while len(self.buf) >= 8:
            size, kind = struct.unpack_from(">I4s", self.buf)
            if kind not in _TOP:
                raise NotMp4(repr(bytes(self.buf[:8])))
            if size == 1:
                if len(self.buf) < 16:
                    break
                size = struct.unpack_from(">Q", self.buf, 8)[0]
            if size < 8:
                raise NotMp4("unsupported box size")
            if len(self.buf) < size:
                break
            box = bytes(self.buf[:size])
            del self.buf[:size]
            if kind == b"ftyp":
                self.ftyp = box
            elif kind == b"moov":
                out.append(("init", self.ftyp + box))
            elif kind == b"moof":
                self.moof = box
            elif kind == b"mdat" and self.moof:
                out.append(("frag", self.moof + box))
                self.moof = None
        return out
