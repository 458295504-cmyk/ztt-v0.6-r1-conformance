"""Native-route generator: case.json -> typed AME-MLIR for the R1 target instruction.

Why this exists
---------------
The direct route (isa/run.sh) encodes the target instruction from instructions.csv and
runs it on gem5.  The Native route compiles the SAME instruction from MLIR:

    input.mlir --buddy-opt --lower-ame--> lowered.mlir
              --buddy-translate-------> buddy.ll
              --(buddy-llc | ruyi llc) +xame,+xame-gem5--> .o
              --link with crt0/runtime/check--> program.elf --> gem5

and the result is judged by the same case.json expectations.  Agreement between the two
routes is the oracle (equivalent-program differential testing, RVISmith sec. 3.3).

ABI facts this generator relies on (measured on buddy v0.1.9 / XAME llc, 2026-12-08)
-----------------------------------------------------------------------------------
* Matrix values are SSA values of target("riscv.ztt.matrix", i32, 4, 4); the backend
  allocates them to physical M registers, and the function-level calling convention
  passes a matrix argument / return value in m0 (no code is emitted at the boundary).
* Therefore the Native kernel is a function whose ONLY matrix operand is m0, and the
  framework must pin the target register to m0 for the Native route.
* Scalars follow the C ABI (a0, a1, ...), pointers are ptr.
* Zero-result ops (stores, release) use `-> ()`.

Only the TARGET instruction is compiled from MLIR.  Everything else in the case
(acquire, msettyp of other registers, mmove32 preload/readback, amestatus sampling)
is kept verbatim from case_recipe.py so that the two routes differ in exactly one
instruction.
"""

import json
import sys
from pathlib import Path

M = '!llvm.target<"riscv.ztt.matrix", i32, 4, 4>'
A = '!llvm.target<"riscv.ztt.acc", i32, 4, 4>'
P = "!llvm.ptr"

# op -> (mlir op name, operand pattern, result type or None, operand types)
#   s = seed matrix (m0), d = descriptor/stride i64, x = scalar i64, p = pointer, a = acc seed
FORMS = {
    "msettyp":     ("ame.msettyp",     "%s, %d", M, f"({M}, i64)"),
    "mgettyp":     ("ame.mgettyp",     "%s",    "i64", f"({M})"),
    "mls.1r":      ("ame.mls.1r",      "%s, %p", M, f"({M}, {P})"),
    "mls.cm":      ("ame.mls.cm",      "%s, %p", M, f"({M}, {P})"),
    "mls.rm":      ("ame.mls.rm",      "%s, %p", M, f"({M}, {P})"),
    "mls.st":      ("ame.mls.st",      "%s, %p, %d", M, f"({M}, {P}, i64)"),
    "mls.tst":     ("ame.mls.tst",     "%s, %p, %d", M, f"({M}, {P}, i64)"),
    "mss.1r":      ("ame.mss.1r",      "%s, %p", None, f"({M}, {P})"),
    "mss.cm":      ("ame.mss.cm",      "%s, %p", None, f"({M}, {P})"),
    "mss.rm":      ("ame.mss.rm",      "%s, %p", None, f"({M}, {P})"),
    "mss.st":      ("ame.mss.st",      "%s, %p, %d", None, f"({M}, {P}, i64)"),
    "mss.tst":     ("ame.mss.tst",     "%s, %p, %d", None, f"({M}, {P}, i64)"),
    "mzero.2d.m":  ("ame.mzero.2d.m",  "%s", M, f"({M})"),
    "mzero.2d.acc": ("ame.mzero.2d.acc", "%a", A, f"({A})"),
    "asettyp":     ("ame.asettyp",     "%a, %d", A, f"({A}, i64)"),
    "agettyp":     ("ame.agettyp",     "%a",    "i64", f"({A})"),
    "mbcast.m.x":  ("ame.mbcast.m.x",  "%s, %x, %d", M, f"({M}, i64, i64)"),
}
# which C-ABI scalar/pointer argument each %name maps to, in order
ARG_ORDER = ["%d", "%x", "%p"]


def native_mlir(insn):
    """Return (mlir_text, c_signature) for the R1 instruction, or None if unsupported."""
    if insn == "ame.acquire":
        mlir = ("module {\n"
                "  func.func @ztt_native_target(%d: i64) -> i64 {\n"
                "    %r = ame.acquire %d : (i64) -> i64\n"
                "    func.return %r : i64\n"
                "  }\n"
                "}\n")
        return mlir, "uint64_t ztt_native_target(uint64_t)"
    if insn == "ame.release":
        mlir = ("module {\n"
                "  func.func @ztt_native_target() {\n"
                "    ame.release : () -> ()\n"
                "    func.return\n"
                "  }\n"
                "}\n")
        return mlir, "void ztt_native_target(void)"
    if insn not in FORMS:
        return None
    op, pat, ret, ty = FORMS[insn]
    # operand SSA names in order
    names = []
    for i, ch in enumerate([c for c in pat.split(", ")]):
        names.append(f"%arg{i}")
    ops = pat
    # assign %s -> %arg0, then others in listed order
    toks = pat.split(", ")
    body_ops = ", ".join(f"%arg{i}" for i in range(len(toks)))
    seed_is_acc = "%a" in pat
    seed_ty = A if seed_is_acc else M
    # function parameters: seed matrix + scalars/pointers in order
    params = [f"%arg0: {seed_ty}"]
    for t in toks[1:]:
        params.append(f"%arg{len(params)}: " + ("i64" if t in ("%d", "%x") else P))
    params_s = ", ".join(params)
    ret_s = f" -> {ret}" if ret else ""
    body = f"    %r = {op} {body_ops} : {ty} -> {ret}\n" if ret else f"    {op} {body_ops} : {ty} -> ()\n"
    tail = f"    func.return %r : {ret}\n" if ret else "    func.return\n"
    mlir = f"module {{\n  func.func @ztt_native_target({params_s}){ret_s} {{\n{body}{tail}  }}\n}}\n"
    return mlir, None


def c_proto(insn):
    """C prototype of ztt_native_target for documentation only.

    Matrices do not exist as C types and cross the function boundary in m0 (measured ABI), so a
    kernel that produces a matrix is `void` from C's point of view: the result simply stays in m0.
    Only genuine scalar results (mgettyp/agettyp -> i64, ame.acquire -> i64) are returned.
    The checker never calls this function itself; `call ztt_native_target` sits in case.S."""
    if insn == "ame.acquire":
        return "uint64_t ztt_native_target(uint64_t)"
    if insn == "ame.release":
        return "void ztt_native_target(void)"
    op, pat, ret, ty = FORMS[insn]
    args = []
    for t in pat.split(", ")[1:]:
        args.append("uint64_t" if t in ("%d", "%x") else "void *")
    rty = "uint64_t" if ret == "i64" else "void"
    return f"{rty} ztt_native_target({', '.join(args) or 'void'})"


def main():
    if len(sys.argv) < 2:
        print("usage: gen_native.py <case.json> [out.mlir]")
        return 2
    case = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    insn = case["instruction"]
    r = native_mlir(insn)
    if r is None:
        print(f"unsupported for native route: {insn}")
        return 1
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(sys.argv[1]).with_suffix(".mlir")
    out.write_text(r[0], encoding="utf-8")
    print(out)


if __name__ == "__main__":
    sys.exit(main())
