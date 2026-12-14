# Ztt v0.6 R1 指令 gem5 符合性测试

Ztt（Attached Matrix Extension）v0.6 规范中 **R1 组 19 条指令**在 gem5 上的符合性测试套件。

| 组 | 指令 |
|---|---|
| 所有权 | `ame.acquire` `ame.release` |
| 类型状态 | `msettyp` `mgettyp` `asettyp` `agettyp` |
| 访存·加载 | `mls.1r` `mls.cm` `mls.rm` `mls.st` `mls.tst` |
| 访存·存储 | `mss.1r` `mss.cm` `mss.rm` `mss.st` `mss.tst` |
| 清零 | `mzero.2d.m` `mzero.2d.acc` |
| 广播 | `mbcast.m.x` |

## 结论（截至 2026-12-14）

**没有发现 gem5 违反 Ztt v0.6 规范的行为。** 证据与归因见 [`docs/03_探针实测结果.md`](docs/03_探针实测结果.md) §5。

| 用例来源 | 数量 | gem5 结果 | 明细 |
|---|---:|---|---|
| 覆盖引导生成器，基础 | 228 | 228 PASS | 首轮 215 PASS / 6 FAIL；6 个 FAIL 是生成器编码 bug（见下），修复后重跑 12/12 PASS；12-14 补齐 7 个非 word stride 用例，7/7 PASS |
| 覆盖引导生成器，packed（fp16 / bf16 / int8） | 36 | 36 PASS | `results/summary_packed36.txt` |
| 变异测试，equiv | 44 | 44 PASS | `results/mut_verdicts.json`（163）+ `results/mut_release_summary.txt`（12-14 新增 3 个 release 变异体） |
| 变异测试，semantic | 83 | 83 PASS | 同上 |
| 变异测试，illegal | 39 | 39 PASS | 同上 |
| 人工基线 + 变化例 | 34 | 34 PASS | `results/summary_seeds34.txt` |
| 规范模糊点专项探针 | 69 | 全部归因 | 见 `docs/03` §1、§4 |

合计 **564 个用例**在 gem5 上执行，当前状态下 0 FAIL、0 INCONCLUSIVE。

另有 **Native 路线**（MLIR → 编译 → 链接 → gem5，同事流程图的最底框）：34 个人工种子 × 2 腿（buddy-llc / Ruyi llc）= **68 次运行全部 PASS**，见 [`docs/06` §7](docs/06_buddy_v0.1.9_intrinsic对照.md) 和 `results/native_summary_20261209.txt`。

关于基础 221 的 6 个 FAIL：`gen_variant.py` 的 `gen_acquire` 曾把描述符放进 a0，但指令编码写的是 `rs1=0`（读 x0，恒为 0 = 合法的 TRY 描述符），所以所有 BAD_DESC 用例在 gem5 上都返回 GRANTED。修复后 `rs1=11`、`rd=15`，12/12 PASS，其它 209 个用例逐字节不变。这个 bug 反过来确认了 gem5 的 `badDescriptor` 判定与规范 §5.3.1 逐项一致。首轮日志：`results/summary_base221.txt`；修复后：`results/summary_acq_fix.txt`。

gem5 实测支持的数据类型描述符：i32 `0x40000020`、u32 `0x20`、f32 `0x20300120`、**fp16 `0x14300110`、bf16 `0x20300110`**、int8 `0x40000008`（另 fp16_rtz、f32_rtz、i32_sat）。f64、custom bit 置位、保留位非零 → `amestatus.UN`。

## 方法

三种互补的用例来源，共用同一种 case JSON 格式，跑在同一个未修改的 gem5 框架（`isa/run.sh`）上：

1. **人工基线 + 变化例**（`isa/cases_r1/`）—— 每条指令的基线，同时是变异器的种子
2. **覆盖引导随机生成**（`isa/gen_variant.py`）—— 借鉴 RVISmith（CCS 2025）：约束表 → 维度矩阵 → 每个维度值至少命中一次 → agnostic 状态模型只对良定义目标发预期。`--packed N` 额外生成 fp16/bf16/int8 用例
3. **变异测试**（`isa/mutate.py`）—— 借鉴 MutaKernel_v2：以 case JSON 为种子，按三类先验做变异：
   - **equiv**：规范直接证明结果不变，判定 `actual_mut == actual_seed`，**不依赖预期值算对**
   - **semantic**：结果按规范公式改变，预期由纯函数从种子推导
   - **illegal**：必须 trap 或置 UN

预期值的独立复算：`tools/layout_model.py` 是 §2.6 内存布局的另一套实现，与两个生成器零共享代码。

详见 [`docs/02_方法论与变异方案.md`](docs/02_方法论与变异方案.md)。

## 目录

