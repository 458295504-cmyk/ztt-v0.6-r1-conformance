"""Generate R1 variant cases from the well-definedness constraint table.

Method (RVISmith, CCS 2025, adapted to Ztt v0.6):
  1. each instruction has a *dimension matrix* (constraint table, section 2)
  2. sampling is *coverage-first*: every value of a dimension is hit once
     before any value repeats (RVISmith sec.5 notes pure random misses rare
     combinations; with 19 instructions we can afford full coverage)
  3. an *agnostic-state model* (Md / Ad / data-defined) tracks which targets
     have a defined value, so expectations are only emitted for those
  4. each case predicts its own outcome class from the spec priority order
     (constraint table, section 0.1): trap > UN > well-defined

Empirical gem5 facts baked in (measured 2026-12-03, see constraint table):
  - msettyp with an unsupported/zero descriptor sets UN and does NOT write Md.
    => "unsupported descriptor" cases leave the register UNSET (acquire
       initial state is descriptor 0) instead of going through the types block.
  - .st/.tst loads with overlapping segments read the final memory image
    slice by slice; expectations are computed from the constructed memory.
  - mbcast supports i32<->u32 and i32->f32 conversions; f32->f32
    canonicalises NaN.
  - non-word strides (1/2/3) do NOT trap and the layout is byte-granular
    (docs/03, 23 layout probes): the strided helpers below are bit-exact per
    spec 2.6, so stride 1/2/3 cases carry full expectations ("ok") instead of
    being skipped as probes (changed 2026-12-14).

Output: plain case JSON accepted by isa/case_recipe.py.  Metadata goes to
manifest.json (the framework rejects unknown JSON keys).

Usage:
  python3 gen_variant.py --out cases_gen                     # 19 instructions
  python3 gen_variant.py --insn mss.st --count 20 --out d
  python3 gen_variant.py --validate cases_gen
"""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------- profile ----
N = 4
NELEM = 16
NUM_M = 32
NUM_ACC = 4
I32, U32, F32 = 0x40000020, 0x00000020, 0x20300120
DTYPE_NAME = {"i32": I32, "u32": U32, "f32": F32}
SENTINEL_MEM = 0x3E7          # 999, same as the hand-written cases
SENTINEL_OUT = 0x777
RB_M = 30                    # M register used to broadcast descriptors for read-back
RB_M2 = 31                   # second read-back register
USR_M = [m for m in range(NUM_M) if m not in (RB_M, RB_M2)]

ALL_INSNS = [
    "ame.acquire", "ame.release", "msettyp", "mgettyp", "asettyp", "agettyp",
    "mls.1r", "mls.cm", "mls.rm", "mls.st", "mls.tst",
    "mss.1r", "mss.cm", "mss.rm", "mss.st", "mss.tst",
    "mzero.2d.m", "mzero.2d.acc", "mbcast.m.x",
]

SCALARS = [0, 1, 7, -1, -7, 0x7FFFFFFF, -0x80000000, 0x55AA55AA]
STRIDES_OK = [16, 24, 32, 40, 48, 64]          # word multiples: segments stay aligned
STRIDES_PROBE = [0, 4, 8, 12, 20, 28, 36, 1, 2, 3]

PATTERNS = ["seq", "zero", "ones", "neg", "mixed"]
# descriptor dimension for typed memory ops: "unset" = leave Md at 0 (UN case)
MEM_DTYPES = ["i32", "i32", "u32", "f32", "unset"]
# (dst, src) pairs for mbcast; None = leave unset
BCAST_PAIRS = [
    ("i32", "i32"), ("u32", "u32"), ("f32", "f32"),
    ("u32", "i32"), ("i32", "u32"), ("f32", "i32"),
    ("unset", "i32"), ("i32", "unset"),
]

# ---- packed datatypes (measured on gem5 2026-12-07, see 参考资料/packed_layout_evidence) --
# Descriptors follow spec 2.4.1/2.4.3; fp16/bf16 are supported by this gem5 build,
# f64 / custom / reserved-bit-set descriptors are not (-> UN).
FP16, BF16, I8 = 0x14300110, 0x20300110, 0x40000008
PACKED_DESC = {"fp16": FP16, "bf16": BF16, "i8": I8}
# (E bits, P pack_factor) for every datatype name the generator may emit
ELEM_OF = {"i32": (32, 1), "u32": (32, 1), "f32": (32, 1),
           "fp16": (16, 2), "bf16": (16, 2), "i8": (8, 4)}
# packed types are only generated for the memory ops (behaviour of the other 13
# instructions is type-agnostic w.r.t. E: settyp stores a descriptor, zero is zero,
# 1r fixes E=UDS; mbcast conversions to fp16/bf16 are covered by mutate.py BC-*).
PACKED_MEM_DTYPES = ["fp16", "bf16", "i8"]
# stride pool for packed types: segment = P*N*E bits = 8P bytes (.st) / N*E = E/2 bytes (.tst)
# keep word multiples so segments stay aligned; int8 .tst has P*N=16 segments.
STRIDES_PACKED_OK = [16, 32, 48, 64]


