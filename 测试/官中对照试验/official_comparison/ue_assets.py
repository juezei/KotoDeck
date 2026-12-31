"""Read selected unencrypted UE5 IoStore packages by directory entry."""
from io import BytesIO
import struct

from gold_ue import Cursor, _decode


class IoStore:
    def __init__(self, path):
        self.file = path.with_suffix('.ucas')
        toc = self.toc = path.read_bytes()
        version, header, n, blocks, width, codecs, stride, bs, size = struct.unpack_from('<9I', toc, 16)
        flags, seeds, _, extra = struct.unpack_from('<IIQI', toc, 80)
        if (version, flags, width, codecs, bs) != (5, 9, 12, 1, 65536):
            raise ValueError('unexpected UE container')
        self.chunks = header + n * 12
        self.blocks = self.chunks + n * 10 + (seeds + extra) * 4
        self.limit = blocks
        names = self.blocks + blocks * width
        if not toc[names:names+stride].startswith(b'Oodle\0'):
            raise ValueError('unknown UE codec')
        cursor = Cursor(toc, names + stride)
        end = cursor.pos + size
        cursor.text()
        directories = cursor.number()
        cursor.pos += directories * 16
        count = cursor.number()
        files = list(struct.iter_unpack('<III', toc[cursor.pos:cursor.pos+12*count]))
        cursor.pos += count * 12
        strings = [cursor.text() for _ in range(cursor.number())]
        if cursor.pos != end:
            raise ValueError('incomplete UE directory')
        self.entries = [(strings[name], index) for name, _, index in files if index < n]

    def extent(self, index):
        start = self.chunks + 10*index
        pos = int.from_bytes(self.toc[start:start+5], 'big')
        size = int.from_bytes(self.toc[start+5:start+10], 'big')
        if not 0 < size <= 64 << 20 or pos+size > self.limit*65536:
            raise ValueError('invalid UE extent')
        return pos, size

    def read(self, index):
        pos, size = self.extent(index)
        blocks = []
        chunks = []
        with self.file.open('rb') as stream:
            for i in range(pos >> 16, ((pos+size-1) >> 16) + 1):
                at = self.blocks + 12*i
                record = self.toc[at:at+12]
                packed = int.from_bytes(record[5:8], 'little')
                raw = int.from_bytes(record[8:11], 'little')
                if record[11] not in (0, 1) or not 0 < packed <= 131072 or not 0 < raw <= 65536:
                    raise ValueError('unexpected UE block type')
                stream.seek(int.from_bytes(record[:5], 'little'))
                data = stream.read(packed)
                if len(data) != packed or (not record[11] and packed != raw):
                    raise ValueError('truncated block')
                if record[11]:
                    blocks.append((data, raw))
                    chunks.append(raw)
                else:
                    chunks.append(data)
        start = pos & 65535
        decoded = BytesIO(_decode(blocks) if blocks else b'')
        joined = b''.join(decoded.read(chunk) if isinstance(chunk, int) else chunk for chunk in chunks)
        payload = joined[start:start+size]
        if len(payload) != size:
            raise ValueError('truncated UE package')
        return payload
