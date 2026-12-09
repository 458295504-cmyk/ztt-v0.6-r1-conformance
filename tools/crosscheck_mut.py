"""Cross-check mutate.py's semantic expectations against layout_model.py (independent code).

For each semantic mutant of a memory instruction, recompute the expected register /
buffer image from the MUTANT's own inputs (buffer, stride, tile, dtype) with the
independent spec-2.6 model and compare with the mutant's expect.
"""
import json, sys, os, glob
sys.path.insert(0, os.path.join(os.environ["TEMP"], "opencode"))
import layout_model as LM

N = 4
DESC_E = {0x40000020: (32, 1), 0x20: (32, 1), 0x20300120: (32, 1),
          0x14300110: (16, 2), 0x20300110: (16, 2), 0x40000008: (8, 4)}

def w(v):
    return int(v, 0) if isinstance(v, str) else int(v)

def desc_of(case, key):
    v = case.get("types", {}).get(key)
    if v is None: return None
    if isinstance(v, str) and v in ("i32","u32","f32"): v = {"i32":0x40000020,"u32":0x20,"f32":0x20300120}[v]
    return DESC_E.get(w(v))

def load_ref(form, mem, E, P, stride):
    if form == "rm":
        val = int.from_bytes(bytes(mem[:P*N*N*E//8]), "little")
        return [(val >> (k*E)) & ((1 << E)-1) for k in range(P*N*N)]
    if form == "cm":
        raw = load_ref("rm", mem, E, P, 0)
        return [raw[c*N + r] for r in range(N) for c in range(N)]
    if form == "st":
        el = [0]*(P*N*N)
        for i in range(N):
            seg = LM.get_bits(mem, i*stride, P*N*E)
            for sq in range(P):
                for j in range(N):
                    el[sq*N*N + i*N + j] = (seg >> ((sq*N + j)*E)) & ((1 << E)-1)
        return el
    el = [0]*(P*N*N)
    for sq in range(P):
        for j in range(N):
            seg = LM.get_bits(mem, (sq*N + j)*stride, N*E)
            for i in range(N):
                el[sq*N*N + i*N + j] = (seg >> (i*E)) & ((1 << E)-1)
    return el

def store_ref(form, mem, elems, E, P, stride, base=0):
    if form == "rm":
        v = 0
        for k, e in enumerate(elems): v |= e << (k*E)
        nb = P*N*N*E//8; mem[base:base+nb] = v.to_bytes(nb, "little"); return
    if form == "cm":
        tr = [elems[c*N + r] for r in range(N) for c in range(N)]
        store_ref("rm", mem, tr, E, P, 0, base); return
    if form == "st":
        for i in range(N):
            seg = 0
            for sq in range(P):
                for j in range(N):
                    seg |= elems[sq*N*N + i*N + j] << ((sq*N + j)*E)
            LM.put_bits(mem, base + i*stride, P*N*E, seg)
        return
    for sq in range(P):
        for j in range(N):
            seg = 0
            for i in range(N):
                seg |= elems[sq*N*N + i*N + j] << (i*E)
            LM.put_bits(mem, base + (sq*N + j)*stride, N*E, seg)

def elems_from_words(words, E, P):
    val = int.from_bytes(LM.words_to_mem(words), "little")
    return [(val >> (k*E)) & ((1 << E)-1) for k in range(P*N*N)]

def words_from_elems(el, E):
    v = 0
    for k, e in enumerate(el): v |= e << (k*E)
    return [f"0x{(v >> (32*i)) & 0xffffffff:08x}" for i in range((len(el)*E + 31)//32)]

def check(case):
    ins = case["instruction"]; form = ins.split(".")[1]
    if form == "1r": return None
    is_load = ins.startswith("mls")
    f = case["fields"]; k = f"m{f['md'] if 'md' in f else f['ms1']}"
    EP = desc_of(case, k)
    if EP is None: return ("no dtype", k)
    E, P = EP
    a0 = case["registers"]["a0"]
    off = a0.get("word", 0) * 4 if isinstance(a0, dict) else 0
    buf = a0["buffer"] if isinstance(a0, dict) else next(iter(case["buffers"]))
    stride = w(case["registers"]["a1"]) if (form in ("st","tst") and not isinstance(case["registers"].get("a1"), dict)) else 0
    mem = LM.words_to_mem([f"0x{w(x):08x}" for x in case["buffers"][buf]])
    if is_load:
        el = load_ref(form, mem[off:], E, P, stride)
        exp = [f"0x{w(x):08x}" for x in case["expect"][k]]
        got = words_from_elems(el, E)
        return ("ok" if exp == got else "MISMATCH", k, exp[:4], got[:4])
    else:
        el = elems_from_words([f"0x{w(x):08x}" for x in case["tiles"][k]], E, P)
        # init image = the case's own buffer declaration; grow with the LAST word's value if needed
        init_words = [f"0x{w(x):08x}" for x in case["buffers"][buf]]
        fill = w(init_words[-1])
        need = (P*N - 1)*stride + (N*E + 7)//8 if form == "tst" else ((N-1)*stride + (P*N*E + 7)//8 if form == "st" else P*N*N*E//8)
        nwords = max(len(init_words), (off + need + 3)//4)
        full = bytearray()
        for i in range(nwords):
            full += (w(init_words[i]) if i < len(init_words) else fill).to_bytes(4, "little")
        store_ref(form, full, el, E, P, stride, base=off)
        exp = [f"0x{w(x):08x}" for x in case["expect"][buf]]
        got = LM.mem_to_words(full)
        return ("ok" if exp == got else "MISMATCH", buf, exp[:4], got[:4])

if __name__ == "__main__":
    d = sys.argv[1]
    man = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))
    ok = bad = skip = 0
    for m in man:
        if m["prior"] != "semantic": continue
        case = json.load(open(os.path.join(d, m["file"]), encoding="utf-8"))
        if not case["instruction"].startswith(("mls.", "mss.")): continue
        r = check(case)
        if r is None: skip += 1; continue
        if r[0] == "ok": ok += 1
        else:
            bad += 1
            print(f"{m['file']}: {r}")
    print(f"\nsemantic memory mutants: {ok} consistent with independent model, {bad} mismatch, {skip} skipped")
