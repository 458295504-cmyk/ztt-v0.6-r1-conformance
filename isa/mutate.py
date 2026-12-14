"""Mutation-based probes for the R1 instruction set (Ztt v0.6 on gem5).

Method (adapted from MutaKernel_v2's operator / prior / verdict structure):

  seed JSON  --(operator @ site)-->  mutant JSON
                   |
                   +-- prior = "equiv"     (a): spec proves the result is unchanged.
                   |       verdict: mutant PASS **and** actual_mut == actual_seed
                   |       (does not rely on the seed's expect being right)
                   +-- prior = "semantic"  (b): result changes by a spec formula.
                   |       verdict: mutant PASS against transform(expect_seed)
                   +-- prior = "illegal"   (c): trap or amestatus.UN is required.
                   |       verdict: mutant PASS against expect_trap / UN expect
                   +-- prior = "probe"     (?): spec silent / unmeasured.
                           verdict: record ACTUAL only

  Verdict mapping (MutaKernel three-way):
     PASS          guest printed "PASS case"
     FAIL          guest printed FAIL ... (value / trap mismatch)
     INCONCLUSIVE  UNRESOLVED, gem5 panic/timeout, build error, seed not PASS

Nothing here edits gen_variant.py or the framework: mutants are plain case
JSON and semantic expectations are derived by pure functions from the seed.

Usage (server, after `source ~/.ame_test_env.sh`, from the isa/ directory):
  python3 mutate.py --seeds cases_r1 --out /tmp/cases_mut
  python3 mutate.py --seeds cases_r1 --out /tmp/cases_mut --prior equiv
  python3 mutate.py --seeds cases_r1 --out /tmp/cases_mut --op LD-4,BC-4
  python3 mutate.py --run /tmp/cases_mut --results /tmp/mut_res [--jobs 1]
  python3 mutate.py --judge /tmp/cases_mut /tmp/mut_res
"""

import argparse
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gen_variant import N, NELEM, transpose          # noqa: E402

I32, U32, F32 = 0x40000020, 0x00000020, 0x20300120
FP16, BF16, I8 = 0x14300110, 0x20300110, 0x40000008
DESC = {"i32": I32, "u32": U32, "f32": F32, "fp16": FP16, "bf16": BF16, "i8": I8}
NAME = {v: k for k, v in DESC.items()}
SENTINEL_MEM = 0x3E7
ELEM = {"i32": (32, 1), "u32": (32, 1), "f32": (32, 1),
        "fp16": (16, 2), "bf16": (16, 2), "i8": (8, 4)}


def hx(v):
    return f"0x{v & 0xFFFFFFFF:08x}"


X_TO_A = {10: "a0", 11: "a1", 12: "a2", 13: "a3", 14: "a4", 15: "a5", 16: "a6", 17: "a7"}


def w32(v):
    return int(v, 0) & 0xFFFFFFFF if isinstance(v, str) else int(v) & 0xFFFFFFFF


# ================================================================ sites ====
class Site:
    def __init__(self, op, path, value, **info):
        self.op, self.path, self.value, self.info = op, path, value, info

    def describe(self):
        return f"{self.op}@{'.'.join(map(str, self.path))}={self.value!r} {self.info}"


def tkey(case):
    """Key of the M register the target instruction names ('m<k>'); None for Acc targets."""
    f = case["fields"]
    if "md" in f:
        return f"m{f['md']}"
    if "ms1" in f:
        return f"m{f['ms1']}"
    return None


def akey(case):
    """Key of the Acc register the target names ('acc<k>') or None."""
    f = case["fields"]
    return f"acc{f['ad']}" if "ad" in f else (f"acc{f['acc']}" if "acc" in f else None)


def kind(case):
    return case["instruction"].split(".")[1]


def desc_value(v):
    """Normalise a types value: 'i32' name or '0x...' / int descriptor -> int."""
    if isinstance(v, str) and v in DESC:
        return DESC[v]
    return w32(v)


def dtype_of(case, key):
    if key is None:
        return None
    return NAME.get(desc_value(case.get("types", {}).get(key, "0x0")))


def imm(case, reg):
    v = case.get("registers", {}).get(reg)
    return None if isinstance(v, dict) else v


def base_buffer(case):
    """Name of the buffer the target's rs1 points at (loads: source, stores: dest)."""
    r = case.get("registers", {}).get("a0")
    if isinstance(r, dict):
        return r["buffer"]
    bufs = list(case.get("buffers", {}))
    return bufs[0] if bufs else None


def base_offset(case):
    """Byte offset of the target's base address inside its buffer."""
    r = case.get("registers", {}).get("a0")
    return r.get("word", 0) * 4 if isinstance(r, dict) else 0


def old_bits(case, key):
    """Raw bits of M[key] before the target: the tiles prefill, else zero (acquire initial state)."""
    t = case.get("tiles", {}).get(key)
    return [w32(w) for w in t] if t else [0] * NELEM


def strip_after(case):
    """Memory/illegal mutants only assert the target's own effects.  Drop `after` helpers and
    the expectations they produced (scalar read-backs, the M registers they write, and the
    buffers their stores write)."""
    after = case.pop("after", None)
    if not after:
        return case
    exp = case.get("expect", {})
    regs = case.get("registers", {})
    written = set()
    for helper in after:
        name, f = helper[0], helper[1]
        for key in ("md", "rd"):
            if key in f and name.startswith(("mbcast", "mmov", "mgettyp", "agettyp")):
                if key == "md":
                    written.add(f"m{f['md']}")
                elif f[key] <= 17:          # x10..x17 -> a0..a7
                    written.add(X_TO_A.get(f[key], ""))
        if name.startswith("mss"):         # a store helper writes the buffer its rs1 points at
            r = regs.get(f"a{f['rs1'] - 10}") if f.get("rs1", 0) >= 10 else None
            if isinstance(r, dict):
                written.add(r["buffer"])
    for k in list(exp):
        if k in written:
            del exp[k]
    return case


CSRS_LIKE = {"amestatus", "ameown", "amefflags", "amexsat", "amestype", "amenlen", "ameudsz"}


