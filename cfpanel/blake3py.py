"""BLAKE3 hash in plain Python (based on the public-domain BLAKE3 reference implementation, CC0 / Apache-2.0).
Cloudflare Pages Direct Upload names each file by a BLAKE3 hash, the same way Wrangler does."""
_IV = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)
_PERM = (2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8)
CHUNK_START, CHUNK_END, PARENT, ROOT = 1, 2, 4, 8
CHUNK_LEN, BLOCK_LEN = 1024, 64
M32 = 0xFFFFFFFF


def _g(s, a, b, c, d, x, y):
    s[a] = (s[a] + s[b] + x) & M32
    v = s[d] ^ s[a]
    s[d] = ((v >> 16) | (v << 16)) & M32
    s[c] = (s[c] + s[d]) & M32
    v = s[b] ^ s[c]
    s[b] = ((v >> 12) | (v << 20)) & M32
    s[a] = (s[a] + s[b] + y) & M32
    v = s[d] ^ s[a]
    s[d] = ((v >> 8) | (v << 24)) & M32
    s[c] = (s[c] + s[d]) & M32
    v = s[b] ^ s[c]
    s[b] = ((v >> 7) | (v << 25)) & M32


def _round(s, m):
    _g(s, 0, 4, 8, 12, m[0], m[1])
    _g(s, 1, 5, 9, 13, m[2], m[3])
    _g(s, 2, 6, 10, 14, m[4], m[5])
    _g(s, 3, 7, 11, 15, m[6], m[7])
    _g(s, 0, 5, 10, 15, m[8], m[9])
    _g(s, 1, 6, 11, 12, m[10], m[11])
    _g(s, 2, 7, 8, 13, m[12], m[13])
    _g(s, 3, 4, 9, 14, m[14], m[15])


def _compress(cv, m, counter, block_len, flags):
    s = list(cv) + list(_IV[:4]) + [counter & M32, (counter >> 32) & M32, block_len, flags]
    m = list(m)
    for r in range(7):
        _round(s, m)
        if r < 6:
            m = [m[i] for i in _PERM]
    for i in range(8):
        s[i] ^= s[i + 8]
        s[i + 8] ^= cv[i]
    return s


def _words(block):
    block = block + bytes(BLOCK_LEN - len(block))
    return [int.from_bytes(block[i:i + 4], "little") for i in range(0, 64, 4)]


class _Output:
    def __init__(self, cv, m, counter, block_len, flags):
        self.cv, self.m, self.counter, self.block_len, self.flags = cv, m, counter, block_len, flags

    def chaining_value(self):
        return _compress(self.cv, self.m, self.counter, self.block_len, self.flags)[:8]

    def root_bytes(self, n=32):
        out, oc = b"", 0
        while len(out) < n:
            w = _compress(self.cv, self.m, oc, self.block_len, self.flags | ROOT)
            out += b"".join(x.to_bytes(4, "little") for x in w)
            oc += 1
        return out[:n]


class _Chunk:
    def __init__(self, key, counter):
        self.cv, self.counter, self.buf, self.blocks = list(key), counter, b"", 0

    def __len__(self):
        return BLOCK_LEN * self.blocks + len(self.buf)

    def _start(self):
        return CHUNK_START if self.blocks == 0 else 0

    def update(self, data):
        while data:
            if len(self.buf) == BLOCK_LEN:
                self.cv = _compress(self.cv, _words(self.buf), self.counter, BLOCK_LEN, self._start())[:8]
                self.blocks += 1
                self.buf = b""
            take = min(BLOCK_LEN - len(self.buf), len(data))
            self.buf += data[:take]
            data = data[take:]

    def output(self):
        return _Output(self.cv, _words(self.buf), self.counter, len(self.buf), self._start() | CHUNK_END)


def _parent(l, r):
    return _Output(list(_IV), list(l) + list(r), 0, BLOCK_LEN, PARENT)


def blake3(data: bytes, n=32) -> bytes:
    chunk, stack = _Chunk(_IV, 0), []
    i = 0
    while i < len(data):
        if len(chunk) == CHUNK_LEN:
            cv = chunk.output().chaining_value()
            total = chunk.counter + 1
            while total & 1 == 0:
                cv = _parent(stack.pop(), cv).chaining_value()
                total >>= 1
            stack.append(cv)
            chunk = _Chunk(_IV, chunk.counter + 1)
        take = min(CHUNK_LEN - len(chunk), len(data) - i)
        chunk.update(data[i:i + take])
        i += take
    out = chunk.output()
    for cv in reversed(stack):
        out = _parent(cv, out.chaining_value())
    return out.root_bytes(n)
