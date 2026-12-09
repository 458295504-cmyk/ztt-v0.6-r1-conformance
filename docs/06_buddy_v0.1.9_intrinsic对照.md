# R1 19 条指令：Buddy v0.1.9 编译链中间层定位（2026-12-08，第二版）

> 性质：**中间层定位留档**，供合作研究院对接。按 11-25 组会决定，编译链是否畅通不作为 R1 的测试项，本文件只记录两侧实际发出什么、编译到哪一步。
> 环境：buddy-mlir **v0.1.9**（官方 release，`archive_sha256 e90bcab4…`，源码提交 `100cd561`）。Ruyi LLVM 分两个版本讨论：服务器现装的 `4c96d4ccc`（11 月指派包）和同事锁定的 `163d6a75`。
> **本版更正了第一版的核心结论**：第一版用 `4c96d4ccc` 代表 Ruyi 侧，得出"签名全部对不上、7 条无内建"。实际 Ruyi 后端在 `163d6a75` 被整体重写并改名为 XAME，与 Buddy v0.1.9 协同设计、签名完全一致。第一版的对照表只对旧版本成立，保留在 §6 作为历史记录。

## 1. 一句话

**Buddy v0.1.9 → LLVM IR → 汇编，在 R1 的 19 条指令上全部走通；2026-12-09 起端到端（链接 → gem5 → Golden 判定）也跑通：34 个种子 × 2 腿 = 68 次运行全部 PASS（§7）。** 官方 release 的 `buddy-llc` 对 Buddy 自己 `--lower-ame` 发出的 IR，用 `-mattr=+m,+xame,+xame-gem5` 编译，**19/19 生成正确的 Ztt 指令**，指令字与规范编码表逐位一致。11-25 报告里的断点 A（`buddy.*` vs `ztt.*` 名字不一致）在 v0.1.9 已经消除。

第一版卡住我们环境的问题（服务器 Ruyi LLVM 是旧版 `4c96d4ccc`）已解决：`163d6a75` 已在服务器重新构建（`~/src/ruyi-build-163d6a75`），旧版保留不动。

## 2. 关键事实链（全部有服务器实测支撑）

| # | 事实 | 证据 |
|---|---|---|
| 1 | Buddy v0.1.9 `--lower-ame` 发出 `llvm.riscv.ztt.*`，19 条全部成功到 `buddy.ll` | `tools/native_r1/buddy_v0.1.9/r1_native_*.ll` |
| 2 | `buddy-llc` **就是 Ruyi LLVM 的 `llc`**：`tools/buddy-llc/CMakeLists.txt` 只是 `cmake -E copy` LLVM 的 llc 再改名 | GitHub `100cd561/tools/buddy-llc/CMakeLists.txt` |
| 3 | Buddy 的 LLVM 子模块锁定在 `163d6a75` | GitHub `100cd561/.gitmodules`（url = `RuyiAI-Stack/llvm-project`，branch `riscv`）+ 子模块 sha |
| 4 | `163d6a75` 的 RISCV 后端有 `xame` / `xame-gem5` 两个特性；`xame-gem5` = "4x4 squares, 32 M and 4 ACC registers" = 我们 gem5 的 profile | `RISCVFeatures.td:1459-1470` |
| 5 | `163d6a75` 的 intrinsic 表 `IntrinsicsRISCVXAME.td` 与 Buddy 发出的签名**逐条一致** | §3 |
| 6 | 用 `-mattr=+m,+xame,+xame-gem5` 跑官方 release 的 `buddy-llc`，19/19 OK | `tools/native_r1/buddy_v0.1.9/llc_out/*.s` |
| 7 | 编译出的 Ztt 指令字与规范编码表一致（5 条抽样） | §4 |
| 8 | **我们的 Ruyi 是 `4c96d4ccc`**：没有 XAME 文件（有旧的 `Ztt` 命名后端），`ruyi-build` 没构建 `llc` | `~/src/ruyi-llvm`，`ls ruyi-build/bin` |

昨天 `buddy-llc` 报 `ZTT matrix values require xame` 不是工具链问题，是**我用了上周的 `-mattr=+m,+v,+buddyext`**。

## 3. `163d6a75` 的 intrinsic ABI 与 Buddy v0.1.9 对照

`IntrinsicsRISCVXAME.def` 用一个紧凑签名串描述每条指令：`M` = matrix，`A` = accumulator，`X` = XLEN 整数，`P` = 指针。第一个字母是返回类型，其余是参数。

