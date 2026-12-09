#!/bin/bash
# acquire rd sweep: observe the value written to rd by ame.acquire, for every rd in the X register file
# (except those the framework/runtime needs: a0-a5 are ABI args/temporaries handled by the framework,
#  sp/gp/tp/ra we skip).  We read rd via mbcast into m30 AFTER the acquire, in 'after'.
source ~/.ame_test_env.sh >/dev/null 2>&1
cd ~/AME_Dialect_* || exit 1
R=/tmp/probe_acquire_rd; rm -rf $R; mkdir -p $R
I32="0x40000020"
for rd in 5 6 7 8 9 10 15 20 25 28 29 30 31; do
  python3 - "$R/rd$rd.json" "$rd" <<'PY'
import json, sys
p, rd = sys.argv[1], int(sys.argv[2])
case = {
  "instruction": "msettyp", "fields": {"md": 3, "rs1": 10}, "acquire": False,
  "registers": {"a0": 0, "a2": "0x40000020"},
  "before": [
     ["ame.acquire", {"rd": rd, "rs1": 0}],
     ["msettyp", {"md": 30, "rs1": 12}],
  ],
  "after": [["mbcast.m.x", {"md": 30, "rs1": rd, "rs2": 12}]],
  "expect": {"m30": ["0x1"] * 16},
}
json.dump(case, open(p, "w"))
PY
  ZTT_RESULTS=$R timeout 120 bash isa/run.sh case "$R/rd$rd.json" > "$R/rd$rd.log" 2>&1
  rc=$?
  res=$(grep -E '^(PASS|FAIL|UNRESOLVED)' "$R/rd$rd.log" | head -1 | cut -c1-40)
  act=$(grep -E 'ACTUAL m30' "$R/rd$rd.log" | head -1 | awk '{print $3}' | cut -c1-18)
  printf "rd=%-2s rc=%s  %-28s m30[0]=%s\n" $rd $rc "$res" "$act"
done

echo
echo "=== exec.log around ame.acquire for rd=6 and rd=7 (what was in a6/a7 before, what after) ==="
for rd in 6 7; do
  D=$(grep -oE 'Artifacts: \S+' "$R/rd$rd.log" | awk '{print $2}')
  echo "--- rd=$rd  $D"
  grep -n 'ame.acquire' "$D/m5out/exec.log" | head -2 | cut -c1-160
  LN=$(grep -n 'ame.acquire' "$D/m5out/exec.log" | head -1 | cut -d: -f1)
  [ -n "$LN" ] && sed -n "$((LN-6)),$((LN+3))p" "$D/m5out/exec.log" | cut -c1-170
done
