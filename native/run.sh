#!/usr/bin/env bash
# Native route: compile ONE R1 instruction from MLIR and judge it on gem5 with the case.json expectations.
#
#   bash native/run.sh case <case.json> [results_dir]
#
# Pipeline (mirrors the colleague's directed-validation-r4 flow):
#   case.json ─gen_native.py─▶ input.mlir ─buddy-opt --lower-ame─▶ lowered.mlir
#            ─buddy-translate─▶ buddy.ll ─┬─ buddy-llc (+xame,+xame-gem5) ─▶ native.o   [Buddy Native leg]
#                                         └─ ruyi llc   (+xame,+xame-gem5) ─▶ ruyi.o     [Ruyi Native leg]
#            ─link (crt0.S runtime.c check.c + .o) with Ruyi clang/lld─▶ program.elf
#            ─gem5─▶ PASS / FAIL
#
# The judge program is produced by the UNCHANGED isa/case_recipe.py; we only replace the one
# `.4byte` of the target instruction with `call ztt_native_target`. Everything else in the
# case (acquire, msettyp of other registers, preload, readback, amestatus sampling, golden
# values) is identical to the direct route, so the two routes differ in exactly one instruction.
#
# ABI (measured 2026-12-08): matrices/accumulators are passed/returned through m0/acc0 at
# function boundaries, scalars through a0/a1/..., so pin_abi.py rewrites the case's target
# operands to those locations (swap m<k>->m0, acc<k>->acc0, mirror rs1->a0, rs2->a1) first.
set -euo pipefail
lab=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
isa="$lab/../isa"
: "${AME_GEM5:?source ~/.ame_test_env.sh}"
: "${BUDDY_BIN:?}"
: "${RUYI_CLANG:?}"
LLC="${RUYI_LLC:-$(dirname "$(readlink -f "$RUYI_CLANG")")/llc}"
MATTR="+m,+xame,+xame-gem5"
LOWER="--lower-ame --convert-linalg-to-loops --lower-affine --convert-scf-to-cf --expand-strided-metadata --lower-affine --convert-cf-to-llvm --convert-arith-to-llvm --convert-math-to-llvm --convert-func-to-llvm --finalize-memref-to-llvm --reconcile-unrealized-casts"

mode=${1:-}; case_json=${2:-}
[[ "$mode" == case && -f "$case_json" ]] || { echo "usage: bash native/run.sh case <case.json>" >&2; exit 2; }
results=${ZTT_RESULTS:-$lab/results}; mkdir -p "$results"
out=$(mktemp -d "$results/native.XXXXXX"); echo "Artifacts: $out"
cp "$case_json" "$out/case.json"
leg=${NATIVE_LEG:-both}
[[ "$leg" == both ]] && leg="buddy ruyi"

# ---- 1. MLIR -------------------------------------------------------------------------------
python3 "$isa/gen_native.py" "$case_json" "$out/input.mlir"
if "$BUDDY_BIN/buddy-opt" "$out/input.mlir" -o /dev/null 2>"$out/verify.log"; then echo "verify=0" >>"$out/verify.log"; else echo "verify=FAILED" >>"$out/verify.log"; cat "$out/verify.log"; exit 2; fi
"$BUDDY_BIN/buddy-opt" "$out/input.mlir" $LOWER -o "$out/lowered.mlir" 2>"$out/lower.log"
"$BUDDY_BIN/buddy-translate" --buddy-to-llvmir "$out/lowered.mlir" -o "$out/buddy.ll" 2>"$out/translate.log"
grep -E '^declare' "$out/buddy.ll" | sed 's/^/  /' | tee "$out/intrinsics.txt"