| 指令 | Buddy `--lower-ame` 发出 | `163d6a75` XAME 定义 | 签名串 | 一致 |
|---|---|---|---|---|
| `ame.acquire` | `(i64)` → `i64` | `[anyint]`, `[anyint]` | `XX` | ✓ |
| `ame.release` | `()` → void | `[]`, `[]` | （空） | ✓ |
| `msettyp` | `(MAT, i64)` → `MAT` | `[matrix]`, `[matrix, anyint]` | `MX` | ✓ |
| `mgettyp` | `(MAT)` → `i64` | `[anyint]`, `[matrix]` | `XM` | ✓ |
| `asettyp` | `(ACC, i64)` → `ACC` | `[acc]`, `[acc, anyint]` | `AX` | ✓ |
| `agettyp` | `(ACC)` → `i64` | `[anyint]`, `[acc]` | `XA` | ✓ |
| `mls.1r` | `(MAT, ptr)` → `MAT` | `[matrix]`, `[matrix, ptr]` | `MP` | ✓ |
| `mls.cm` | `(MAT, ptr)` → `MAT` | `[matrix]`, `[matrix, ptr]` | `MP` | ✓ |
| `mls.rm` | `(MAT, ptr)` → `MAT` | `[matrix]`, `[matrix, ptr]` | `MP` | ✓ |
| `mls.st` | `(MAT, ptr, i64)` → `MAT` | `[matrix]`, `[matrix, ptr, anyint]` | `MPX` | ✓ |
| `mls.tst` | `(MAT, ptr, i64)` → `MAT` | `[matrix]`, `[matrix, ptr, anyint]` | `MPX` | ✓ |
| `mss.1r` | `(MAT, ptr)` → void | `[]`, `[matrix, ptr]` | `MP` | ✓ |
| `mss.cm` | `(MAT, ptr)` → void | `[]`, `[matrix, ptr]` | `MP` | ✓ |
| `mss.rm` | `(MAT, ptr)` → void | `[]`, `[matrix, ptr]` | `MP` | ✓ |
| `mss.st` | `(MAT, ptr, i64)` → void | `[]`, `[matrix, ptr, anyint]` | `MPX` | ✓ |
| `mss.tst` | `(MAT, ptr, i64)` → void | `[]`, `[matrix, ptr, anyint]` | `MPX` | ✓ |
| `mzero.2d.m` | `(MAT)` → `MAT` | `[matrix]`, `[matrix]` | `M` | ✓ |
| `mzero.2d.acc` | `(ACC)` → `ACC` | `[acc]`, `[acc]` | `A` | ✓ |
| `mbcast.m.x` | `(MAT, i64, i64)` → `MAT` | `[matrix]`, `[matrix, anyint, anyint]` | `MXX` | ✓ |

## 4. buddy-llc 生成的指令字 vs 我们的编码表

用 `isa/encode.py`（规范 v0.6 编码表 `instructions.csv`）独立算出指令字，与 `buddy-llc -filetype=obj` 产出的 ELF 第一个字比对：

| 指令 | 汇编 | ELF 里的字 | `encode.py` | |
|---|---|---|---|---|
| `msettyp` | `msettyp m0, a0` | `0xa235002b` | `0xa235002b` | MATCH |
| `mgettyp` | `mgettyp a0, m0` | `0xa220052b` | `0xa220052b` | MATCH |
| `ame.acquire` | `ame.acquire a0, a0` | `0xa495052b` | `0xa495052b` | MATCH |
| `mzero.2d.m` | `mzero.2d.m m0` | `0xa600802b` | `0xa600802b` | MATCH |
| `mbcast.m.x` | `mbcast.m.x m0, a1, a0` | `0xb0a5802b` | `0xb0a5802b` | MATCH |

这意味着：**编译器产物可以直接作为直接指令测试的输入**，不需要经过任何指令名/编码转换。

寄存器分配观察：单操作函数里矩阵都落在 `m0`、累加器落在 `acc0`，指针和标量按 ABI 落在 `a0`/`a1`/`a2`。

## 5. 对同事流程的解读