def set_type(case, key, name):
    """Framework TYPES whitelist only knows i32/u32/f32; emit numeric descriptors otherwise."""
    v = name if name in ("i32", "u32", "f32") else hx(DESC[name])
    case.setdefault("types", {})[key] = v


# ==================================================== spec 2.6 memory model
def _mem_bytes(words):
    m = bytearray()
    for w in words:
        m += w32(w).to_bytes(4, "little")
    return m


def _bytes_words(mem):
    return [hx(int.from_bytes(mem[i:i + 4], "little")) for i in range(0, len(mem) - 3, 4)]


def _get_bits(mem, off, nbits):
    nb = (nbits + 7) // 8
    ch = mem[off: off + nb]
    if len(ch) < nb:
        ch = ch + bytes(nb - len(ch))
    return int.from_bytes(ch, "little") & ((1 << nbits) - 1)


def _put_bits(mem, off, nbits, val):
    nb = (nbits + 7) // 8
    ch = (val & ((1 << nbits) - 1)).to_bytes(nb, "little")
    for i in range(nb):
        if off + i < len(mem):
            mem[off + i] = ch[i]


def elems_of_words(words, E, P):
    val = int.from_bytes(_mem_bytes(words), "little")
    return [(val >> (k * E)) & ((1 << E) - 1) for k in range(P * N * N)]