# ---- 2. two backends on the same buddy.ll ---------------------------------------------------
declare -A OBJ
for L in $leg; do
  case $L in
    buddy) bin="$BUDDY_BIN/buddy-llc";;
    ruyi)  [[ -x "$LLC" ]] || { echo "Ruyi llc not found at $LLC (set RUYI_LLC)" >&2; exit 2; }; bin="$LLC";;
    *) echo "unknown leg $L" >&2; exit 2;;
  esac
  mkdir -p "$out/$L"
  "$bin" -filetype=obj -mtriple=riscv64 -target-abi=lp64d -mattr=$MATTR -verify-machineinstrs "$out/buddy.ll" -o "$out/$L/target.o" >"$out/$L/llc.log" 2>&1 || { echo "FAIL $L llc" | tee -a "$out/$L/llc.log"; continue; }
  "$bin" -filetype=asm -mtriple=riscv64 -target-abi=lp64d -mattr=$MATTR -verify-machineinstrs "$out/buddy.ll" -o "$out/$L/target.s" >>"$out/$L/llc.log" 2>&1 || true
  OBJ[$L]="$out/$L/target.o"
done
[ ${#OBJ[@]} -gt 0 ] || { echo "no backend produced an object"; exit 2; }

# ---- 3. judge program: unchanged case_recipe.py, with the target pinned to m0 and one line replaced ----
python3 "$lab/pin_abi.py" "$case_json" "$out/case_pinned.json" 2>"$out/pin.log"; cat "$out/pin.log"
mkdir -p "$out/native"
python3 "$isa/case_recipe.py" "$out/case_pinned.json" "$out/native"
# replace the target .4byte with a call; keep the label so the checker still sees ztt_target
python3 - "$out" <<'PY'
import re, sys
from pathlib import Path
out = Path(sys.argv[1])
s = (out / "native/case.S").read_text()
m = re.search(r'(\.globl ztt_target\nztt_target:\n)(\.4byte 0x[0-9a-f]+ # [a-z0-9.]+)\n', s)
assert m, "target instruction not found"
# The framework's case.S assumes ra survives from entry to the final `ret` (no calls in between).
# Our call clobbers ra, so save/restore it with a scratch that case.S does not use at the target:
# t2 is free here (it is reloaded right after ztt_target with `la t2, state_N`).
s = s[:m.start()] + m.group(1) + "addi sp, sp, -16\n sd ra, 0(sp)\ncall ztt_native_target\n ld ra, 0(sp)\n addi sp, sp, 16\n" + s[m.end():]
(out / "native/case.S").write_text(s)
# the C checker never touches ztt_native_target (the call sits in case.S); nothing to add there
PY

# ---- 4. link + run each leg ------------------------------------------------------------------
runtime="$AME_GEM5/example/common"
llvm_bin=$(dirname "$(readlink -f "$RUYI_CLANG")")
status=0
for L in "${!OBJ[@]}"; do
  o="$out/$L"
  "$RUYI_CLANG" --target=riscv64-unknown-elf -march=rv64gc -mabi=lp64d -mcmodel=medany -O2 -g -ffreestanding -fno-builtin \
      -ffunction-sections -fdata-sections -DCASE_CUSTOM -Wall -Wextra -Werror -I"$runtime/include" -I"$isa" \
      "$runtime/crt0.S" "$runtime/runtime.c" "$isa/main.c" "$isa/trap.S" "$out/native/case.S" "$out/native/case.c" \
      "$o/target.o" -nostdlib -static --ld-path="$llvm_bin/ld.lld" -Wl,-T,"$runtime/link.ld" -Wl,--gc-sections -Wl,--build-id=none \
      -o "$o/program.elf" >"$o/build.log" 2>&1 || { echo "FAIL $L link"; tail -8 "$o/build.log"; status=2; continue; }
  "$llvm_bin/llvm-objdump" -d "$o/program.elf" >"$o/program.dis" 2>/dev/null || true
  timeout "${ZTT_TIMEOUT:-60s}" "${GEM5_BIN:-$AME_GEM5/build/RISCV/gem5.opt}" -d "$o/m5out" --debug-flags=Exec --debug-file=exec.log \
      "$AME_GEM5/example/ame_config.py" --cpu minor --mem-size 128MiB --cmd "$o/program.elf" >"$o/run.log" 2>&1 || true
  if grep -q '^PASS case' "$o/run.log"; then echo "PASS native/$L $(basename "$case_json")"
  else echo "FAIL native/$L $(basename "$case_json"): $(grep -m1 -E '^(FAIL|UNRESOLVED)|trap mcause' "$o/run.log")"; status=1; fi
done
echo "Artifacts: $out"
exit $status