同事的流程图里 Buddy Native 和 Ruyi Native 两条腿分别用 `buddy-llc` 和 `ruyi-build/bin/llc`。按事实 2 和 3，**这两个是同一个 LLVM 源码（`163d6a75`）的两个构建**，不是两个独立后端。他的文档 §8 已经指出"双后端结果一致不代表语义正确"，这里补充一个更具体的原因：两条腿在后端层面是同一份代码，差分只在"构建方式"（release 预编译 vs 本地构建）上有意义。

真正独立的 oracle 是他的**独立 Golden** 和**直接指令路线**——这两样我们都有，而且我们的直接指令路线是 554 个用例验证过的。

## 6. 历史：第一版对照（Ruyi `4c96d4ccc`，服务器现装版本）

服务器上的 `4c96d4ccc` 比 `163d6a75` 早，RISCV 后端还是旧的 `Ztt` 命名（`RISCVInstrInfoZtt.td`、`RISCVZttISelLowering.cpp`），没有 XAME 文件。它和 Buddy v0.1.9 的对照结果：

| 情况 | 数量 | 指令 |
|---|---:|---|
| 完全一致 | 2 | `ame.acquire` `ame.release` |
| 名字后缀 + 参数个数都不同 | 11 | `mls.{cm,rm,st,tst}` `mss.{cm,rm,st,tst}` `mzero.2d.{m,acc}` |
| `4c96d4ccc` 没有内建 | 6 | `msettyp` `mgettyp` `asettyp` `agettyp` `mls.1r` `mss.1r` |

差异的根因是旧版 Ruyi 的建模方式：矩阵是 1×1 `target("riscv.ztt.m.i32", i32, 32, 1, 1)`，描述符作为 `immarg` 编进每条 load/store。证据保留在 `tools/native_r1/ruyi_frontend_4c96d4ccc/`（12 条 C 原文 + `.ll`）。

**这组数字只说明 `4c96d4ccc` 过时，不说明 Ruyi 与 Buddy 不兼容。**

## 7. 端到端：Native 路线已跑通（2026-12-09）

12-09 把本节第一版列出的全部缺口补齐，Native 路线（同事流程图的最底框）在 34 个人工种子上端到端跑通：

| 步骤 | 现状 |
|---|---|
| case.json → typed MLIR | ✓ `isa/gen_native.py`（每条指令一个模板） |
| MLIR → `buddy.ll` | ✓ `buddy-opt --lower-ame` + `buddy-translate` |
| `buddy.ll` → 目标文件/汇编（Buddy Native 腿） | ✓ 官方 release `buddy-llc`，`-mattr=+m,+xame,+xame-gem5` |
| `buddy.ll` → 目标文件/汇编（Ruyi llc 腿） | ✓ 新构建的 Ruyi `llc`（`163d6a75`，`~/src/ruyi-build-163d6a75`；旧版 `4c96d4ccc` 保留未动） |
| 链接成 ELF | ✓ Ruyi clang/lld（`163d6a75`），crt0/runtime/检查程序与直接路线完全相同 |
| gem5 运行 + Golden 判定 | ✓ `native/run.sh`：判定程序由未修改的 `isa/case_recipe.py` 生成，只把目标指令的 `.4byte` 换成 `call ztt_native_target` |

**结果：34 个种子 × 2 腿 = 68 次运行全部 PASS**（`results/native_summary_20261209.txt`）。两腿的汇编逐字节相同——同一 LLVM 源（`163d6a75`）的两次构建，与 §5 的解读一致。

### 7.1 关键 ABI 事实（`tools/native_r1/abi_probe/` 实测）

- 矩阵是 SSA 值 `target("riscv.ztt.matrix", i32, 4, 4)`，后端分配物理寄存器；**函数边界上矩阵走 `m0`、累加器走 `acc0`**，边界上不发出任何搬运代码
- 标量/指针参数按 C ABI 走 `a0`、`a1`…；标量返回值走 `a0`
- MLIR 层**不能**钉死物理寄存器，所以 Native 路线要求目标操作数落在 ABI 位置

### 7.2 `native/pin_abi.py`：把种子的目标操作数钉到 ABI 位置

直接路线的种子可以把操作数放在任意寄存器（如 `msettyp` 的描述符在 a1、目标可以是 acc2）。`pin_abi.py` 对 case.json 做三种等价变换：

1. **矩阵目标**：`m<k>` ↔ `m0` 全表交换（types/tiles/expect/before/after；m30/m31 读出寄存器不换）
2. **累加器目标**：`acc<k>` ↔ `acc0` 全表交换
3. **标量操作数**：把 rs1/rs2 的设置值**镜像**进 a0/a1——镜像而非移动，`after` 辅助指令仍读原寄存器（如 `msettyp` 种子的 `after` mbcast 仍从 a1 取描述符）

