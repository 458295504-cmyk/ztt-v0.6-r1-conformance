source ~/.ame_test_env.sh >/dev/null 2>&1
cd ~/AME_Dialect_* || exit 1
R=/tmp/probe_md_keep; rm -rf $R; mkdir -p $R
run() {
  echo "--- $1"
  ZTT_RESULTS=$R timeout 120 bash isa/run.sh case "$R/$1.json" > "$R/$1.log" 2>&1
  echo "rc=$?"
  grep -E '^(PASS|FAIL|UNRESOLVED)' "$R/$1.log" | head -1 | cut -c1-120
  grep -E '^ACTUAL' "$R/$1.log" | cut -c1-160
}

cat > /tmp/mk_md_keep.py <<'PY'
import json, sys
R = sys.argv[1]
I32, U32, F32 = "0x40000020", "0x20", "0x20300120"

def case(name, pre_type, bad_desc, note):
    c = {"instruction": "msettyp", "fields": {"md": 3, "rs1": 11},
         "registers": {"a1": bad_desc},
         # m30 must be i32 for the mbcast read-back to be meaningful
         "types": {"m30": I32},
         "after": [["mgettyp", {"rd": 10, "ms1": 3}],
                   ["mbcast.m.x", {"md": 30, "rs1": 10, "rs2": 12}]],
         "registers_extra": None}
    del c["registers_extra"]
    if pre_type is not None:
        c["types"]["m3"] = pre_type
        c["tiles"] = {"m3": [0x1234] * 16}
        c["expect"] = {"m3": ["0x1234"] * 16, "m30": [pre_type] * 16, "amestatus": 1}
    else:
        # Md[3] is 0 from the acquire initial state; unsupported descriptor -> UN, Md must stay 0
        c["expect"] = {"m30": ["0x0"] * 16, "amestatus": 1}
    # rs2 of mbcast = a2 must hold the i32 descriptor for a clean read-back
    c["registers"]["a2"] = I32
    json.dump(c, open(f"{R}/{name}.json", "w"), indent=1)

# A: Md[3]=i32 beforehand, then an unsupported descriptor.  Spec 6.1.3: UN and no other
#    architectural state change -> Md[3] must still read i32.
case("A_md_i32_then_bad", I32, "0xffffffff", "expect Md stays i32")
# B: same but descriptor 0
case("B_md_i32_then_zero", I32, "0x0", "expect Md stays i32")
# C: Md[3]=u32 beforehand
case("C_md_u32_then_bad", U32, "0xffffffff", "expect Md stays u32")
# D: Md[3]=f32 beforehand
case("D_md_f32_then_bad", F32, "0xffffffff", "expect Md stays f32")
# E: control - a SUPPORTED descriptor after i32: Md becomes u32 (sanity of the read-back path)
c = json.load(open(f"{R}/A_md_i32_then_bad.json"))
c["registers"]["a1"] = U32
c["expect"] = {"m3": ["0x0"] * 16, "m30": [U32] * 16, "amestatus": 0}
json.dump(c, open(f"{R}/E_control_supported.json", "w"), indent=1)
# F: Md[3] never set (0), then bad descriptor -> Md stays 0
case("F_md_0_then_bad", None, "0xffffffff", "expect Md stays 0")
print("wrote A..F")
PY
python3 /tmp/mk_md_keep.py "$R"
for t in A_md_i32_then_bad B_md_i32_then_zero C_md_u32_then_bad D_md_f32_then_bad E_control_supported F_md_0_then_bad; do run $t; done
