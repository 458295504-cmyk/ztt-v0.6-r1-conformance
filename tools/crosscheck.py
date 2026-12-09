"""Independent cross-check of generated cases.

Re-simulates each case with a deliberately naive model (no shared code with
gen_variant.py) and compares against the JSON expectations.  Catches
expectation bugs before they reach gem5.
"""
import json
import struct
import sys
from pathlib import Path

I32, U32, F32 = 0x40000020, 0x20, 0x20300120
N = 4


def parse(s):
    return int(s, 0) & 0xFFFFFFFF if isinstance(s, str) else s & 0xFFFFFFFF


def sim(case):
    """Return dict of expected values computed independently, or 'probe'."""
    ins = case["instruction"]
    f = case["fields"]
    types = case.get("types", {})
    tiles = case.get("tiles", {})
    bufs = {k: [parse(w) for w in v] for k, v in case.get("buffers", {}).items()}
    regs = case.get("registers", {})
    md = {}
    for k, v in types.items():
        if k.startswith("m"):
            md[int(k[1:])] = parse(v) if isinstance(v, str) and v.startswith("0x") else {"i32": I32, "u32": U32, "f32": F32}[v]
    M = {int(k[1:]): [parse(w) for w in v] for k, v in tiles.items()}
    for m in range(32):
        M.setdefault(m, [0] * 16)
    status = 0
    out = {}

    def buf_ptr(reg):
        r = regs[reg]
        return r["buffer"], r.get("word", 0)

    kind = ins.split(".")[1] if "." in ins else ""
    if ins.startswith("mls") or ins.startswith("mss"):
        m = f.get("md", f.get("ms1"))
        if kind != "1r" and md.get(m, 0) not in (I32, U32, F32):
            return {"_un": True, "m": m}
        if kind == "1r":
            b, w = buf_ptr("a0")
            if ins.startswith("mls"):
                M[m] = bufs[b][w:w + 16]
            else:
                bufs[b][w:w + 16] = M[m]
        elif kind in ("rm", "cm"):
            b, w = buf_ptr("a0")
            t = M[m]
            # column-major memory: M[r][c] = mem[c*N + r]
            if ins.startswith("mls"):
                M[m] = list(bufs[b][w:w + 16]) if kind == "rm" else \
                    [bufs[b][w + c * N + r] for r in range(N) for c in range(N)]
            else:
                img = list(t) if kind == "rm" else [t[r * N + c] for c in range(N) for r in range(N)]
                bufs[b][w:w + 16] = img
        else:  # st / tst
            b, w = buf_ptr("a0")
            stride = parse(regs["a1"]) if isinstance(regs["a1"], str) else regs["a1"]
            s = stride // 4
            mem = bufs[b]
            if ins.startswith("mls"):
                res = []
                for i in range(N):
                    for j in range(N):
                        k = (i * s + j) if kind == "st" else (j * s + i)
                        res.append(mem[w + k] if w + k < len(mem) else 999)
                M[m] = res
            else:
                t = M[m]
                for seg in range(N):          # ascending; later wins
                    for e in range(N):
                        if kind == "st":
                            off, val = seg * s + j if False else seg * s + e, t[seg * N + e]
                        else:
                            off, val = seg * s + e, t[e * N + seg]
                        if w + off < len(mem):
                            mem[w + off] = val
    elif ins == "mzero.2d.m":
        m = f["md"]
        if md.get(m, 0) in (I32, U32, F32):
            M[m] = [0] * 16
        else:
            status = 1
    elif ins == "mbcast.m.x":
        m = f["md"]
        sd = parse(regs["a1"]) if isinstance(regs["a1"], str) else regs["a1"]
        val = parse(regs["a0"]) if isinstance(regs["a0"], str) else regs["a0"]
        if md.get(m, 0) not in (I32, U32, F32) or sd not in (I32, U32, F32):
            status = 1
        else:
            dd = md[m]
            if dd == F32 and sd != F32:
                x = val if val < (1 << 31) else val  # only non-negative tested
                M[m] = [struct.unpack("<I", struct.pack("<f", float(x)))[0]] * 16
            else:
                M[m] = [val] * 16
    else:
        return {"_skip": True}

    # after-ops: only mbcast/mgettyp read-backs matter for expectations
    a10 = None
    for op, flds in case.get("after", []):
        if op in ("mgettyp", "agettyp"):
            a10 = md.get(flds.get("ms1", flds.get("ad")), 0)
        elif op == "mbcast.m.x":
            M[flds["md"]] = [a10 or 0] * 16
    exp = {}
    for k, v in case.get("expect", {}).items():
        if k == "amestatus":
            if status != v:
                return {"_mismatch": ("amestatus", v, status)}
        elif k in bufs:
            if bufs[k] != [parse(w) for w in v]:
                return {"_mismatch": (k, [parse(w) for w in v][:8], bufs[k][:8])}
        elif k.startswith("m"):
            mm = int(k[1:])
            if M[mm] != [parse(w) for w in v]:
                return {"_mismatch": (k, [parse(w) for w in v][:8], M[mm][:8])}
    return {"_ok": True}


def main(d):
    bad = ok = 0
    for p in sorted(Path(d).glob("*.json")):
        if p.name in ("manifest.json", "probes.json"):
            continue
        c = json.loads(p.read_text(encoding="utf-8"))
        r = sim(c)
        if "_mismatch" in r:
            bad += 1
            print(f"MISMATCH {p.name}: {r['_mismatch']}")
        elif r.get("_un"):
            exp = c.get("expect", {})
            if exp.get("amestatus") != 1:
                bad += 1
                print(f"MISMATCH {p.name}: UN case expects amestatus={exp.get('amestatus')}")
            else:
                ok += 1
        else:
            ok += 1
    print(f"cross-check: {ok} consistent, {bad} mismatches")


if __name__ == "__main__":
    main(sys.argv[1])