def desc_of(dname):
    if dname in DTYPE_NAME:
        return DTYPE_NAME[dname]
    return PACKED_DESC[dname]


def tile(pattern, salt=0):
    if pattern == "seq":
        return [(i + 1 + salt) & 0xFFFFFFFF for i in range(NELEM)]
    if pattern == "zero":
        return [0] * NELEM
    if pattern == "ones":
        return [0xFFFFFFFF] * NELEM
    if pattern == "neg":
        return [(-(i + 1 + salt)) & 0xFFFFFFFF for i in range(NELEM)]
    return [((i * 37 + salt * 11) ^ (0x9E3779B9 if i % 2 else 0)) & 0xFFFFFFFF
            for i in range(NELEM)]


def transpose(t):
    return [t[c * N + r] for r in range(N) for c in range(N)]


def hx(v):
    return f"0x{v & 0xFFFFFFFF:08x}"


def hxlist(words):
    return [hx(w) for w in words]


class Sampler:
    """Coverage-first: each value is returned once before any repeats."""

    def __init__(self, rng):
        self.rng = rng
        self.bags = {}

    def pick(self, dim, values):
        bag = self.bags.get(dim)
        if not bag:
            bag = list(values)
            self.rng.shuffle(bag)
            self.bags[dim] = bag
        return bag.pop()


# -------------------------------------------------------------- builder ----
class Case:
    def __init__(self, insn):
        self.insn = insn
        self.c = {"instruction": insn, "fields": {}, "types": {}, "tiles": {},
                  "buffers": {}, "registers": {}, "before": [], "after": [],
                  "expect": {}}
        self.nbuf = 0
        self.outcome = "ok"
        self.dims = {}
        self.notes = []

    def set_type(self, m, dtype):
        """msettyp via the types block.  Only call with a SUPPORTED descriptor:
        gem5 sets UN for zero/garbage and the framework then reports UNRESOLVED."""
        supported = set(DTYPE_NAME.values()) | set(PACKED_DESC.values())
        assert dtype in supported, f"unsupported descriptor {dtype:#x} in types block"
        self.c["types"][f"m{m}"] = hx(dtype)

    def set_acc_type(self, a, dtype):
        assert dtype in DTYPE_NAME.values()
        self.c["types"][f"acc{a}"] = hx(dtype)

    def prefill(self, m, words):
        """Preset M[m] via mmove32.m.x (never UN, does not touch Md)."""
        self.c["tiles"][f"m{m}"] = hxlist(words)

    def buffer(self, words, name="mem"):
        self.c["buffers"][name] = hxlist(words)
        return name

    def ptr(self, reg, buf, word=0):
        self.c["registers"][reg] = {"buffer": buf, "word": word}

    def imm(self, reg, value):
        self.c["registers"][reg] = f"0x{value & ((1 << 64) - 1):x}"

    def before(self, insn, **f):
        self.c["before"].append([insn, f])

    def after(self, insn, **f):
        self.c["after"].append([insn, f])

    def exp_m(self, m, words):
        self.c["expect"][f"m{m}"] = hxlist(words)

    def exp_buf(self, buf, words):
        self.c["expect"][buf] = hxlist(words)

    def exp_status(self, v):
        self.c["expect"]["amestatus"] = v

    def exp_scalar(self, reg, v):
        self.c["expect"][reg] = f"0x{v & ((1 << 64) - 1):x}"

    def finish(self):
        c = self.c
        for k in ("types", "tiles", "buffers", "registers", "before", "after"):
            if not c[k]:
                del c[k]
        if not c["expect"]:
            raise ValueError(f"{self.insn}: no expectation")
        return c