def words_of_elems(elems, E):
    val = 0
    for k, e in enumerate(elems):
        val |= e << (k * E)
    return [hx((val >> (32 * w)) & 0xFFFFFFFF) for w in range((len(elems) * E + 31) // 32)]


def load_form(form, mem, E, P, stride):
    elems = [0] * (P * N * N)
    if form in ("rm", "1r"):
        v = int.from_bytes(bytes(mem[:P * N * N * E // 8]), "little")
        return [(v >> (k * E)) & ((1 << E) - 1) for k in range(P * N * N)]
    if form == "cm":
        if P != 1:
            raise ValueError("packed column-major model not implemented")
        raw = load_form("rm", mem, E, P, 0)
        return transpose(raw)
    if form == "st":
        for i in range(N):
            seg = _get_bits(mem, i * stride, P * N * E)
            for sq in range(P):
                for j in range(N):
                    elems[sq * N * N + i * N + j] = (seg >> ((sq * N + j) * E)) & ((1 << E) - 1)
    else:  # tst
        for sq in range(P):
            for j in range(N):
                seg = _get_bits(mem, (sq * N + j) * stride, N * E)
                for i in range(N):
                    elems[sq * N * N + i * N + j] = (seg >> (i * E)) & ((1 << E) - 1)
    return elems


def store_form(form, mem, elems, E, P, stride):
    if form in ("rm", "1r"):
        v = 0
        for k, e in enumerate(elems):
            v |= e << (k * E)
        nb = P * N * N * E // 8
        mem[:nb] = v.to_bytes(nb, "little")
        return
    if form == "cm":
        if P != 1:
            raise ValueError("packed column-major model not implemented")
        elems = transpose(list(elems))
        store_form("rm", mem, elems, E, P, stride)
        return
    if form == "st":
        for i in range(N):
            seg = 0
            for sq in range(P):
                for j in range(N):
                    seg |= elems[sq * N * N + i * N + j] << ((sq * N + j) * E)
            _put_bits(mem, i * stride, P * N * E, seg)
    else:
        for sq in range(P):
            for j in range(N):
                seg = 0
                for i in range(N):
                    seg |= elems[sq * N * N + i * N + j] << (i * E)
                _put_bits(mem, (sq * N + j) * stride, N * E, seg)


def span_bytes(form, E, P, stride):
    """Bytes touched by the transfer (last segment end)."""
    if form in ("rm", "1r", "cm"):
        return P * N * N * E // 8
    if form == "st":
        return (N - 1) * stride + (P * N * E + 7) // 8
    return (P * N - 1) * stride + (N * E + 7) // 8


def grow_words(words, nbytes):
    """Zero-extend a word list to at least nbytes (4-byte aligned)."""
    need = (nbytes + 3) // 4
    return list(words) + [hx(0)] * max(0, need - len(words))


# ============================================================ operators ====
# Each operator returns a list of Site.  APPLY[opid](case, site) -> (case, prior, note)
# or (None, "skip", reason) when the mutant cannot be built soundly.
OPS = {}
APPLY = {}


def op(opid, prior):
    def deco(fn):
        OPS[opid] = (prior, fn)
        return fn
    return deco


def apply(opid):
    def deco(fn):
        APPLY[opid] = fn
        return fn
    return deco


def _sign_swap_sites(case, prefixes, opid):
    if not case["instruction"].startswith(prefixes):
        return []
    k = tkey(case)
    if k is None or dtype_of(case, k) not in ("i32", "u32"):
        return []
    return [Site(opid, ("types", k), case["types"][k], alt="u32" if dtype_of(case, k) == "i32" else "i32")]


# ---- OWN ------------------------------------------------------------------
@op("OWN-10", "equiv")
def _(case):
    if case["instruction"] != "ame.acquire":
        return []
    rd = case["fields"]["rd"]
    # only rd in a0..a7 (x10..x17) can be sampled by the framework
    return [Site("OWN-10", ("fields", "rd"), rd, alt=a)
            for a in (10, 11, 12, 13, 14, 15, 16, 17) if a != rd]


@apply("OWN-10")
def _(case, site):
    old, new = case["fields"]["rd"], site.info["alt"]
    case["fields"]["rd"] = new
    exp = case.get("expect", {})
    ko, kn = X_TO_A.get(old), X_TO_A.get(new)
    if ko and kn and ko in exp:
        exp[kn] = exp.pop(ko)
    return case, "equiv", f"rd x{old}->x{new}; write-back must follow"


@op("OWN-5", "equiv")
def _(case):
    """Second acquire while owner: GRANTED and no state change (spec 5.3.1)."""
    if case["instruction"] not in ("mgettyp", "msettyp", "mzero.2d.m", "mbcast.m.x"):
        return []
    return [Site("OWN-5", ("before",), None)]


@apply("OWN-5")
def _(case, site):
    case.setdefault("before", []).append(["ame.acquire", {"rd": 7, "rs1": 0}])
    return case, "equiv", "re-acquire inserted before target; all expectations unchanged"


# ---- REL: ame.release (no operand fields -> helper-instruction mutants) ----
@op("REL-1", "equiv")
def _(case):
    """Second release before the target.  Owned seed: release then no-op release.
    No-own seed: no-op twice.  Final ameown identical (spec 5.3.2: release while
    not owning is a no-op that keeps MS, and release clears ameown)."""
    if case["instruction"] != "ame.release":
        return []
    return [Site("REL-1", ("before",), None)]


@apply("REL-1")
def _(case, site):
    case.setdefault("before", []).append(["ame.release", {}])
    # NB: do NOT add expect amestatus here.  The framework samples expect CSRs
    # *after* the target, and after a release ameown.OWNED=0, so per spec 5.2
    # every access to a writable AME context CSR (amestatus is one, 3.2.7)
    # traps.  ameown is a capability read and stays legal.
    return case, "equiv", "extra release before target; final ameown unchanged (spec 5.3.2)"


@op("REL-2", "equiv")
def _(case):
    """release does not read or write M state: dirty m8 via msettyp (owned, so the
    helper itself is well-defined) and assert the release outcome is unchanged."""
    if case["instruction"] != "ame.release" or case.get("acquire", True) is not True:
        return []          # unowned seed: msettyp before target would trap, not equiv
    return [Site("REL-2", ("before",), None)]


@apply("REL-2")
def _(case, site):
    case.setdefault("registers", {})["a6"] = hx(I32)     # descriptor for rs1=x16
    case.setdefault("before", []).append(["msettyp", {"md": 8, "rs1": 16}])
    # expect amestatus is illegal after the target (see REL-1 note, spec 5.2)
    return case, "equiv", "m8 descriptor dirtied (i32) before release; ownership outcome unchanged"


# ---- TYP ------------------------------------------------------------------
@op("TYP-2", "semantic")
def _(case):
    if case["instruction"] not in ("msettyp", "asettyp"):
        return []
    if case.get("after"):
        return []          # read-back helpers re-use a1 as mbcast source type; not a clean site
    return [Site("TYP-2", ("registers", "a1"), case["registers"]["a1"], alt=a)
            for a in ("i32", "u32", "f32", "fp16", "bf16")]


@apply("TYP-2")
def _(case, site):
    alt = site.info["alt"]
    case["registers"]["a1"] = hx(DESC[alt])
    return case, "semantic", f"descriptor -> {alt}; raw bits of the target cleared (type-independent)"


@op("TYP-4", "illegal")
def _(case):
    if case["instruction"] not in ("msettyp", "asettyp"):
        return []
    return [Site("TYP-4", ("registers", "a1"), case["registers"]["a1"]),
            Site("TYP-4", ("registers", "a1"), case["registers"]["a1"], alt="garbage")]


@apply("TYP-4")
def _(case, site):
    case["registers"]["a1"] = hx(0xFFFFFFFF if site.info.get("alt") == "garbage" else 0)
    case["expect"]["amestatus"] = 1
    strip_after(case)
    # The target register keeps its raw bits; msettyp must not clear them (spec 6.1.3).
    k = tkey(case)
    if k:
        case["expect"][k] = [hx(v) for v in old_bits(case, k)]
    return case, "illegal", "unsupported descriptor -> UN=1, M raw bits unchanged"


@op("TYP-7", "semantic")
def _(case):
    if case["instruction"] != "mgettyp":
        return []
    k = tkey(case)
    return [Site("TYP-7", ("types", k), case["types"][k])] if k in case.get("types") else []


@apply("TYP-7")
def _(case, site):
    del case["types"][site.path[-1]]
    case["expect"]["a0"] = "0x0"
    return case, "semantic", "descriptor 0 reads back as 0; UN stays 0"


@op("TYP-8", "illegal")
def _(case):
    if case["instruction"] not in ("agettyp", "asettyp", "mzero.2d.acc", "mmov.a.m", "mmov.m.a"):
        return []
    key = "ad" if "ad" in case["fields"] else ("acc" if "acc" in case["fields"] else None)
    if key is None:
        return []
    return [Site("TYP-8", ("fields", key), case["fields"][key], alt=a) for a in (4, 31)]


@apply("TYP-8")
def _(case, site):
    case["fields"][site.path[-1]] = site.info["alt"]
    case.pop("expect", None)
    case.pop("initial_status", None)
    case["expect_trap"] = 2
    return case, "illegal", "Acc index >= 4 -> illegal instruction"


# ---- LD / ST: dtype sign swap (equiv) -------------------------------------
@op("LD-4", "equiv")
def _(case):
    return _sign_swap_sites(case, ("mls.",), "LD-4")


@op("ST-3", "equiv")
def _(case):
    return _sign_swap_sites(case, ("mss.",), "ST-3")


@apply("LD-4")
@apply("ST-3")
def _(case, site):
    k = site.path[-1]
    old = dtype_of(case, k)
    set_type(case, k, site.info["alt"])
    return case, "equiv", f"{k} {old}->{site.info['alt']}: every transferred bit identical"


# ---- LD / ST: packed dtypes (semantic; image rebuilt by spec 2.6) ---------
def _packed_sites(case, prefixes, opid):
    if not case["instruction"].startswith(prefixes) or kind(case) in ("1r", "cm"):
        return []          # packed column-major model is not implemented (see load_form)
        return []
    if imm(case, "a1") is None and kind(case) in ("st", "tst"):
        return []
    k = tkey(case)
    if k is None or dtype_of(case, k) != "i32":
        return []
    return [Site(opid, ("types", k), case["types"][k], alt=t) for t in ("fp16", "bf16", "i8")]


@op("LD-P", "semantic")
def _(case):
    return _packed_sites(case, ("mls.",), "LD-P")


@op("ST-P", "semantic")
def _(case):
    return _packed_sites(case, ("mss.",), "ST-P")


# ---- LD / ST: shared helpers ----------------------------------------------
class Mem:
    """Memory buffer of the target instruction with base-offset aware access."""
    def __init__(self, case):
        self.case = case
        self.name = base_buffer(case)
        self.off = base_offset(case)
        self.words = list(case["buffers"][self.name])
        self.fill = w32(self.words[0]) if self.words else 0x3E7

    def bytes_from_base(self, nbytes=None):
        """Bytes starting at the base address (padded with the buffer's fill word to nbytes)."""
        b = bytearray(_mem_bytes(self.words)[self.off:])
        if nbytes is not None and len(b) < nbytes:
            pad = self.fill.to_bytes(4, "little")
            b += (pad * ((nbytes - len(b)) // 4 + 1))[: nbytes - len(b)]
        return b

    def image(self, data):
        """Full buffer after writing `data` at base: original bytes before base and beyond
        the written range are kept; the buffer grows with the fill word if needed."""
        nwords = max(len(self.words), (self.off + len(data) + 3) // 4)
        init = bytearray()
        for i in range(nwords):
            init += (w32(self.words[i]) if i < len(self.words) else self.fill).to_bytes(4, "little")
        out = bytearray(init)
        out[self.off:self.off + len(data)] = data
        return init, out


def _mem_site_ok(case):
    """Memory mutants need the target to address a buffer; skip if a0 is an immediate."""
    return isinstance(case.get("registers", {}).get("a0"), dict) or not case.get("registers", {}).get("a0")


@apply("LD-P")
def _(case, site):
    alt = site.info["alt"]
    E, P = ELEM[alt]
    k = site.path[-1]
    form = kind(case)
    stride = w32(imm(case, "a1")) if form in ("st", "tst") else 0
    m = Mem(case)
    data = m.bytes_from_base(span_bytes(form, E, P, stride))
    full = _mem_bytes(m.words)
    full[m.off:m.off + len(data)] = data
    while len(full) < m.off + len(data):
        full += bytes(4)
    full += bytes((-len(full)) % 4)
    case["buffers"][m.name] = _bytes_words(full)
    set_type(case, k, alt)
    case["expect"][k] = words_of_elems(load_form(form, data, E, P, stride), E)
    if m.name in case["expect"]:
        case["expect"][m.name] = case["buffers"][m.name]      # loads never modify memory
    strip_after(case)
    return case, "semantic", f"{k} -> {alt}; expect rebuilt with E={E} P={P}"


@apply("ST-P")
def _(case, site):
    alt = site.info["alt"]
    E, P = ELEM[alt]
    k = site.path[-1]
    form = kind(case)
    stride = w32(imm(case, "a1")) if form in ("st", "tst") else 0
    m = Mem(case)
    data = m.bytes_from_base(span_bytes(form, E, P, stride))
    store_form(form, data, elems_of_words(case["tiles"][k], E, P), E, P, stride)
    set_type(case, k, alt)
    init, full = m.image(bytes(data))
    case["buffers"][m.name] = _bytes_words(init)
    case["expect"][m.name] = _bytes_words(full)
    strip_after(case)
    return case, "semantic", f"{k} -> {alt}; memory image rebuilt with E={E} P={P}"


# ---- LD / ST: stride (semantic) ------------------------------------------
def _stride_sites(case, prefixes, opid):
    if not case["instruction"].startswith(prefixes) or kind(case) not in ("st", "tst"):
        return []
    cur = imm(case, "a1")
    if cur is None:
        return []
    return [Site(opid, ("registers", "a1"), cur, alt=s)
            for s in (0, 4, 8, 16, 24, 40, 64) if s != w32(cur)]


@op("LD-6", "semantic")
def _(case):
    return _stride_sites(case, ("mls.",), "LD-6")


@op("ST-5", "semantic")
def _(case):
    return _stride_sites(case, ("mss.",), "ST-5")


@apply("LD-6")
def _(case, site):
    stride = site.info["alt"]
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    m = Mem(case)
    need = span_bytes(kind(case), E, P, stride)
    old = m.bytes_from_base()
    if len(old) < need:
        data = bytes(old) + bytes((i & 0xFF) for i in range(need - len(old)))
        note = f"stride -> {stride}; src extended with unique byte labels"
    else:
        data = bytes(old[:need])
        note = f"stride -> {stride}; expect recomputed from unchanged memory"
    full = _mem_bytes(m.words)
    full[m.off:m.off + len(data)] = data
    full += bytes((-len(full)) % 4)
    case["buffers"][m.name] = _bytes_words(full)
    case["registers"]["a1"] = stride
    case["expect"][tkey(case)] = words_of_elems(load_form(kind(case), data, E, P, stride), E)
    if m.name in case["expect"]:
        case["expect"][m.name] = case["buffers"][m.name]
    strip_after(case)
    return case, "semantic", note


@apply("ST-5")
def _(case, site):
    stride = site.info["alt"]
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    m = Mem(case)
    data = m.bytes_from_base(span_bytes(kind(case), E, P, stride))
    store_form(kind(case), data, elems_of_words(case["tiles"][tkey(case)], E, P), E, P, stride)
    init, full = m.image(bytes(data))
    case["registers"]["a1"] = stride
    case["buffers"][m.name] = _bytes_words(init)
    case["expect"][m.name] = _bytes_words(full)
    strip_after(case)
    return case, "semantic", f"stride -> {stride}; image rebuilt (later segment wins)"


# ---- LD / ST: form swap (semantic) ---------------------------------------
def _swap(ins, a, b):
    return b if ins == a else a


@op("LD-12", "semantic")
def _(case):
    return [Site("LD-12", ("instruction",), case["instruction"])] if case["instruction"] in ("mls.rm", "mls.cm") else []


@apply("LD-12")
def _(case, site):
    case["instruction"] = _swap(case["instruction"], "mls.rm", "mls.cm")
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    m = Mem(case)
    data = m.bytes_from_base(span_bytes("rm", E, P, 0))
    case["expect"][tkey(case)] = words_of_elems(load_form(kind(case), data, E, P, 0), E)
    strip_after(case)
    return case, "semantic", "rm<->cm on the same image: expect is the transpose"


@op("LD-13", "semantic")
def _(case):
    return [Site("LD-13", ("instruction",), case["instruction"])] if case["instruction"] in ("mls.st", "mls.tst") else []


@apply("LD-13")
def _(case, site):
    case["instruction"] = _swap(case["instruction"], "mls.st", "mls.tst")
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    m = Mem(case)
    stride = w32(imm(case, "a1"))
    data = m.bytes_from_base(span_bytes(kind(case), E, P, stride))
    case["expect"][tkey(case)] = words_of_elems(load_form(kind(case), data, E, P, stride), E)
    strip_after(case)
    return case, "semantic", "st<->tst on the same image: expect recomputed"


@op("ST-8", "semantic")
def _(case):
    return [Site("ST-8", ("instruction",), case["instruction"])] if case["instruction"] in ("mss.st", "mss.tst") else []


@apply("ST-8")
def _(case, site):
    case["instruction"] = _swap(case["instruction"], "mss.st", "mss.tst")
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    m = Mem(case)
    stride = w32(imm(case, "a1"))
    data = m.bytes_from_base(span_bytes(kind(case), E, P, stride))
    store_form(kind(case), data, elems_of_words(case["tiles"][tkey(case)], E, P), E, P, stride)
    init, full = m.image(bytes(data))
    case["buffers"][m.name] = _bytes_words(init)
    case["expect"][m.name] = _bytes_words(full)
    strip_after(case)
    return case, "semantic", "st<->tst: memory image rebuilt"


@op("ST-9", "semantic")
def _(case):
    return [Site("ST-9", ("instruction",), case["instruction"])] if case["instruction"] in ("mss.rm", "mss.cm") else []


@apply("ST-9")
def _(case, site):
    case["instruction"] = _swap(case["instruction"], "mss.rm", "mss.cm")
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    m = Mem(case)
    data = m.bytes_from_base(span_bytes("rm", E, P, 0))
    store_form(kind(case), data, elems_of_words(case["tiles"][tkey(case)], E, P), E, P, 0)
    init, full = m.image(bytes(data))
    case["buffers"][m.name] = _bytes_words(init)
    case["expect"][m.name] = _bytes_words(full)
    strip_after(case)
    return case, "semantic", "rm<->cm: memory image is the transpose"


# ---- LD / ST: 1r <-> rm (equiv) ------------------------------------------
def _unit_dtype(case):
    return dtype_of(case, tkey(case)) in ("i32", "u32", "f32")


@op("LD-14", "equiv")
def _(case):
    return [Site("LD-14", ("instruction",), "mls.1r")] if case["instruction"] == "mls.1r" else []


@apply("LD-14")
def _(case, site):
    case["instruction"] = "mls.rm"
    if not _unit_dtype(case):
        set_type(case, tkey(case), "i32")     # mls.1r ignores Md; mls.rm needs E=UDS
    return case, "equiv", "mls.1r -> mls.rm with unit datatype: identical (spec 2.6.1)"


@op("ST-10", "equiv")
def _(case):
    return [Site("ST-10", ("instruction",), "mss.1r")] if case["instruction"] == "mss.1r" else []


@apply("ST-10")
def _(case, site):
    case["instruction"] = "mss.rm"
    if not _unit_dtype(case):
        set_type(case, tkey(case), "i32")
    return case, "equiv", "mss.1r -> mss.rm with unit datatype: identical (spec 2.6.1)"


@op("LD-5", "illegal")
def _(case):
    """Typed load with descriptor 0 -> UN (spec 2.6.3); mls.1r is exempt."""
    if not case["instruction"].startswith("mls.") or kind(case) == "1r":
        return []
    k = tkey(case)
    return [Site("LD-5", ("types", k), case["types"][k])] if k in case.get("types") else []


@apply("LD-5")
def _(case, site):
    k = site.path[-1]
    del case["types"][k]
    case["expect"]["amestatus"] = 1
    strip_after(case)
    case["expect"][k] = [hx(v) for v in old_bits(case, k)]   # destination raw bits unchanged
    return case, "illegal", "Md=0 -> UN=1, M group and memory unmodified"


@op("ST-4", "illegal")
def _(case):
    if not case["instruction"].startswith("mss.") or kind(case) == "1r":
        return []
    k = tkey(case)
    return [Site("ST-4", ("types", k), case["types"][k])] if k in case.get("types") else []


@apply("ST-4")
def _(case, site):
    k = site.path[-1]
    del case["types"][k]
    case["expect"]["amestatus"] = 1
    strip_after(case)
    buf = base_buffer(case)
    case["expect"][buf] = [hx(w32(w)) for w in case["buffers"][buf]]   # memory untouched
    case["expect"][k] = [hx(v) for v in old_bits(case, k)]              # source untouched
    return case, "illegal", "Md=0 -> UN=1, memory and source unmodified"


# ---- LD / ST: data pattern (semantic) ------------------------------------
PATTERNS = {
    "zero": lambda i, n: 0,
    "ones": lambda i, n: 0xFFFFFFFF,
    "neg": lambda i, n: (-(i + 1)) & 0xFFFFFFFF,
    "mixed": lambda i, n: ((i * 37) ^ (0x9E3779B9 if i % 2 else 0)) & 0xFFFFFFFF,
    "alt": lambda i, n: (0xA5A5A5A5 if i % 2 else 0x5A5A5A5A),
}


@op("LD-15", "semantic")
def _(case):
    if not case["instruction"].startswith("mls.") or base_buffer(case) is None:
        return []
    return [Site("LD-15", ("buffers", base_buffer(case)), None, alt=p) for p in PATTERNS]


@apply("LD-15")
def _(case, site):
    p = site.info["alt"]
    m = Mem(case)
    form = kind(case)
    E, P = ELEM[dtype_of(case, tkey(case)) or "i32"]
    stride = w32(imm(case, "a1")) if form in ("st", "tst") else 0
    need = span_bytes(form, E, P, stride)
    nwords = max(len(m.words), (m.off + need + 3) // 4)
    words = [hx(PATTERNS[p](i, nwords)) for i in range(nwords)]
    case["buffers"][m.name] = words
    data = _mem_bytes(words)[m.off:m.off + need]
    case["expect"][tkey(case)] = words_of_elems(load_form(form, data, E, P, stride), E)
    if m.name in case["expect"]:
        case["expect"][m.name] = words
    strip_after(case)
    return case, "semantic", f"src pattern -> {p}"


@op("ST-12", "semantic")
def _(case):
    if not case["instruction"].startswith("mss.") or base_buffer(case) is None:
        return []
    k = tkey(case)
    return [Site("ST-12", ("tiles", k), case["tiles"][k], alt=p) for p in PATTERNS] if k in case.get("tiles", {}) else []


@apply("ST-12")
def _(case, site):
    p = site.info["alt"]
    k = tkey(case)
    case["tiles"][k] = [hx(PATTERNS[p](i, NELEM)) for i in range(NELEM)]
    E, P = ELEM[dtype_of(case, k) or "i32"]
    m = Mem(case)
    form = kind(case)
    stride = w32(imm(case, "a1")) if form in ("st", "tst") else 0
    data = m.bytes_from_base(span_bytes(form, E, P, stride))
    store_form(form, data, elems_of_words(case["tiles"][k], E, P), E, P, stride)
    init, full = m.image(bytes(data))
    case["buffers"][m.name] = _bytes_words(init)
    case["expect"][m.name] = _bytes_words(full)
    strip_after(case)
    return case, "semantic", f"tile pattern -> {p}"


# ---- ZR -------------------------------------------------------------------
@op("ZR-1", "equiv")
def _(case):
    if not case["instruction"].startswith("mzero"):
        return []
    # Only the register the target names: for mzero.2d.m that is Md[md]; the Acc
    # variant is excluded because Ad support for fp16/bf16 is a separate question.
    if case["instruction"] != "mzero.2d.m":
        return []
    k = tkey(case)
    if k is None or dtype_of(case, k) not in ("i32", "u32", "f32"):
        return []
    return [Site("ZR-1", ("types", k), case["types"][k], alt=t)
            for t in ("i32", "u32", "f32", "fp16", "bf16") if t != dtype_of(case, k)]


@apply("ZR-1")
def _(case, site):
    k = site.path[-1]
    old = dtype_of(case, k)
    set_type(case, k, site.info["alt"])
    return case, "equiv", f"{k} {old}->{site.info['alt']}: zero of every type is all-zero bits"


@op("ZR-3", "illegal")
def _(case):
    if not case["instruction"].startswith("mzero"):
        return []
    k = "acc" + str(case["fields"]["acc"]) if "acc" in case["fields"] else tkey(case)
    kk = tkey(case) if k.startswith("m") else None
    if kk is None or kk not in case.get("types"):
        return []
    return [Site("ZR-3", ("types", kk), case["types"][kk])]


@apply("ZR-3")
def _(case, site):
    k = site.path[-1]
    del case["types"][k]
    case["expect"]["amestatus"] = 1
    strip_after(case)
    case["expect"][k] = [hx(v) for v in old_bits(case, k)]
    return case, "illegal", "Md=0 -> UN=1, destination unchanged"


# ---- BC -------------------------------------------------------------------
@op("BC-4", "equiv")
def _(case):
    if case["instruction"] != "mbcast.m.x" or imm(case, "a0") is None:
        return []
    v = w32(imm(case, "a0"))
    return [Site("BC-4", ("registers", "a0"), imm(case, "a0"), alt=v | (1 << 32)),
            Site("BC-4", ("registers", "a0"), imm(case, "a0"), alt=v | (0xAB << 32))]


@apply("BC-4")
def _(case, site):
    case["registers"]["a0"] = f"0x{site.info['alt']:x}"
    return case, "equiv", f"high X bits set ({site.info['alt']:#x}): only low 32 used"


@op("BC-1", "equiv")
def _(case):
    if case["instruction"] != "mbcast.m.x" or imm(case, "a1") is None:
        return []
    v = w32(imm(case, "a1"))
    if v not in (I32, U32):
        return []
    return [Site("BC-1", ("registers", "a1"), imm(case, "a1"), alt=U32 if v == I32 else I32)]


@apply("BC-1")
def _(case, site):
    case["registers"]["a1"] = hx(site.info["alt"])
    return case, "equiv", "rs2 i32<->u32: bits unchanged"


@op("BC-2", "equiv")
def _(case):
    return _sign_swap_sites(case, ("mbcast",), "BC-2")


@apply("BC-2")
def _(case, site):
    k = site.path[-1]
    old = dtype_of(case, k)
    set_type(case, k, site.info["alt"])
    return case, "equiv", f"dst {old}->{site.info['alt']}: bits unchanged"


@op("BC-7", "semantic")
def _(case):
    if case["instruction"] != "mbcast.m.x" or imm(case, "a0") is None:
        return []
    if w32(imm(case, "a1")) != I32 or dtype_of(case, tkey(case)) != "f32":
        return []
    return [Site("BC-7", ("registers", "a0"), imm(case, "a0"), alt=v) for v in (0x7FFFFFFF, -1, -7, 0x12345678)]


@apply("BC-7")
def _(case, site):
    v = site.info["alt"] & 0xFFFFFFFF
    x = v - (1 << 32) if v >> 31 else v
    f = struct.unpack("<I", struct.pack("<f", float(x)))[0]
    case["registers"]["a0"] = hx(v)
    case["expect"][tkey(case)] = [hx(f)] * NELEM
    return case, "semantic", f"i32 {x} -> f32 {f:#010x} (RNE)"


@op("BC-9", "semantic")
def _(case):
    """f32 -> f32 canonicalises NaN (spec 6.2.3)."""
    if case["instruction"] != "mbcast.m.x" or imm(case, "a0") is None:
        return []
    if w32(imm(case, "a1")) != F32 or dtype_of(case, tkey(case)) != "f32":
        return []
    return [Site("BC-9", ("registers", "a0"), imm(case, "a0"), alt=v)
            for v in (0x7FC00000, 0x7F800001, 0xFFC00000)]


@apply("BC-9")
def _(case, site):
    case["registers"]["a0"] = hx(site.info["alt"])
    case["expect"][tkey(case)] = [hx(0x7FC00000)] * NELEM
    return case, "semantic", "NaN input -> canonical quiet NaN 0x7fc00000"


@op("BC-5", "illegal")
def _(case):
    if case["instruction"] != "mbcast.m.x" or imm(case, "a1") is None:
        return []
    return [Site("BC-5", ("registers", "a1"), imm(case, "a1"))]


@apply("BC-5")
def _(case, site):
    case["registers"]["a1"] = hx(0)
    case["expect"]["amestatus"] = 1
    strip_after(case)
    k = tkey(case)
    case["expect"][k] = [hx(v) for v in old_bits(case, k)]
    return case, "illegal", "source descriptor 0 -> UN=1, destination unchanged"


@op("BC-6", "illegal")
def _(case):
    if case["instruction"] != "mbcast.m.x":
        return []
    k = tkey(case)
    return [Site("BC-6", ("types", k), case["types"][k])] if k in case.get("types") else []


@apply("BC-6")
def _(case, site):
    k = site.path[-1]
    del case["types"][k]
    case["expect"]["amestatus"] = 1
    strip_after(case)
    case["expect"][k] = [hx(v) for v in old_bits(case, k)]
    return case, "illegal", "destination descriptor 0 -> UN=1, destination unchanged"


# ---- LD-16: 1r is a unit-typed transfer; NaN bits must survive ----------
@op("LD-16", "semantic")
def _(case):
    """mls.1r does not read Md.  We also set Md=f32 on the mutant so a hidden f32
    canonicalisation in the load path would be exposed."""
    if case["instruction"] != "mls.1r" or base_buffer(case) is None:
        return []
    return [Site("LD-16", ("buffers", base_buffer(case)), None)]


@apply("LD-16")
def _(case, site):
    m = Mem(case)
    words = [hx(v) for v in [0x7FC00000, 0x7F800001, 0xFFC00000, 0x7F800000, 0xFF800000,
                             0x80000000, 0x3F800000, 0xBF800000, 0x7F7FFFFF, 0x00800000,
                             0x007FFFFF, 0x7FBFFFFF, 0xFFBFFFFF, 0x4B000001, 0x4EFFFFFF, 0x00000001]]
    n = len(m.words)
    full = (words * ((n + 15) // 16))[:n]
    case["buffers"][m.name] = full
    data = _mem_bytes(full)[m.off:m.off + 64]
    set_type(case, tkey(case), "f32")
    case["expect"][tkey(case)] = _bytes_words(data)[:NELEM]
    if m.name in case["expect"]:
        case["expect"][m.name] = full
    strip_after(case)
    return case, "semantic", "NaN/Inf/-0/subnormal bit patterns must survive mls.1r bit-identically (Md=f32)"


# =============================================================== generate ==
def find_sites(case):
    found = defaultdict(list)
    for opid, (prior, fn) in OPS.items():
        try:
            sites = fn(case)
        except (KeyError, TypeError, ValueError, IndexError):
            sites = []
        for s in sites:
            found[opid].append(s)
    return found


def generate(seeds_dir, out_dir, priors=None, ops=None, per_op=2, seed=20261207):
    rng = random.Random(seed)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest, probes = [], []
    for sp in sorted(Path(seeds_dir).rglob("*.json")):
        if sp.name in ("manifest.json", "probes.json"):
            continue
        try:
            seed_case = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            continue
        for opid, sites in sorted(find_sites(seed_case).items()):
            prior = OPS[opid][0]
            if priors and prior not in priors:
                continue
            if ops and opid not in ops:
                continue
            rng.shuffle(sites)
            for idx, site in enumerate(sites[:per_op]):
                mut = json.loads(json.dumps(seed_case))
                try:
                    res = APPLY[opid](mut, site)
                except (KeyError, TypeError, ValueError, IndexError) as e:
                    res = (None, "skip", f"{type(e).__name__}: {e}")
                if res is None or res[0] is None:
                    probes.append({"seed": sp.name, "op": opid, "site": site.describe(),
                                   "prior": prior, "status": "SKIPPED", "why": res[2] if res else "?"})
                    continue
                mut, prior_eff, note = res
                name = f"{sp.stem}__{opid}__{idx}__{prior_eff}.json"
                (out_dir / name).write_text(json.dumps(mut, indent=1), encoding="utf-8")
                manifest.append({"file": name, "seed": sp.name, "seed_path": str(sp.resolve()),
                                 "op": opid, "site": site.describe(), "prior": prior_eff, "note": note})
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    if probes:
        (out_dir / "probes.json").write_text(json.dumps(probes, indent=1, ensure_ascii=False), encoding="utf-8")
    by = Counter((m["op"], m["prior"]) for m in manifest)
    print(f"wrote {len(manifest)} mutants, {len(probes)} skipped -> {out_dir}")
    for (opid, pr), n in sorted(by.items()):
        print(f"  {opid:6s} {pr:9s} {n}")
    return manifest


# ================================================================ judge ====
def parse_run(text):
    v = {"verdict": "INCONCLUSIVE", "why": "", "actual": {}}
    if "No such file" in text and "Artifacts:" not in text:
        v["why"] = "infra: run.sh not found"
        return v
    if re.search(r"panic |fatal |Assertion `|Aborted \(core|KeyboardInterrupt", text):
        v["why"] = "gem5 panic/crash"
        return v
    if "PASS case" in text:
        v["verdict"] = "PASS"
    elif "UNRESOLVED" in text:
        m = re.search(r"UNRESOLVED (.*)", text)
        v["why"] = "UNRESOLVED " + (m.group(1) if m else "")
    elif re.search(r"^FAIL ", text, re.M):
        v["verdict"] = "FAIL"
        m = re.search(r"^FAIL (.*)$", text, re.M)
        v["why"] = m.group(1) if m else "unknown FAIL"
    else:
        m = re.search(r"case file error: (.*)", text)
        v["why"] = ("case file error: " + m.group(1)) if m else "no guest verdict (timeout/build)"
    for m in re.finditer(r"^ACTUAL (\S+)((?: 0x[0-9a-f]+)+)", text, re.M):
        v["actual"][m.group(1)] = m.group(2).split()
    return v


def run_one(json_path, results_dir, lab_dir):
    art = Path(results_dir) / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, ZTT_RESULTS=str(art), ZTT_TIMEOUT="60s")
    try:
        p = subprocess.run(["bash", str(Path(lab_dir) / "isa" / "run.sh"), "case", str(json_path)],
                           cwd=str(lab_dir), env=env, capture_output=True,
                           text=True, timeout=240, encoding="utf-8", errors="replace")
        text = p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        text = "gem5 timeout (240s wall)"
    log = Path(results_dir) / (Path(json_path).stem + ".log")
    log.write_text(text, encoding="utf-8")
    return parse_run(text)


def judge(mut_dir, res_dir, lab_dir, run=True):
    mut_dir, res_dir = Path(mut_dir), Path(res_dir)
    manifest = json.loads((mut_dir / "manifest.json").read_text(encoding="utf-8"))
    res_dir.mkdir(parents=True, exist_ok=True)
    # 1. seeds must PASS; capture actual_seed
    seed_actual, seed_status = {}, {}
    seed_dirs = sorted({m["seed"] for m in manifest})
    seeds_by_name = {}
    for m in manifest:
        seeds_by_name.setdefault(m["seed"], None)
    # locate seeds: try <mut_dir>/../cases_r1, or the --seeds path recorded at generation time
    seed_root = None
    for cand in (mut_dir.parent / "cases_r1", mut_dir.parent, Path(lab_dir) / "cases_r1", Path(lab_dir)):
        if cand.exists() and any(cand.rglob("*.json")):
            seed_root = cand
            break
    summary, rows = Counter(), []
    for m in manifest:
        mp = mut_dir / m["file"]
        if not mp.exists():
            continue
        mv = run_one(mp, res_dir, lab_dir) if run else parse_run((res_dir / (mp.stem + ".log")).read_text(encoding="utf-8", errors="replace")) if (res_dir / (mp.stem + ".log")).exists() else {"verdict": "INCONCLUSIVE", "why": "no log", "actual": {}}
        row = dict(m, mut=mv["verdict"], mut_why=mv["why"])
        prior = m["prior"]
        if prior == "probe" or mv["verdict"] != "PASS":
            row["verdict"] = mv["verdict"]
        else:
            row["verdict"] = "PASS"
        # equivalence check needs the seed's ACTUAL
        if prior == "equiv" and mv["verdict"] == "PASS":
            sp = Path(m["seed_path"]) if m.get("seed_path") else None
            if sp is None or not sp.exists():
                sp = None
                if seed_root:
                    hits = list(seed_root.rglob(m["seed"]))
                    sp = hits[0] if hits else None
            if sp is None:
                row["verdict"], row["why2"] = "INCONCLUSIVE", "seed file not found"
            else:
                if m["seed"] not in seed_status:
                    sv = run_one(sp, res_dir / "seeds", lab_dir) if run else parse_run((res_dir / "seeds" / (sp.stem + ".log")).read_text(encoding="utf-8", errors="replace")) if (res_dir / "seeds" / (sp.stem + ".log")).exists() else {"verdict": "INCONCLUSIVE", "why": "no log", "actual": {}}
                    seed_status[m["seed"]] = sv
                sv = seed_status[m["seed"]]
                if sv["verdict"] != "PASS":
                    row["verdict"], row["why2"] = "INCONCLUSIVE", f"seed {sv['verdict']}: {sv['why']}"
                else:
                    # compare ACTUAL of mutant vs seed, key by key (skip 'amestatus' when the mutant expects UN)
                    a_m, a_s = mv["actual"], sv["actual"]
                    keys = [k for k in a_s if k in a_m]
                    diff = [k for k in keys if a_m[k] != a_s[k]]
                    if diff:
                        row["verdict"], row["why2"] = "FAIL", "actual differs from seed: " + ",".join(diff)
        summary[(prior, row["verdict"])] += 1
        rows.append(row)
    (res_dir / "verdicts.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def report(rows, summary):
    print("\n== verdicts by prior ==")
    for (pr, v), n in sorted(summary.items()):
        print(f"  {pr:9s} {v:12s} {n}")
    bad = [r for r in rows if r["verdict"] == "FAIL"]
    if bad:
        print("\n== FAIL rows (candidates for gem5 deviation; check transform first) ==")
        for r in bad:
            print(f"  {r['file']}\n      {r['note']}\n      {r.get('mut_why', '')} {r.get('why2', '')}")
    inc = [r for r in rows if r["verdict"] == "INCONCLUSIVE"]
    if inc:
        print(f"\n== INCONCLUSIVE rows: {len(inc)} (see verdicts.json) ==")
        for r in inc[:15]:
            print(f"  {r['file']}: {r.get('mut_why', '')} {r.get('why2', '')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", help="directory of seed case JSON")
    ap.add_argument("--out", help="output directory for mutants")
    ap.add_argument("--prior", action="append", help="equiv | semantic | illegal")
    ap.add_argument("--op", action="append", help="operator id, e.g. LD-4")
    ap.add_argument("--per-op", type=int, default=2)
    ap.add_argument("--run", help="mutant directory to execute")
    ap.add_argument("--judge", nargs=2, metavar=("MUT_DIR", "RES_DIR"), help="judge from existing logs")
    ap.add_argument("--results", help="results directory (with --run)")
    args = ap.parse_args()
    lab = HERE.parent          # .../AME_Dialect_测试指南
    if args.seeds:
        generate(args.seeds, args.out or "cases_mut", args.prior, args.op, args.per_op)
    if args.run:
        rows, summary = judge(args.run, args.results or (args.run + "_res"), lab, run=True)
        report(rows, summary)
    if args.judge:
        rows, summary = judge(args.judge[0], args.judge[1], lab, run=False)
        report(rows, summary)
    if not (args.seeds or args.run or args.judge):
        ap.print_help()


if __name__ == "__main__":
    main()
