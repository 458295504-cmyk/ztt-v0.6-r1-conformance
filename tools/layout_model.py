#!/usr/bin/env python3
"""
Reference model for Ztt v0.6 section 2.6 (Memory), strided forms, packed datatypes.
Compare against gem5 ACTUAL dumps captured by dtype_probe7.sh.

Spec rules (verbatim semantics):
  E = element bits, P = pack_factor, N = sqrt(AME_NELEM)   (profile: AME_NELEM=16 -> N=4)
  .st  : N segments. Segment i contains P*N*E bits; seg_bytes = ceil(P*N*E/8).
         element (sq,i,j) starts at bit offset (sq*N + j)*E within that segment.
  .tst : P*N segments. Segment (sq*N + j) contains N*E bits; seg_bytes = ceil(N*E/8).
         element (sq,i,j) starts at bit offset i*E within that segment.
  Each segment begins at (base + seg*stride).
  Element in M register: element index = sq*N*N + i*N + j  (row-major within square, squares ascending).
  Little-endian byte order within the bit string.
"""
import re, sys, json

N = 4

def elem_bits(dtype_hex):
    """Return (E, P) for the descriptor encodings we tested."""
    d = int(dtype_hex, 16)
    # These were established empirically on gem5 (descriptor -> E,P); keep explicit table.
    table = {
        0x14300110: (16, 2),   # fp16
        0x20300110: (16, 2),   # bf16
        0x40000020: (32, 1),   # i32
        0x40000008: (8, 4),    # int8
    }
    return table[d]

def parse_mem(buf_words):
    """buf_words: list of '0x........' -> bytearray (little endian per 32-bit word)."""
    m = bytearray()
    for w in buf_words:
        v = int(w, 16)
        m += v.to_bytes(4, "little")
    return m

def get_bits(mem, byte_off, nbits):
    """Read nbits starting at bit position byte_off*8 (little-endian bit string)."""
    nb = (nbits + 7) // 8
    chunk = mem[byte_off: byte_off + nb]
    if len(chunk) < nb:
        chunk = chunk + bytes(nb - len(chunk))   # out of buffer -> zero (matches probe only if buffer long enough)
    val = int.from_bytes(chunk, "little")
    return val & ((1 << nbits) - 1)

def put_bits(mem, byte_off, nbits, val):
    nb = (nbits + 7) // 8
    v = val & ((1 << nbits) - 1)
    chunk = v.to_bytes(nb, "little")
    # if final field does not end on byte boundary, unused high bits written as zero (spec)
    for k in range(nb):
        if byte_off + k < len(mem):
            mem[byte_off + k] = chunk[k]

def load_st(mem, E, P, stride):
    """mls.st -> list of P*N*N element values."""
    elems = [0] * (P * N * N)
    seg_bytes = (P * N * E + 7) // 8
    for i in range(N):
        seg_base = i * stride
        for sq in range(P):
            for j in range(N):
                bitoff = (sq * N + j) * E
                v = get_bits(mem, seg_base, P * N * E) >> bitoff
                v &= (1 << E) - 1
                elems[sq * N * N + i * N + j] = v
    return elems

def load_tst(mem, E, P, stride):
    elems = [0] * (P * N * N)
    seg_bytes = (N * E + 7) // 8
    for sq in range(P):
        for j in range(N):
            seg = sq * N + j
            seg_base = seg * stride
            segval = get_bits(mem, seg_base, N * E)
            for i in range(N):
                v = (segval >> (i * E)) & ((1 << E) - 1)
                elems[sq * N * N + i * N + j] = v
    return elems

def elems_to_words(elems, E):
    """Pack elements back-to-back into 32-bit words (register bit string)."""
    nwords = (len(elems) * E + 31) // 32
    val = 0
    for k, e in enumerate(elems):
        val |= e << (k * E)
    return [f"0x{((val >> (32 * w)) & 0xffffffff):08x}" for w in range(nwords)]

def store_st(mem, elems, E, P, stride):
    seg_bytes = (P * N * E + 7) // 8
    for i in range(N):
        seg_base = i * stride
        segval = 0
        for sq in range(P):
            for j in range(N):
                e = elems[sq * N * N + i * N + j]
                segval |= e << ((sq * N + j) * E)
        put_bits(mem, seg_base, P * N * E, segval)

def store_tst(mem, elems, E, P, stride):
    for sq in range(P):
        for j in range(N):
            seg = sq * N + j
            segval = 0
            for i in range(N):
                e = elems[sq * N * N + i * N + j]
                segval |= e << (i * E)
            put_bits(mem, seg * stride, N * E, segval)

def words_to_mem(words):
    m = bytearray()
    for w in words:
        m += int(w, 16).to_bytes(4, "little")
    return m

def mem_to_words(mem):
    return [f"0x{int.from_bytes(mem[k:k+4], 'little'):08x}" for k in range(0, len(mem) - 3, 4)]

def parse_actual(log_text, key):
    m = re.search(r"ACTUAL %s ((?:0x[0-9a-f]+\s*)+)" % key, log_text)
    return m.group(1).split() if m else None

def hexes(n, start=0):
    return [f"0x{start + k:08x}" for k in range(n)]