```
.
├── README.md
├── HANDOFF_20261208.md         交接摘要：做了什么、没做什么、下一步
├── .gitattributes              全仓库 LF
├── isa/                        运行框架 + 生成器 + 人工种子（43 个文件）
│   ├── run.sh                  用法：bash isa/run.sh case <json>
│   ├── case_recipe.py          case JSON → 汇编 + 检查程序
│   ├── encode.py instructions.csv main.c trap.S case_checks.h
│   ├── gen_variant.py          覆盖引导生成器
│   ├── mutate.py               变异器
│   ├── gen_native.py           Native 路线：case JSON → typed MLIR
│   └── cases_r1/               人工用例 34 个：顶层 15 个基线，var/ 19 个变化例
├── cases_gen/                  生成器输出（266 个文件）
│   ├── <insn>_NN_<ok|un>.json  228 个基础用例（含 7 个非 word stride，12-14 补齐）
│   ├── <insn>_packedNN_<type>.json   36 个 packed 用例
│   ├── manifest.json           每个用例的指令、维度取值、outcome
│   └── probes.json             空列表（非 word stride 采样点已全部转为正式用例）
├── cases_mut/                  变异器输出（167 个文件）
│   ├── <seed>__<op>__<n>__<prior>.json   166 个变异体（含 12-14 新增 3 个 release）
│   └── manifest.json           种子、算子、变异位置、先验、说明
├── native/                     Native 路线（MLIR → gem5 端到端）
│   ├── run.sh                  用法：bash native/run.sh case <json>（双腿编译 + gem5 判定）
│   └── pin_abi.py              把目标操作数钉到 XAME ABI 位置（m0/acc0/a0/a1）
├── docs/                       6 篇文档
│   ├── 01_R1指令良定义约束表.md          逐条对照规范 + 14 个模糊点及实测
│   ├── 02_方法论与变异方案.md            方法、算子表、判定规则、踩过的坑
│   ├── 03_探针实测结果.md                探针归因
│   ├── 04_RVISmith方法论学习笔记.md
│   ├── 05_MutaKernel_v2_分析与迁移方案.md
│   └── 06_buddy_v0.1.9_intrinsic对照.md  Buddy v0.1.9 编译链定位：19 条全部编译到汇编（留档）
├── tools/                      独立验证与证据
│   ├── layout_model.py         独立的 §2.6 内存布局模型
│   ├── crosscheck.py           生成用例预期值的独立复算
│   ├── crosscheck_mut.py       变异体预期值的独立复算
│   ├── probes/                 规范模糊点探针脚本 + 23 个 gem5 原始日志
│   └── native_r1/              Buddy/Ruyi 两侧的原始证据（MLIR、LLVM IR、汇编、XAME 定义）
└── results/                    运行结果（9 个文件）
    ├── summary_base221.txt     221 基础用例逐个判定（修复 acquire 之前）
    ├── summary_acq_fix.txt     修复后 12 个 acquire 用例
    ├── summary_stride7.txt     7 个非 word stride 用例（12-14 补齐）
    ├── summary_packed36.txt    36 个 packed 用例
    ├── summary_seeds34.txt     34 个人工用例（含每条判定的时间与来源）
    ├── native_summary_20261209.txt   Native 路线 34 种子 × 2 腿，全部 PASS
    ├── mut_verdicts.json       变异体逐个判定（12-07 的 163 个；12-14 新增 3 个见 mut_release_summary.txt）
    ├── mut_release_summary.txt 3 个 release 变异体判定（12-14 补齐）
    └── mut_report.txt          变异判定汇总
```

## 覆盖情况

**生成器（`cases_gen/`，264 个用例，19 条指令全部覆盖）**

| 维度 | 取值（出现次数） |
|---|---|
| 数据类型 | i32 72、u32 41、f32 41、unset 38、fp16 12、bf16 12、int8 12 |
| stride（`.st/.tst`） | 1、2、3、4、8、12、16、20、24、28、32、36、40、48、64（非 word 倍数 1/2/3 已于 12-14 补齐完整预期） |
| 寄存器 | m0–m29（m30/m31 留作 read-back）、acc0–acc3 |
| outcome | ok 235（精确预期）、un 29（预期 UN=1 且目的不变） |

逐用例的维度取值见 `cases_gen/manifest.json`。

**变异器（`cases_mut/`，166 个变异体，34 个种子）**

34 个算子，覆盖 19 条指令（12-14 新增 REL-1/REL-2 后 **`ame.release` 不再是空白**：3 个 equiv 变异体，判定见 `results/mut_release_summary.txt`）。

3 个算子注册了但本次没有产出：TYP-2、BC-7、BC-9 —— 它们需要的种子形态在 `isa/cases_r1` 里不存在（详见 `docs/02` §8.5）。