# ------------------------------------------------------------- memory ----
# Bit-exact helpers for the strided forms (spec 2.6).  Strides here are plain
# byte counts; segments may overlap at any byte offset (gem5 measured, docs/03:
# stride 1/2/3 do not trap and follow the same byte-granular layout).  For
# stride % 4 == 0 these produce byte-identical images to the former
# word-granular arithmetic, so generated cases (and the RNG stream) are
# unchanged except for the seven former non-word-stride probes.
def size_for(stride_bytes):
    """Buffer size in words for the strided forms.  Layout per spec 2.6 with
    E=32, P=1: the last segment of either shape starts at (N-1)*stride bytes
    and holds ceil(N*E/8) = 16 bytes.  3*stride/4 words + NELEM+4 sentinel
    words covers that span for every word-multiple stride (byte strides
    1/2/3 need at most (N-1)*3+16 = 25 bytes, within the same margin); the
    formula is kept value-identical to the pre-bit-exact one on word multiples
    so existing word-stride cases stay byte-identical (determinism)."""
    return max(3 * (stride_bytes // 4) + NELEM + 4, 8 * N)


def _strided_image(t, kind, stride_bytes, size):
    """Final memory image after the store: segments put in ascending order at
    base + seg*stride bytes, each 16 bytes wide, later segment wins overlap
    (bit-level put, spec 2.6).  Elements follow the register bit-string order
    (sq*N*N + i*N + j, squares ascending row-major).  For word-multiple
    strides this is byte-identical to the previous word-granular writes."""
    mem = bytearray()
    for _ in range(size):
        mem += SENTINEL_MEM.to_bytes(4, "little")
    elems = [0] * (N * N)
    for i in range(N):
        for j in range(N):
            elems[i * N + j] = t[i * N + j]
    model_store(kind, mem, elems, 32, 1, stride_bytes)
    return [int.from_bytes(mem[k:k + 4], "little") for k in range(0, len(mem), 4)]


def st_image(t, stride_bytes, size):
    """Memory written by mss.st: N row segments, segment i at i*stride bytes.
    Later segments win on overlap (spec 2.6)."""
    return _strided_image(t, "st", stride_bytes, size)


def tst_image(t, stride_bytes, size):
    """Memory written by mss.tst: N column segments, segment j at j*stride bytes,
    each holding column j.  Later segments win on overlap."""
    return _strided_image(t, "tst", stride_bytes, size)


def _strided_load(src, kind, stride_bytes):
    """M register produced by an mls.st/tst reading byte image `src` (words or
    hex strings): segment bits are gathered from base + seg*stride (bit get)."""
    mem = bytearray()
    for w in src:
        v = int(w, 0) if isinstance(w, str) else w & 0xFFFFFFFF
        mem += v.to_bytes(4, "little")
    elems = model_load(kind, mem, 32, 1, stride_bytes)
    return tile_of_elems(elems, 32)


def st_load_expect(src, stride_bytes):
    """M register produced by mls.st reading memory `src` (row segments)."""
    return _strided_load(src, "st", stride_bytes)


def tst_load_expect(src, stride_bytes):
    """M register produced by mls.tst reading memory `src` (column segments)."""
    return _strided_load(src, "tst", stride_bytes)


def strided_source(t, kind, stride_bytes):
    """Memory image laid out so that an mls.st/tst read produces a tile-derived
    register.  Byte-granular (spec 2.6): element (i,j) of shape `kind` sits at
    byte offset seg(kind,i,j)*stride + 4*slot(kind,i,j).  Element writes follow
    the historical i-outer loop order, which for word-multiple strides is
    byte-identical to the previous word-granular strided_source (and for
    non-overlapping segments equals the store image; overlapping byte-stride
    segments keep the same later-element-wins semantics per write order).
    Callers compute the expectation with st_load_expect/tst_load_expect."""
    mem = bytearray()
    for _ in range(size_for(stride_bytes)):
        mem += SENTINEL_MEM.to_bytes(4, "little")
    slots = [(i, j) for i in range(N) for j in range(N)]
    for i, j in slots:
        seg = i if kind == "st" else j          # .st: row segments; .tst: column segments
        off = j if kind == "st" else i          # element position inside the segment
        _bits_put(mem, seg * stride_bytes + 4 * off, 32, t[i * N + j])
    return [int.from_bytes(mem[k:k + 4], "little") for k in range(0, len(mem), 4)]


# ------------------------------------------- packed (E, P) model, spec 2.6 ----
# Bit-exact model of section 2.6 for any (E, P).  Elements are E-bit fields packed
# back-to-back; the register bit string is squares-ascending, row-major inside a
# square: element index = sq*N*N + i*N + j.  Verified against gem5 with 23 label
# probes (fp16 / bf16 / int8 x .st/.tst x load/store x stride 0..32), 0 mismatch.
def _bits_get(mem, off, nbits):
    nb = (nbits + 7) // 8
    ch = mem[off: off + nb]
    if len(ch) < nb:
        ch = ch + bytes(nb - len(ch))
    return int.from_bytes(ch, "little") & ((1 << nbits) - 1)


def _bits_put(mem, off, nbits, val):
    nb = (nbits + 7) // 8
    ch = (val & ((1 << nbits) - 1)).to_bytes(nb, "little")
    for i in range(nb):
        if off + i < len(mem):
            mem[off + i] = ch[i]


def span_bytes(form, E, P, stride):
    """Bytes from base to the end of the last segment."""
    if form == "st":
        return (N - 1) * stride + (P * N * E + 7) // 8
    if form == "tst":
        return (P * N - 1) * stride + (N * E + 7) // 8
    return P * N * N * E // 8


def elems_of_tile(tile_words, E, P):
    """Interpret a 16-word register image as P*N*N E-bit elements."""
    val = 0
    for k, w in enumerate(tile_words):
        val |= (w & 0xFFFFFFFF) << (32 * k)
    return [(val >> (k * E)) & ((1 << E) - 1) for k in range(P * N * N)]


def tile_of_elems(elems, E):
    val = 0
    for k, e in enumerate(elems):
        val |= (e & ((1 << E) - 1)) << (k * E)
    return [(val >> (32 * k)) & 0xFFFFFFFF for k in range(NELEM)]


def model_load(form, mem, E, P, stride):
    """Elements produced by mls.{rm,cm,st,tst} reading `mem` at base 0."""
    if form == "rm":
        v = int.from_bytes(bytes(mem[:P * N * N * E // 8]), "little")
        return [(v >> (k * E)) & ((1 << E) - 1) for k in range(P * N * N)]
    if form == "cm":
        raw = model_load("rm", mem, E, P, 0)
        return [raw[c * N + r] for r in range(N) for c in range(N)]
    elems = [0] * (P * N * N)
    if form == "st":
        for i in range(N):
            seg = _bits_get(mem, i * stride, P * N * E)
            for sq in range(P):
                for j in range(N):
                    elems[sq * N * N + i * N + j] = (seg >> ((sq * N + j) * E)) & ((1 << E) - 1)
    else:
        for sq in range(P):
            for j in range(N):
                seg = _bits_get(mem, (sq * N + j) * stride, N * E)
                for i in range(N):
                    elems[sq * N * N + i * N + j] = (seg >> (i * E)) & ((1 << E) - 1)
    return elems


def model_store(form, mem, elems, E, P, stride):
    """Write `elems` into `mem` (bytearray) at base 0 the way mss.{rm,cm,st,tst} does.
    Later segments win on overlap because they are staged in ascending order."""
    if form == "rm":
        v = 0
        for k, e in enumerate(elems):
            v |= (e & ((1 << E) - 1)) << (k * E)
        nb = P * N * N * E // 8
        mem[:nb] = v.to_bytes(nb, "little")
        return
    if form == "cm":
        model_store("rm", mem, [elems[c * N + r] for r in range(N) for c in range(N)], E, P, 0)
        return
    if form == "st":
        for i in range(N):
            seg = 0
            for sq in range(P):
                for j in range(N):
                    seg |= elems[sq * N * N + i * N + j] << ((sq * N + j) * E)
            _bits_put(mem, i * stride, P * N * E, seg)
    else:
        for sq in range(P):
            for j in range(N):
                seg = 0
                for i in range(N):
                    seg |= elems[sq * N * N + i * N + j] << (i * E)
                _bits_put(mem, (sq * N + j) * stride, N * E, seg)


def packed_tile(pattern, E, P, salt=0):
    """P*N*N E-bit element values following the named pattern, then packed into 16 words."""
    n = P * N * N
    mask = (1 << E) - 1
    if pattern == "seq":
        el = [(i + 1 + salt) & mask for i in range(n)]
    elif pattern == "zero":
        el = [0] * n
    elif pattern == "ones":
        el = [mask] * n
    elif pattern == "neg":
        el = [(-(i + 1 + salt)) & mask for i in range(n)]
    else:
        el = [((i * 37 + salt * 11) ^ (0x9E3779B9 if i % 2 else 0)) & mask for i in range(n)]
    return tile_of_elems(el, E)


# ---------------------------------------------------------- generators ----
def readback_desc(c, gettyp_fields, dst):
    """Broadcast a descriptor (already in a10 via mgettyp/agettyp) into M[dst]."""
    c.set_type(dst, I32)
    c.imm("a2", I32)                      # rs2 = source dtype for mbcast
    c.after("mbcast.m.x", md=dst, rs1=10, rs2=12)
    return dst


def gen_acquire(rng):
    c = Case("ame.acquire")
    c.c["acquire"] = False
    # descriptor travels in X[rs1]; the framework samples a0..a7 only, so use
    # rs1=a1 (x11) for the descriptor and rd=a5 (x15) for the status.  (Earlier
    # revisions encoded rs1=0 while loading the descriptor into a0, so every
    # descriptor read as TRY from x0 -- a generator bug, caught by the 12-07 full run.)
    c.c["fields"] = {"rd": 15, "rs1": 11}
    s = Sampler(rng)
    mode = s.pick("acq_mode", ["ok", "reserved", "highbits", "allones", "ok", "ok"])
    if mode == "ok":
        desc = 0                              # TRY only: BOUNDED_WAIT may TIMEOUT (Y1)
        c.imm("a1", desc)
        c.exp_scalar("a5", 0x1)               # SUCCESS=1, STATUS=GRANTED(0)
        c.dims = {"descriptor": hx(desc), "mode": "TRY"}
    else:
        desc = {"reserved": s.pick("acq_res", [0x2, 0x3]),            # WAIT_MODE reserved
                "highbits": s.pick("acq_high", [0x40, 0x100, 0x8000]),  # RESERVED != 0
                "allones": 0xFFFFFFFF}[mode]
        c.imm("a1", desc)
        c.exp_scalar("a5", 0x8)               # BAD_DESC=0x04 -> rd=0x08
        c.dims = {"descriptor": hx(desc), "mode": mode}
        c.notes.append("BAD_DESC; ameown stays 0; MS unchanged")
    return c


def gen_release(rng):
    c = Case("ame.release")
    if Sampler(rng).pick("own", ["held", "none"]) == "held":
        c.c["expect"]["ameown"] = 0          # read-only CSR, readable unowned
        c.dims = {"ownership": "held"}
        c.notes.append("release while owner; ameown=0 afterwards (do not read amestatus after release)")
    else:
        c.c["acquire"] = False
        c.c["expect"]["ameown"] = 0
        c.dims = {"ownership": "none"}
        c.notes.append("release without ownership is a no-op (spec 5.3.2)")
    return c


def gen_settyp(rng, acc):
    insn = "asettyp" if acc else "msettyp"
    c = Case(insn)
    pool = list(range(NUM_ACC)) if acc else USR_M
    target = rng.choice(pool)
    other = rng.choice([x for x in pool if x != target])
    dname = Sampler(rng).pick("stdtype", ["i32", "u32", "f32"])
    dtype = DTYPE_NAME[dname]
    c.imm("a1", dtype)                        # rs1 of the target instruction
    if acc:
        src = rng.choice(USR_M)
        c.set_type(src, I32)
        c.prefill(src, tile("seq", src))
        c.set_acc_type(target, I32)           # must equal Md[src] for mmov.a.m
        c.set_acc_type(other, I32)
        c.before("mmov.a.m", acc=target, ms=src)
        c.before("mmov.a.m", acc=other, ms=src)
        c.c["fields"] = {"ad": target, "rs1": 11}
        c.after("agettyp", rd=10, ad=target)
        rb_t = readback_desc(c, None, RB_M)
        c.after("agettyp", rd=10, ad=other)
        rb_o = readback_desc(c, None, RB_M2)
        c.exp_m(rb_t, [dtype] * NELEM)
        c.exp_m(rb_o, [I32] * NELEM)
    else:
        c.set_type(other, I32)
        c.prefill(other, tile("seq", other))
        c.prefill(target, tile("neg", target))
        c.c["fields"] = {"md": target, "rs1": 11}
        c.after("mgettyp", rd=10, ms1=target)
        rb_t = readback_desc(c, None, RB_M)
        c.after("mgettyp", rd=10, ms1=other)
        rb_o = readback_desc(c, None, RB_M2)
        c.exp_m(rb_t, [dtype] * NELEM)
        c.exp_m(rb_o, [I32] * NELEM)
        c.exp_m(target, [0] * NELEM)           # raw-bit clear
        c.exp_m(other, tile("seq", other))     # non-target untouched
    c.exp_status(0)                            # supported descriptors never set UN
    c.dims = {"target": (f"acc{target}" if acc else f"m{target}"), "dtype": dname,
              "other": (f"acc{other}" if acc else f"m{other}")}
    return c


def gen_gettyp(rng, acc):
    insn = "agettyp" if acc else "mgettyp"
    c = Case(insn)
    pool = list(range(NUM_ACC)) if acc else USR_M
    target = rng.choice(pool)
    dname = Sampler(rng).pick("gtype", ["i32", "u32", "f32", "unset"])
    dtype = DTYPE_NAME.get(dname, 0)
    if dtype:
        (c.set_acc_type if acc else c.set_type)(target, dtype)
    c.c["fields"] = ({"rd": 10, "ad": target} if acc else {"rd": 10, "ms1": target})
    c.after("agettyp" if acc else "mgettyp", **({"rd": 10, "ad": target} if acc
                                                else {"rd": 10, "ms1": target}))
    rb = readback_desc(c, None, RB_M)
    c.exp_m(rb, [dtype] * NELEM)
    c.exp_status(0)
    c.dims = {"target": (f"acc{target}" if acc else f"m{target}"), "dtype": dname}
    c.notes.append("descriptor read back via mbcast (avoids scalar sampling pitfall)")
    return c


def gen_mem_packed(rng, insn, dname):
    """Typed memory op with a packed datatype (fp16 / bf16 / int8).
    Expectations come from the (E, P) model of spec 2.6 (model_load / model_store).
    Column-major is excluded: its packed layout was not probed on gem5."""
    kind = insn.split(".")[1]
    is_store = insn.startswith("mss")
    c = Case(insn)
    E, P = ELEM_OF[dname]
    m = rng.choice(USR_M)
    pat = Sampler(rng).pick("pattern_packed", PATTERNS)
    t = packed_tile(pat, E, P, m)
    c.dims = {"reg": f"m{m}", "data": pat, "dtype": dname, "E": E, "P": P}
    c.set_type(m, PACKED_DESC[dname])
    stride = None
    if kind in ("st", "tst"):
        stride = Sampler(rng).pick("stride_packed", STRIDES_PACKED_OK)
        c.dims["stride"] = stride
        c.imm("a1", stride)
    key = "ms1" if is_store else "md"
    c.c["fields"] = {key: m, "rs1": 10} | ({"rs2": 11} if stride is not None else {})

    nbytes = span_bytes(kind, E, P, stride or 0)
    nwords = max((nbytes + 3) // 4, NELEM)
    words_of = lambda b: [int.from_bytes(b[i:i + 4], "little") for i in range(0, len(b), 4)]
    if is_store:
        c.prefill(m, t)
        init = bytearray()
        for _ in range(nwords):
            init += SENTINEL_MEM.to_bytes(4, "little")
        image = bytearray(init)
        model_store(kind, image, elems_of_tile(t, E, P), E, P, stride or 0)
        out = c.buffer(words_of(init), "out")
        c.ptr("a0", out, 0)
        c.exp_buf(out, words_of(image))
    else:
        el = [rng.randrange(1 << E) for _ in range(P * N * N)]
        mem = bytearray(nbytes)
        model_store(kind, mem, el, E, P, stride or 0)        # a layout that round-trips
        src = c.buffer(words_of(mem))
        c.ptr("a0", src, 0)
        back = model_load(kind, mem, E, P, stride or 0)
        c.exp_m(m, tile_of_elems(back, E))
        c.notes.append("source built with model_store; expect = model_load of the same image")
    c.exp_status(0)
    return c


def gen_mem(rng, insn):
    kind = insn.split(".")[1]
    is_store = insn.startswith("mss")
    c = Case(insn)
    s = Sampler(rng)
    m = rng.choice(USR_M)
    pat = s.pick("pattern", PATTERNS)
    t = tile(pat, m)
    c.dims = {"reg": f"m{m}", "data": pat}

    dname = s.pick("dtype", MEM_DTYPES)
    c.dims["dtype"] = dname
    # 1r never reads Md (spec 6.48/6.128), so an unset descriptor is harmless there
    unsupported = dname == "unset" and kind != "1r"
    if dname != "unset":
        c.set_type(m, DTYPE_NAME[dname])

    stride = None
    if kind in ("st", "tst"):
        stride = s.pick("stride", STRIDES_OK + STRIDES_PROBE)
        c.dims["stride"] = stride
        if stride % 4:                        # Q1: measured OK on gem5 (docs/03), layout is byte-granular
            c.notes.append(f"non-word stride {stride}: byte-granular layout per spec 2.6 (docs/03 measured)")
        c.imm("a1", stride)

    key = "ms1" if is_store else "md"
    c.c["fields"] = {key: m, "rs1": 10} | ({"rs2": 11} if stride is not None else {})

    if unsupported:
        # Md[m] stays 0 (acquire initial state).  Typed loads/stores -> UN.
        c.outcome = "un"
        size = size_for(stride) if stride is not None else 8 * N
        sentinel = [0x0ABC0000 + m] * NELEM
        c.prefill(m, sentinel)
        mem = [SENTINEL_OUT] * size
        buf = c.buffer(mem)
        c.ptr("a0", buf, 0)
        c.exp_buf(buf, mem)
        c.exp_m(m, sentinel)
        c.exp_status(1)
        c.notes.append("Md unset (0) -> UN; neither register nor memory changes")
        return c

    if kind == "1r":
        if is_store:
            c.prefill(m, t)
            out = c.buffer([SENTINEL_MEM] * NELEM, "out")
            c.ptr("a0", out)
            c.exp_buf(out, t)
        else:
            src = tile(s.pick("pattern2", PATTERNS), m + 5)
            buf = c.buffer(src)
            c.ptr("a0", buf)
            c.exp_m(m, src)
        c.exp_status(0)
        return c

    if kind in ("rm", "cm"):
        image = t if kind == "rm" else transpose(t)
        if is_store:
            c.prefill(m, t)
            out = c.buffer([SENTINEL_MEM] * (NELEM + 4), "out")
            c.ptr("a0", out, 0)
            c.exp_buf(out, image + [SENTINEL_MEM] * 4)
        else:
            mem = [SENTINEL_MEM] * 2 + image + [SENTINEL_MEM] * 2
            buf = c.buffer(mem)
            c.ptr("a0", buf, 2)
            c.exp_m(m, t)
        c.exp_status(0)
        return c

    # strided
    if is_store:
        c.prefill(m, t)
        size = size_for(stride)
        out = c.buffer([SENTINEL_MEM] * size, "out")
        c.ptr("a0", out)
        c.exp_buf(out, st_image(t, stride, size) if kind == "st" else tst_image(t, stride, size))
        if stride == 0:
            c.notes.append("stride=0: all segments alias; last segment wins (Q4 measured)")
        elif stride < 16:
            c.notes.append(f"stride={stride}: segments overlap; later segment wins")
    else:
        src = strided_source(t, kind, stride)
        buf = c.buffer(src)
        c.ptr("a0", buf)
        c.exp_m(m, st_load_expect(src, stride) if kind == "st"
                else tst_load_expect(src, stride))
        if stride < 16:
            c.notes.append(f"stride={stride}: overlapping load reads the final image slice")
    c.exp_status(0)
    return c


def gen_zero(rng, acc):
    insn = "mzero.2d.acc" if acc else "mzero.2d.m"
    c = Case(insn)
    pool = list(range(NUM_ACC)) if acc else USR_M
    target = rng.choice(pool)
    dname = Sampler(rng).pick("zdtype", ["i32", "u32", "f32", "unset"])
    dtype = DTYPE_NAME.get(dname, 0)
    c.dims = {"target": (f"acc{target}" if acc else f"m{target}"), "dtype": dname}

    if acc:
        src = rng.choice(USR_M)
        c.set_type(src, I32)
        c.prefill(src, tile("seq", src))
        c.set_type(RB_M, I32)                 # read-back destination
        if dtype:
            # Fill acc as i32 first, then retype.  asettyp raw-clears the acc, so
            # the "old value" for non-i32 destinations is zero after the retype;
            # the meaningful assertion is then simply "all zero after mzero" plus
            # the descriptor read-back below.
            c.set_acc_type(target, I32)
            c.before("mmov.a.m", acc=target, ms=src)
            if dtype != I32:
                c.imm("a1", dtype)
                c.before("asettyp", ad=target, rs1=11)
        else:
            # Ad stays 0: nothing can legally fill this acc (mmov.a.m would UN),
            # so the initial state (zero) is the only defined baseline.
            pass
        c.c["fields"] = {"acc": target}
        if dtype:
            c.after("mmov.m.a", md=RB_M, acc=target)
            c.exp_m(RB_M, [0] * NELEM)
            c.exp_status(0)
        else:
            c.after("agettyp", rd=10, ad=target)
            rb = readback_desc(c, None, RB_M)
            c.exp_m(rb, [0] * NELEM)          # Ad still 0
            c.exp_status(1)
            c.outcome = "un"
            c.notes.append("Ad unset (0) -> UN; acc untouched (zero by initial state)")
    else:
        old = tile(rng.choice(["seq", "ones", "neg"]), target + 3)
        c.prefill(target, old)
        if dtype:
            c.set_type(target, dtype)
        c.c["fields"] = {"md": target}
        c.exp_m(target, [0] * NELEM if dtype else old)
        c.exp_status(0 if dtype else 1)
        if not dtype:
            c.outcome = "un"
            c.notes.append("Md unset (0) -> UN; destination unchanged")
    return c


def gen_mbcast(rng):
    c = Case("mbcast.m.x")
    m = rng.choice(USR_M)
    s = Sampler(rng)
    dname, sname = s.pick("bcast_pair", BCAST_PAIRS)
    dd = DTYPE_NAME.get(dname, 0)
    sd = DTYPE_NAME.get(sname, 0)
    # f32 destination canonicalises NaN on convert; keep scalars non-NaN there
    scalars = [v for v in SCALARS if not (dname == "f32" and (v & 0x7F800000) == 0x7F800000 and (v & 0x7FFFFF))]
    val = rng.choice(scalars or [1])
    c.dims = {"reg": f"m{m}", "dst": dname, "src": sname, "scalar": hx(val)}
    if dd:
        c.set_type(m, dd)
    sentinel = [0x5A5A0000 + m] * NELEM
    c.prefill(m, sentinel)
    c.imm("a0", val)
    c.imm("a1", sd)
    c.c["fields"] = {"md": m, "rs1": 10, "rs2": 11}
    if not (dd and sd):
        c.outcome = "un"
        c.exp_m(m, sentinel)
        c.exp_status(1)
        c.notes.append("src/dst descriptor unset (0) -> UN; destination unchanged")
        return c
    # convert(val as sname -> dname).  All measured supported on gem5 (Q2).
    if dname == sname or {dname, sname} == {"i32", "u32"}:
        exp = val & 0xFFFFFFFF
    elif dname == "f32" and sname in ("i32", "u32"):
        import struct
        x = val if sname == "i32" or val < (1 << 31) else val  # u32 path uses non-negative scalars only
        exp = struct.unpack("<I", struct.pack("<f", float(x)))[0]
    else:
        c.outcome = "probe"
        c.notes.append("unmeasured conversion")
        return c
    c.exp_m(m, [exp] * NELEM)
    c.exp_status(0)
    return c


GENS = {
    "ame.acquire": gen_acquire, "ame.release": gen_release,
    "msettyp": lambda r: gen_settyp(r, False), "asettyp": lambda r: gen_settyp(r, True),
    "mgettyp": lambda r: gen_gettyp(r, False), "agettyp": lambda r: gen_gettyp(r, True),
    **{i: (lambda r, i=i: gen_mem(r, i)) for i in
       ["mls.1r", "mls.cm", "mls.rm", "mls.st", "mls.tst",
        "mss.1r", "mss.cm", "mss.rm", "mss.st", "mss.tst"]},
    "mzero.2d.m": lambda r: gen_zero(r, False), "mzero.2d.acc": lambda r: gen_zero(r, True),
    "mbcast.m.x": gen_mbcast,
}


# ------------------------------------------------------------- driver ----
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--insn", action="append")
    ap.add_argument("--count", type=int, default=6)
    ap.add_argument("--packed", type=int, default=0,
                    help="extra packed-datatype (fp16/bf16/int8) cases per rm/st/tst instruction")
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--out", default="cases_gen")
    ap.add_argument("--validate", help="validate a directory of generated JSON")
    a = ap.parse_args()

    if a.validate:
        bad = 0
        for p in sorted(Path(a.validate).rglob("*.json")):
            if p.name in ("manifest.json", "probes.json"):
                continue
            try:
                c = json.loads(p.read_text(encoding="utf-8"))
                assert c["instruction"] in ALL_INSNS, "unknown instruction"
                assert not (set(c) - {"instruction", "fields", "acquire", "types", "tiles",
                                      "buffers", "csrs", "registers", "before", "after",
                                      "expect", "initial_status", "expect_trap"}), "stray key"
                has_exp = bool(c.get("expect"))
                has_trap = "expect_trap" in c
                assert has_exp != has_trap, "exactly one of expect / expect_trap"
            except Exception as e:      # noqa: BLE001
                bad += 1
                print(f"BAD {p.name}: {e}")
        print("validated" if not bad else f"{bad} bad files")
        return

    insns = a.insn or ALL_INSNS
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest, probes = [], []
    for insn in insns:
        for i in range(a.count):
            rng = random.Random(a.seed * 1_000_003 + i * 7919 + sum(map(ord, insn)))
            c = GENS[insn](rng)
            entry = {"insn": insn, "index": i, "outcome": c.outcome, "family": "base",
                     "dims": c.dims, "notes": c.notes}
            if c.outcome == "probe":
                probes.append(entry)
                continue
            case = c.finish()
            name = f"{insn}_{i:02d}_{c.outcome}.json"
            (out / name).write_text(json.dumps(case, indent=1), encoding="utf-8")
            entry["file"] = name
            manifest.append(entry)
        # extra packed-datatype cases (fp16 / bf16 / int8) for the row-major / strided forms
        if a.packed and insn in ("mls.rm", "mls.st", "mls.tst", "mss.rm", "mss.st", "mss.tst"):
            for i in range(a.packed):
                rng = random.Random(a.seed * 7_777 + i * 104_729 + sum(map(ord, insn)) + 1)
                dname = PACKED_MEM_DTYPES[i % len(PACKED_MEM_DTYPES)]
                c = gen_mem_packed(rng, insn, dname)
                entry = {"insn": insn, "index": i, "outcome": c.outcome, "family": "packed",
                         "dims": c.dims, "notes": c.notes}
                case = c.finish()
                name = f"{insn}_packed{i:02d}_{dname}.json"
                (out / name).write_text(json.dumps(case, indent=1), encoding="utf-8")
                entry["file"] = name
                manifest.append(entry)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (out / "probes.json").write_text(json.dumps(probes, indent=1), encoding="utf-8")

    by = Counter((e["insn"], e["outcome"]) for e in manifest)
    packed_by = Counter(e["insn"] for e in manifest if e["family"] == "packed")
    print(f"wrote {len(manifest)} cases, {len(probes)} probe points -> {out}")
    for insn in insns:
        row = {o: by[(insn, o)] for o in ("ok", "un", "trap") if by[(insn, o)]}
        pr = sum(1 for e in probes if e["insn"] == insn)
        pk = f"  packed={packed_by[insn]}" if packed_by[insn] else ""
        print(f"  {insn:14s} {row}  probes={pr}{pk}")


if __name__ == "__main__":
    main()