def halves(labels):
    return [f"0x{(labels[2*k] | (labels[2*k+1] << 16)):08x}" for k in range(len(labels) // 2)]

def bytes8(bs):
    return [f"0x{(bs[4*k] | (bs[4*k+1] << 8) | (bs[4*k+2] << 16) | (bs[4*k+3] << 24)):08x}" for k in range(len(bs) // 4)]

def W(halves_list):
    return halves(halves_list)

FP16, BF16, I32, I8 = "0x14300110", "0x20300110", "0x40000020", "0x40000008"

def build_inputs():
    """Recreate exactly the inputs used by dtype_probe7.sh."""
    cases = {}
    lab = lambda base, n: [base + k for k in range(n)]
    bb = lambda n, base=0x40: [(k & 0xff) for k in range(n)]
    cases["f1_st_load_fp16_s32"] = ("st", "load", FP16, 32, W(lab(0x0100, 64)))
    cases["f2_st_store_fp16_s32"] = ("st", "store", FP16, 32, W(lab(0x0200, 32)))
    cases["f3_tst_load_fp16_s8"] = ("tst", "load", FP16, 8, W(lab(0x0300, 32)))
    cases["f4_tst_store_fp16_s8"] = ("tst", "store", FP16, 8, W(lab(0x0400, 32)))
    cases["f5_st_load_fp16_s16"] = ("st", "load", FP16, 16, W(lab(0x0500, 32)))
    cases["f7_tst_load_fp16_s16"] = ("tst", "load", FP16, 16, W(lab(0x0700, 64)))
    cases["g1_st_load_bf16_s32"] = ("st", "load", BF16, 32, W(lab(0x1100, 64)))
    cases["g2_st_store_bf16_s32"] = ("st", "store", BF16, 32, W(lab(0x1200, 32)))
    cases["g3_tst_load_bf16_s8"] = ("tst", "load", BF16, 8, W(lab(0x1300, 32)))
    cases["g4_tst_store_bf16_s8"] = ("tst", "store", BF16, 8, W(lab(0x1400, 32)))
    cases["h1_st_load_int8_s32"] = ("st", "load", I8, 32, bytes8([(0x40 + (k & 0x3f) + (0x40 if k >= 64 else 0)) for k in range(128)]))  # probe7 used this 64-periodic label
    cases["h2_st_store_int8_s32"] = ("st", "store", I8, 32, bytes8([0x80 + k for k in range(64)]))
    cases["h3_tst_load_int8_s16"] = ("tst", "load", I8, 16, bytes8(bb(256)))   # 16 segs x 4B, last at byte 240 -> need 244B; use 256B
    cases["h5_tst_load_int8_s32"] = ("tst", "load", I8, 32, bytes8(bb(512)))   # 16 segs, last at 480 -> 484B; use 512B
    cases["h4_tst_load_int8_s8"] = ("tst", "load", I8, 8, bytes8([0x40 + k for k in range(64)]))
    cases["h6_tst_store_int8_s16"] = ("tst", "store", I8, 16, bytes8([0x80 + k for k in range(64)]))
    cases["f9_tst_load_fp16_s32"] = ("tst", "load", FP16, 32, W(lab(0x0900, 128)))
    cases["f10_tst_store_fp16_s32"] = ("tst", "store", FP16, 32, W(lab(0x0a00, 32)))
    cases["f11_st_load_fp16_s4"] = ("st", "load", FP16, 4, W(lab(0x0b00, 16)))
    cases["f12_st_load_fp16_s3"] = ("st", "load", FP16, 3, W(lab(0x0c00, 16)))
    cases["f13_st_load_fp16_s0"] = ("st", "load", FP16, 0, W(lab(0x0d00, 16)))
    cases["f14_st_load_fp16_s1"] = ("st", "load", FP16, 1, W(lab(0x0e00, 16)))
    cases["g5_tst_load_bf16_s32"] = ("tst", "load", BF16, 32, W(lab(0x1500, 128)))
    return cases

def model(name, form, kind, dtype, stride, buf):
    E, P = elem_bits(dtype)
    mem = parse_mem(buf)
    if kind == "load":
        elems = load_st(mem, E, P, stride) if form == "st" else load_tst(mem, E, P, stride)
        return elems_to_words(elems, E)
    # store: tile = buf (register image), output buffer 0x777-filled; length per probe
    nout = next(v for k, v in [("f2", 32), ("g2", 32), ("h2", 32), ("f4", 16), ("g4", 16), ("f10", 64), ("h6", 64)] if name.startswith(k + "_"))
    out = bytearray()
    for _ in range(nout):
        out += (0x777).to_bytes(4, "little")   # framework buffer init "0x777" = 0x00000777 per word
    tile_mem = words_to_mem(buf)
    elems = []
    val = int.from_bytes(tile_mem, "little")
    for k in range(P * N * N):
        elems.append((val >> (k * E)) & ((1 << E) - 1))
    if form == "st":
        store_st(out, elems, E, P, stride)
    else:
        store_tst(out, elems, E, P, stride)
    return mem_to_words(out)

if __name__ == "__main__":
    logdirs = sys.argv[1:]
    cases = build_inputs()
    n_ok = n_bad = 0
    for name, (form, kind, dtype, stride, buf) in cases.items():
        log = None
        for d in logdirs:
            p = f"{d}/{name}.log"
            try:
                log = open(p, encoding="utf-8", errors="replace").read(); break
            except FileNotFoundError:
                pass
        if log is None:
            print(f"{name:28s} (no log)")
            continue
        key = "m3" if kind == "load" else "out"
        actual = parse_actual(log, key)
        if actual is None:
            print(f"{name:28s} (no ACTUAL)")
            continue
        expect = model(name, form, kind, dtype, stride, buf)
        n = min(len(actual), len(expect))
        ok = actual[:n] == expect[:n]
        n_ok += ok; n_bad += (not ok)
        print(f"{name:28s} {'MATCH' if ok else 'MISMATCH'}  (n={n})")
        if not ok:
            for k in range(n):
                if actual[k] != expect[k]:
                    print(f"    [{k}] gem5={actual[k]} model={expect[k]}")
    print(f"\nsummary: {n_ok} match, {n_bad} mismatch")
