# Upstream sources that explain why Buddy v0.1.9 and Ruyi 163d6a75 agree

Fetched 2026-12-08 via the GitHub API from the commits named in the colleague's toolchain-lock.json.

| file | from | why it matters |
|---|---|---|
| `buddy.gitmodules` | buddy-mlir `100cd561` `.gitmodules` | LLVM submodule = RuyiAI-Stack/llvm-project, branch `riscv` |
| `buddy-llc.CMakeLists.txt` | buddy-mlir `100cd561` `tools/buddy-llc/CMakeLists.txt` | buddy-llc is a copy of LLVM's llc |
| `RISCVFeatures.xame-slice.td` | Ruyi `163d6a75` `RISCVFeatures.td` lines 1450-1475 | defines `xame` and `xame-gem5` (4x4, 32 M, 4 ACC) |
| `IntrinsicsRISCVXAME.def` | Ruyi `163d6a75` | one signature string per Ztt mnemonic (M/A/X/P) |
| `IntrinsicsRISCVXAME.full.td` | Ruyi `163d6a75` | the Intrinsic definitions (138 intrinsics) |
| `RISCVInstrInfoXAME.td` | Ruyi `163d6a75` | instruction selection: 134 mnemonics |

Submodule pin at buddy `100cd561`: `163d6a753b583aa6b216cd54da198e2769d249c6` (same as the lock file).
