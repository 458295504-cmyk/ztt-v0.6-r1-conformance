# Buddy v0.1.9 evidence (official release 100cd561)

每个 `r1_native_<insn>.mlir` 是只含一条目标操作的最小 typed MLIR（i32 4x4）；
`r1_native_<insn>.ll` 是 `buddy-opt --lower-ame ... ` + `buddy-translate --buddy-to-llvmir` 的产物，
`declare` 行就是 Buddy 为该指令发出的 intrinsic 签名（见 docs/06 §2）。
`_all_19_mlir_forms.txt` 是 19 个 MLIR 原文合在一起的可读版。