变换不改变指令语义，Golden 不动；两条路线仍只差一条指令。

### 7.3 首轮 8 个 FAIL 的归因（全部是 Native 适配层问题，非 gem5/编译器问题）

首跑 26/34，8 个 FAIL 在双腿上完全一致，全部归因于旧版 `pin_m0.py` 只钉 m 寄存器、没处理 acc 和标量位置：

| 用例 | 根因 | 修法 |
|---|---|---|
| `msettyp`、`msettyp.md4`、`asettyp`、`asettyp.acc2` | 描述符在 a1，Native 函数从 a0 读 → 脏描述符 → UN=1 | 镜像 a1→a0 |
| `agettyp`、`agettyp.acc2`、`mzero2d.acc.var` | 目标是 acc1/acc2，Native 函数操作 acc0（未设置类型） | acc 交换 |
| `ame.acquire.badesc` | 描述符在 a1（rs1=11），a0 恰为合法值 → 假 GRANTED(1)，预期 BAD_DESC(8) | 镜像 a1→a0 |

修复后 **34/34**。8 个 FAIL 在两条腿逐字一致，也再次印证 §5：两条腿是同一个后端。

### 7.4 复现（Native 路线）

```bash
source ~/.ame_test_env.sh
export RUYI_LLC=~/src/ruyi-build-163d6a75/bin/llc
export RUYI_CLANG=~/src/ruyi-build-163d6a75/bin/clang
bash native/run.sh case isa/cases_r1/msettyp.json        # 单条，双腿
NATIVE_LEG=buddy bash native/run.sh case <case.json>     # 只跑 Buddy Native 腿
```

## 8. 复现

```bash
source ~/.ame_test_env.sh
B=$BUDDY_BIN
LOWER="--lower-ame --convert-linalg-to-loops --lower-affine --convert-scf-to-cf --expand-strided-metadata --lower-affine --convert-cf-to-llvm --convert-arith-to-llvm --convert-math-to-llvm --convert-func-to-llvm --finalize-memref-to-llvm --reconcile-unrealized-casts"
M=tools/native_r1/buddy_v0.1.9

# 1) MLIR -> LLVM IR
$B/buddy-opt $M/r1_native_mls.rm.mlir $LOWER -o /tmp/l.mlir
$B/buddy-translate --buddy-to-llvmir /tmp/l.mlir -o /tmp/buddy.ll
# 2) LLVM IR -> 汇编（关键：xame 特性）
$B/buddy-llc -filetype=asm -mtriple=riscv64 -target-abi=lp64 -mattr=+m,+xame,+xame-gem5 -verify-machineinstrs /tmp/buddy.ll -o /tmp/out.s
grep mls.rm /tmp/out.s        # -> mls.rm m0, a2
```

## 9. 官方源码位置（同事提供，2026-12-08）

- Ruyi LLVM：https://github.com/RuyiAI-Stack/llvm-project
  - `163d6a75`：https://github.com/RuyiAI-Stack/llvm-project/tree/163d6a753b583aa6b216cd54da198e2769d249c6
  - `4c96d4ccc`（我们现装）：https://github.com/RuyiAI-Stack/llvm-project/tree/4c96d4ccc681202e1c845f5b65b73fc12c3e9d89
  - XAME 特性：`llvm/lib/Target/RISCV/RISCVFeatures.td`
  - XAME 指令：`llvm/lib/Target/RISCV/RISCVInstrInfoXAME.td`
  - XAME intrinsic：`llvm/include/llvm/IR/IntrinsicsRISCVXAME.td`、`IntrinsicsRISCVXAME.def`
- Buddy-MLIR：https://github.com/buddy-compiler/buddy-mlir
  - v0.1.9 源码：https://github.com/buddy-compiler/buddy-mlir/tree/100cd561b3fd817044f33aa7d235dd7413d49f03
  - `.gitmodules`（LLVM 子模块 → RuyiAI `riscv` 分支）、`tools/buddy-llc/CMakeLists.txt`
  - AME Dialect 示例：`examples/AMEDialect`
- AME_gem5：https://github.com/OpenXiangShan/AME_gem5/tree/6677b2c8f6e76363050427009d47c5481f9e53bf
