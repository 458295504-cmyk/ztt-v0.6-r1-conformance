"""Pin a case's target operands to the XAME calling-convention locations for the Native route.

The Native route compiles the target instruction as a function `ztt_native_target` and calls it
from case.S.  The compiled code follows the measured XAME ABI (buddy v0.1.9 / XAME llc,
2026-12-08):

  * matrix operand / result      -> m0          (no code emitted at the boundary)
  * accumulator operand / result -> acc0
  * i-th scalar/pointer argument -> a0, a1, ... (x10, x11, ...; C ABI order)
  * scalar result                -> a0

A direct-route case may place operands in any register.  This script rewrites the case JSON so
the Native call observes exactly the same values at the ABI locations, without changing what the
instruction does:

  1. Matrix target: swap m<k> <-> m0 everywhere (types/tiles/expect/helpers).  m30/m31 are
     read-back registers and are never swapped.
  2. Accumulator target: swap acc<k> <-> acc0 everywhere (types/expect/helpers).
  3. Scalar/pointer operands: MIRROR the source register's setup value into the ABI register
     (rs1 -> a0, rs2 -> a1).  Mirroring (not moving) keeps after-helpers that re-read the
     original register working, e.g. msettyp's `after` mbcast still finds the descriptor in a1.
  4. Scalar result: rd must already be a0 (all 34 seeds satisfy this); otherwise a warning is
     printed and the case is left unchanged.

Golden values are untouched: they describe the instruction's effect, which does not depend on
which physical register carries an operand.  The two routes still differ in exactly one
instruction.
"""

import json
import re
import sys

# helper-field keys that carry an ACC register number (0-3)
ACC_KEYS = ("acc", "ad", "as1", "as2")
# helper-field keys that carry an M register number (m30/m31 are read-back, never swapped)
M_KEYS = ("md", "ms", "ms1", "ms2")

# Target scalar-operand count in rs1, rs2 order; must match the parameter order of
# gen_native.FORMS (matrix/acc operand first, then scalars/pointers -> a0, a1, ...).
N_SCALAR = {
    "ame.acquire": 1,
    "msettyp": 1, "asettyp": 1,
    "mls.1r": 1, "mls.cm": 1, "mls.rm": 1, "mls.st": 2, "mls.tst": 2,
    "mss.1r": 1, "mss.cm": 1, "mss.rm": 1, "mss.st": 2, "mss.tst": 2,
    "mbcast.m.x": 2,
}
# instructions whose Native function returns a scalar in a0
RET_SCALAR = {"mgettyp", "agettyp", "ame.acquire"}


def pin_target_to_abi(case):
    notes = []
    out = json.loads(json.dumps(case))
    f = out["fields"]
    insn = out["instruction"]

    # ---- 1. matrix target -> m0 ------------------------------------------------------
    mkey = next((k for k in ("md", "ms1") if k in f), None)
    if mkey is not None and f[mkey] != 0:
        k = f[mkey]

        def swapm(name):
            m = re.fullmatch(r"m(\d+)", name)
            if not m:
                return name
            n = int(m.group(1))
            if n >= 30:  # m30/m31 are read-back registers, never swap them
                return name
            return "m0" if n == k else (f"m{k}" if n == 0 else name)

        for section in ("types", "tiles", "buffers", "expect", "registers", "csrs"):
            if isinstance(out.get(section), dict):
                out[section] = {swapm(n): v for n, v in out[section].items()}
        for section in ("before", "after"):
            for helper in out.get(section, []):
                hf = helper[1]
                for hk in M_KEYS:
                    if isinstance(hf.get(hk), int) and hf[hk] < 30:
                        hf[hk] = 0 if hf[hk] == k else (k if hf[hk] == 0 else hf[hk])
        f[mkey] = 0
        notes.append(f"swapped m{k} <-> m0 (target now m0)")

    # ---- 2. accumulator target -> acc0 ------------------------------------------------
    akey = next((k for k in ("ad", "acc") if k in f), None)
    if akey is not None and f[akey] != 0:
        k = f[akey]

        def swapa(name):
            m = re.fullmatch(r"acc([0-3])", name)
            if not m:
                return name
            n = int(m.group(1))
            return "acc0" if n == k else (f"acc{k}" if n == 0 else name)

        for section in ("types", "expect"):
            if isinstance(out.get(section), dict):
                out[section] = {swapa(n): v for n, v in out[section].items()}
        for section in ("before", "after"):
            for helper in out.get(section, []):
                hf = helper[1]
                for hk in ACC_KEYS:
                    if isinstance(hf.get(hk), int) and 0 <= hf[hk] < 4:
                        hf[hk] = 0 if hf[hk] == k else (k if hf[hk] == 0 else hf[hk])
        f[akey] = 0
        notes.append(f"swapped acc{k} <-> acc0 (target now acc0)")

    # ---- 3. scalar/pointer operands -> a0, a1, ... ------------------------------------
    if N_SCALAR.get(insn, 0):
        regs = out.setdefault("registers", {})
        for i in range(N_SCALAR[insn]):
            rs = f.get(f"rs{i+1}")
            dst = f"a{i}"
            if rs is None:
                continue
            if not 10 <= rs <= 17:
                notes.append(f"WARNING: rs{i+1}=x{rs} is not an a-register; cannot mirror into {dst}")
                continue
            src = f"a{rs - 10}"
            if src == dst:
                continue
            if src not in regs:
                notes.append(f"WARNING: rs{i+1}={src} has no registers entry; cannot mirror into {dst}")
                continue
            if dst in regs and regs[dst] != regs[src]:
                notes.append(f"WARNING: {dst} already holds a different value; rs{i+1} not mirrored")
                continue
            regs[dst] = regs[src]
            notes.append(f"mirrored {src} -> {dst} (target operand rs{i+1})")

    # ---- 4. scalar result must come back in a0 ----------------------------------------
    if insn in RET_SCALAR and f.get("rd", 10) != 10:
        notes.append(f"WARNING: rd=x{f['rd']} but the Native ABI returns in a0; checker reads x{f['rd']}")

    return out, ("; ".join(notes) if notes else "nothing to pin")


if __name__ == "__main__":
    case = json.loads(open(sys.argv[1], encoding="utf-8").read())
    new, note = pin_target_to_abi(case)
    print(note, file=sys.stderr)
    json.dump(new, open(sys.argv[2], "w"), indent=1)