## 复现

```bash
# 服务器环境；在 isa/ 目录下
source ~/.ame_test_env.sh

python3 gen_variant.py --out /tmp/cases_gen --count 12 --packed 6       # 264 个生成用例
python3 mutate.py   --seeds cases_r1 --out /tmp/cases_mut --per-op 2     # 166 个变异体

for f in /tmp/cases_gen/*.json; do bash run.sh case "$f"; done           # 运行
python3 mutate.py --run /tmp/cases_mut --results /tmp/mut_res            # 变异：跑 + 判定
python3 mutate.py --judge /tmp/cases_mut /tmp/mut_res                    # 从日志重判
python3 ../tools/layout_model.py <log 目录>                              # 独立模型比对
```

`gen_variant.py` 和 `mutate.py` 是确定性的（固定随机种子），同样的种子会生成同样的用例。

环境：gem5 `AME_gem5-ztt-v0.6-dev`（25.1.1.1-dev），profile N=4 / UDS=32 / 32 M / 4 Acc，`riscv64-unknown-elf-gcc 14.2.0`。

## 已知的覆盖缺口

- **packed + column-major**（`mls.cm`/`mss.cm` + fp16/bf16/int8）：规范 §2.6.1 没给段内位偏移公式，gem5 未测；两个生成器都明确排除
- **mbcast → fp16/bf16 的转换**：BC-7/9 只做了 f32 目的
- **BOUNDED_WAIT 的 TIMEOUT 路径**：需要多 hart 竞争，当前框架测不了；`ame.release` 的 illegal/semantic 变异形态原理上构造不出（见 `docs/02` §8.5）
- **框架限制**（不改框架做不到的）：base 非对齐 trap、setup 阶段 UN≠0、UN 清零、标量采样时机；release 用例不能断言 `amestatus`（§5.2 未持有时访问必 trap，见 `results/mut_release_summary.txt`）

## 可向规范组反馈的点

- **§2.6** 未明确段地址（非 base）是否需要对齐；gem5 不检查
- **§6.119 vs §2.4.4**：`msettyp` 对非法描述符是写入还是置 UN，两处表述有张力；gem5 置 UN 且 Md 保持原值
- **§2.6.1** packed + column-major 未给段内位偏移公式

## 附：Buddy 侧（编译链）的中间层定位

本仓库的主体是 **gem5 的架构测试**，走直接指令路线，不经过 buddy-mlir。但按 11-25 组会的范围决定，R1 组还承担一项留档职责：**记录 MLIR → gem5 链路的中间层断点**。

`docs/06_buddy_v0.1.9_intrinsic对照.md` 是这项职责在 buddy **v0.1.9** 上的结论（v0.1.2 的定位见 `docs/03` 和原 `dialect命令留档.md`）。核心事实：

- **Buddy v0.1.9 → LLVM IR → 汇编，R1 的 19 条指令全部走通**。官方 release 的 `buddy-llc` 对 Buddy 自己 `--lower-ame` 发出的 IR，用 `-mattr=+m,+xame,+xame-gem5` 编译，19/19 生成正确的 Ztt 指令；指令字与规范编码表逐位一致（5 条抽样）
- **端到端已跑通（2026-12-09）**：`native/run.sh` 把 Native ELF 接进未修改的判定框架，34 个种子 × 2 腿（buddy-llc / 新构建的 Ruyi llc `163d6a75`）= 68 次运行全部 PASS（`results/native_summary_20261209.txt`）。XAME ABI 实测：矩阵/累加器在函数边界走 m0/acc0，标量走 a0/a1；`native/pin_abi.py` 负责把种子操作数钉到 ABI 位置
- 11-25 报告里的断点 A（`buddy.*` vs `ztt.*` intrinsic 名字不一致）在 v0.1.9 已经消除
- `buddy-llc` **就是 Ruyi LLVM 的 `llc`**（CMakeLists 只是复制改名），Buddy 的 LLVM 子模块锁定在 Ruyi `163d6a75`，与同事的 `toolchain-lock.json` 一致；服务器上 `163d6a75` 已重新构建（`~/src/ruyi-build-163d6a75`），旧版 `4c96d4ccc` 保留未动

证据：`tools/native_r1/buddy_v0.1.9/`（19 条 MLIR 原文 + `buddy.ll` + `llc_out/` 19 份汇编）、`tools/native_r1/xame_163d6a75/`（Ruyi XAME 后端的 intrinsic/指令/特性定义）、`tools/native_r1/ruyi_frontend_4c96d4ccc/`（旧版 Ruyi 的 12 条 C 原文 + `.ll`，历史对照）、`tools/native_r1/abi_probe/`（ABI 实测）。
