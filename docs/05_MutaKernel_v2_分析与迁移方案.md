# MutaKernel_v2 分析与迁移方案 — 面向 Ztt 矩阵扩展 R1 指令的 gem5 符合性测试

> 日期：2026-12-07
> 研究对象：`github.com/ZIYUANLI-star/MutaKernel_v2`，HEAD `693e407`（2026-11-13，"Prepare maintained MutaKernel tool source for backend adaptation"）
> 阅读范围：`README.md`、`docs/BACKEND_ADAPTATION.md`、`docs/Block{1,2,3,5}_*.md`、`docs/LEGACY_RESULT_VALIDITY.md`、`MutakernelV2/MutakernelV2方法修正/方法V2_{00,01,02,03,05,06,08}.md`、`src/mutengine/{fingerprint,fault_classes,static_equiv_rules,equivalent_detector}.py`、`src/mutengine/operators/base.py`、`src/validation/{oracle,executor,types}.py`、`src/experiments/contract.py`、`examples/validate_callable.py`
> 我方材料：`docs/01_R1指令良定义约束表.md`、`docs/04_RVISmith方法论学习笔记.md`、`docs/02_方法论与变异方案.md`、`isa/case_recipe.py`、`isa/gen_variant.py`、`isa/run.sh`、`isa/main.c`、`资料/Ztt-v0.6.pdf`（§2.3、§2.4、§2.6、§5.2、§5.3、§6.1、§6.31、§6.48、§6.64、§6.119、§6.142、§7.1）
>
> **诚实声明**：(1) 我**没有运行** MutaKernel 的任何代码（本机无 torch，且其算子只认 CUDA/Triton/PyTorch），所有关于它的描述来自源码与文档阅读。(2) §4.4 的 6 个探针 JSON 已通过 `case_recipe.build()` 的 dry-run（能生成汇编），但我**没有在 gem5 上跑**它们；描述符编码是规范推算，gem5 是否接受 fp16/bf16 未知。(3) 任务说明中"`ame.acquire` 的 rd≠5 时写回异常"未在我能看到的本地结果文档中找到记录，本文按"用户提供的未归档事实"处理。(4) 仓库中 `docs/Block*_*.md` 自称 "obsolete pilot protocol"，其数字不可引用；本文以 `方法V2_*` 文档和当前代码为准，差异处已注明（附 A）。

---

## 0. 一页结论

| 问题 | 结论 |
|---|---|
| MutaKernel_v2 是什么 | 面向 **LLM 生成的 GPU kernel**（CUDA/Triton/PyTorch）的"契约感知差分验证 + 变异探针 + 压力输入 + 反例搜索"工具。被测对象是 **PyTorch callable**，参考实现是 KernelBench 的 `Model` 类 |
| 与我们任务的匹配度 | **2 / 5**。核心管线（探针→三方差分→EMD 等价分级→FaultToStressMap）假设"有一个独立参考实现 + 被测是数值程序"；我们是"单一模拟器 + 规范文本"，没有参考模型可差分。**可借用的是方法论层面的 5 个纪律**（见 §1.7），**不可借用的是代码**（README 和 BACKEND_ADAPTATION.md 都明说不含 RISC-V/AME 后端） |
| 最值得借的东西 | ① 变异体 = **故障探针**而非验收对象（V2 铁律 R1）；② **三路差分 / 五值判定**（PASS/FAIL/INCONCLUSIVE + SPEC_VIOLATION 与 EXACT_DIVERGENCE 分离）；③ **先验等价标记**（`reduction_tail` / `:redundant`）和**静态等价规则**——这直接对应我们的 (a) 等价变异；④ **契约冻结先于观测**；⑤ **"PASS 永不写 correct"** 的措辞纪律 |
| 落地建议 | **新写 `mutate.py`**，以 `cases_r1/*.json` + `gen_variant.py` 输出为种子，做 **JSON 字段级变异**；不改 `case_recipe.py`（fp16/bf16 需要的只是 `TYPES` 表加两项 + 生成器用 `mls.1r` 预置 32 字节，`move_tile` 不需要动） |
| fp16 / bf16 描述符 | **FP16 = `0x14300110`，BF16 = `0x20300110`**（RNE、支持 Inf、支持 Denorm；推导过程见 §4.1，已用同一公式复现 i32/u32/f32 三个已知值） |

---

## 1. MutaKernel_v2 是什么

### 1.1 被测对象与核心流程

README 第 3-6 行和 55-57 行：MutaKernel 提供 "contract-aware differential validation, controlled mutation probes, stress-input construction, counterexample search, and reproducible experiment records"；"The existing implementation targets PyTorch callables and CUDA/Triton workloads. It does **not** contain a ready-made TileLang, RISC-V Tensor or AME backend."

它的世界里有三个程序：

| 角色 | 来源 | 作用 |
|---|---|---|
| **R**eference | KernelBench 任务定义里的 `Model` 类（PyTorch 标准实现） | oracle |
| **O**riginal | LLM 生成的、已被 KernelBench 验证通过的候选 kernel | **真正的待验证对象**（V2 铁律 R1） |
| **M**utant | 对 O 施加一个变异算子得到的程序 | **故障探针**（fault probe），用来度量"测试套件对这类故障的盲区" |

`方法V2_00` §1.2 明确了 V1 被拒后的立场转变：V1 把变异体当验收对象，审稿人认为概念混淆；V2 改为"变异体只是探针，任何模块不得把变异体当作验收目标"。

两种运行模式（`方法V2_00` §2.2）：

- **Mode A 离线审计**：契约冻结 → 生成探针（1,646 个）→ 基线执行 → RealismGuard → EMD 等价证据链 → 反例搜索引擎（三路差分）→ 人工审计 → 产出 **FaultToStressMap**（故障类 → 逃逸机制 → 已验证定向策略）。
- **Mode B 在线验证**：candidate + reference + 契约 + 预算 → 位点指纹（静态、零执行）→ 查 FaultToStressMap 选定向策略 → 两路差分 → PASS/FAIL/INCONCLUSIVE。**Mode B 不含任何变异生成**。

### 1.2 变异算子（16 个，4 类，1:1 映射故障类）

来源：`docs/Block1_MutOperators.md` §三、`src/mutengine/fault_classes.py`、`方法V2_03` §3.1。

| 类 | 算子 | 改什么 | 故障类 |
|---|---|---|---|
| A 通用算术 | `arith_replace` | `+↔-`、`*↔/` | F-ARITH |
| | `relop_replace` | `<↔<=`、`>↔>=`、`==↔!=` | F-RELOP |
| | `const_perturb` | 整数 ±1、浮点 ×1.01/×0.99，排除 0/1 和 GPU 配置行 | F-CONST |
| B GPU 并行 | `index_replace` | `program_id(N)` / `threadIdx.x` 换维度 | F-IDX |
| | `sync_remove` | 删 `tl.debug_barrier()` / `__syncthreads()` | F-SYNC |
| | `mask_boundary` | 边界收紧 `x<y → x<y-1`、`x>=y → x>y` | F-BOUND |
| | `launch_config_mutate` | grid 算式 `-1` | F-LAUNCH |
| C ML 数值 | `stab_remove` | 删 `x - max(x)` | F-STAB |
| | `epsilon_modify` | eps → 0 或 1e-2 | F-EPS |
| | `scale_modify` | 删 `1/` 或 `rsqrt()` | F-SCALE |
| | `init_modify` | `-inf/-FLT_MAX` → `0.0/-1e10` | F-INIT |
| | `acc_downgrade` | fp32 累加器 → fp16 | F-PREC-ACC |
| | `cast_remove` | 删 `.to()` / `static_cast<>` | F-CAST |
| | `reduction_reorder` | `sum(x)` → `sum(x[::-1])` | F-RED-ORD |
| D LLM 模式 | `broadcast_unsafe` | 删 `.expand()` / `.unsqueeze()` | F-BCAST |
| | `layout_assume` | 删 `.contiguous()` | F-LAYOUT |

**如何保证变异后程序可执行**：`Block1` §3.7 和 `base.py` 显示它用 AST（Python/Triton）+ 正则字符扫描（CUDA 字符串）双路径定位位点，`_replace_at_columns` 按精确列替换。编译失败的变异体标 **STILLBORN**，从 mutation score 分母剔除（`Block2` §3.6：`score = killed / (total - stillborn - equivalent)`）。它**不保证**可执行，而是把不可执行的分类出去。

**如何判定 bug**：编译通过 + 多轮随机输入下 `torch.allclose` 失败 → KILLED。`Block2` §3.4.2。

**先验等价标记**（`fault_classes.py` 第 47-50 行）：`node_type` 含 `reduction_tail`（sync 后只有 tid==0 读 shared[0]）或 `:redundant`（`static_cast<float>` 赋给 float 变量）的位点被标为"构造上等价"，在位点指纹里不计入 `fault_classes_present`。

### 1.3 Contract 是什么

`src/experiments/contract.py` + `方法V2_02`。一个版本化 JSON（schema 1.0），字段包括：每个张量参数的 `dtypes`、符号 `shape`（如 `["B", 512]`，B 有 min/max）、`value_domain`、`layouts`、`aliases`；`execution`（modes、backward、deterministic、repeat_count_max）；`oracle`（按 dtype 的 atol/rtol、equal_nan、require_dtype/device/layout）；`policy_bindings`。

三个纪律（`方法V2_02` §3.2）：
1. **冻结先于观测**：契约 hash 先于任何检测结果揭示，防"按结果改契约"；
2. **越界单列**：对只承诺 fp32 的任务测 fp16 允许执行，但结果永远标 `EXTENDED_CONTRACT_FAILURE`，不进主缺陷统计；
3. **planning 拒绝越权 case，运行期校验入参**。

### 1.4 Oracle 是什么

`src/validation/oracle.py` 的 `compare_outputs()`，六层比较（`方法V2_01` §3.4）：
1. 结构层：容器类型/长度/键集
2. 元数据层：shape、dtype、device、layout 完全一致，**不做隐式 cast**
3. 特殊值层：NaN/Inf 位置集合一致
4. 精确层：整数/布尔逐位相等；浮点在有效掩码上逐位比较 → 产出 `exact_equal`
5. 容差层：`torch.isclose`，容差来自契约的 dtype 感知表
6. 副作用层：比较调用后输入和模块状态

关键：`exact_equal` 与 `within_tolerance` **分开记录**（oracle.py 第 522-529 行，types.py 的 `OracleResult`）。不支持的输出类型 → `INCONCLUSIVE(oracle_unsupported)`，不静默跳过。

### 1.5 PASS / FAIL / INCONCLUSIVE 三分的依据

`src/validation/executor.py` 第 295-305 行 + `方法V2_01` §3.5：

| 事件 | 结果 |
|---|---|
| reference 抛异常 | INCONCLUSIVE(reference_failure)，**绝不 fallback 到别的 oracle** |
| candidate 编译/import 失败 | INCONCLUSIVE(candidate_compile_error) |
| candidate 抛非资源异常 | **FAIL(candidate_crash)**——崩溃是候选的可观测错误 |
| candidate OOM/超时 | INCONCLUSIVE |
| oracle 不支持的输出结构 | INCONCLUSIVE(oracle_unsupported) |
| 六层比较全过 | PASS |
| 任一层 mismatch | FAIL |

README 第 109-113 行："PASS means observed agreement under the configured contract and oracle. FAIL records a discrepancy or attributed candidate failure. INCONCLUSIVE means the comparison was unavailable or unsound."

在此之上，`方法V2_06` §3.2 定义了审计模式的**五值判定**（三路）：

```
A := StrictCompare(R(x), O(x))   # original 对不对
B := StrictCompare(R(x), M(x))   # mutant 对不对
C := ExactEqual(O(x), M(x))      # 逐位一致
```

| A | B | C | verdict |
|---|---|---|---|
| PASS | FAIL | * | **SPEC_VIOLATION**（唯一计入杀死/盲区的结果） |
| PASS | PASS | false | EXACT_DIVERGENCE_ONLY（可区分但不错误，不计缺陷） |
| PASS | PASS | true | INDISTINGUISHED（累积等价经验证据，永非证明） |
| FAIL | FAIL | * | INVALID_INPUT（压力输入超出 original 有效域） |
| FAIL | PASS | * | ACCIDENTAL_REPAIR（转出为 original 缺陷线索） |

### 1.6 "位点指纹"和"等价检测"起什么作用

**位点指纹**（`src/mutengine/fingerprint.py`，`方法V2_03` §3.3）：只调 16 个算子的 `find_sites()`，不 `apply`，输出每个算子在候选源码里的位点数和 node_type 集合，以及剔除先验等价位点后的 `fault_classes_present`。用途是 Mode B 里**排序**压力策略（有位点的故障类优先），**不排除**无位点的故障类（指纹 count=0 不证明不会犯那类错）。`fingerprint_version` = 所有算子源码的 sha256，算子一改指纹版本就变。

**等价检测（EMD）**（`src/mutengine/equivalent_detector.py` + `static_equiv_rules.py`，`方法V2_05`）：四层证据：
- Layer 0：源码规范化后比对
- Layer 1：4 条静态规则（`boundary_unreachable`、`dead_write`、`mask_noreach`、`dead_host_constant`），命中 = `EQUIVALENT_MACHINE_PROVEN`
- Layer 2：100 轮随机 + 算子定向 6 策略×2 seed，original vs mutant **NaN-aware bitwise**
- Layer 3：LLM 审阅，opt-in，**无权改变等级**

输出四级：`EQUIVALENT_MACHINE_PROVEN / LIKELY_EQUIVALENT / INCONCLUSIVE / NON_EQUIVALENT_WITNESSED`。V2 把它的角色收缩为"探针价值过滤器 + 预算分配先验"——判等的代价只是浪费预算，硬结论必须由机器可复放的反例承担（铁律 R2）。

### 1.7 对我们真正有用的 7 条纪律

| # | 纪律 | 在 Ztt/gem5 上的对应物 |
|---|---|---|
| D1 | 变异体是**探针**，不是被测对象 | gem5 是被测对象；变异后的 JSON 用例是探针，用来**度量我们测试套件的盲区**，而不是给 gem5 打分 |
| D2 | 三值结果，基础设施失败永不计入缺陷 | 框架已有 `UNRESOLVED`（setup 阶段 UN≠预期 / profile 不符）= INCONCLUSIVE；`PASS`/`FAIL` 已分开。**缺的是**：`FAIL expected trap did not occur` 与 `FAIL unexpected trap` 要分开统计 |
| D3 | `exact_equal` 与 `within_tolerance` 分开 | Ztt 是位精确的：load/store/move 必须逐位相等；只有 mbcast 的 f32 转换涉及 IEEE 舍入（§6.2.3），仍应逐位比（舍入模式在描述符里固定） |
| D4 | 先验等价标记 + 静态等价规则 | 对应我们的 (a) 类算子：规范能证明"结果不变"的变异（如 stride 重叠但段内容相同） |
| D5 | 契约冻结先于观测 | = 约束表 §0.1 的执行优先级表必须**在生成前**定死；gem5 实测发现与规范冲突时（Y3），不能事后改预期，要单列 |
| D6 | PASS 永不写 correct | 报告措辞："在 profile N=4/UDS=32 下、给定算子集内未发现反例"，不写"gem5 符合规范" |
| D7 | 每个 FAIL 附可复放包 | 框架已有：`results/case.XXXXXX/{case.json, case.S, probe.dis, run.log, gem5-source.txt}` |

---

## 2. 与 RVISmith 的根本区别

| 维度 | RVISmith（CCS 2025） | MutaKernel_v2 | 我们的现状（`gen_variant.py`） |
|---|---|---|---|
| 范式 | **生成式**：从指令数据库随机拼装序列 | **变异式**：从一个已通过的程序出发做单点改动 | 生成式（覆盖引导随机） |
| 种子来源 | 无种子；从 `VregTable` 随机分配寄存器构造数据流 | KernelBench 里 LLM 生成、**已被验证通过**的 kernel | 38 个人工 JSON + 生成器输出 |
| 被测对象 | 编译器（GCC/LLVM/XuanTie 的 RVV intrinsic lowering） | GPU kernel 源码（数值程序） | gem5 模拟器（ISA 实现） |
| UB 规避 | **agnostic-state 模型**：只打印/断言非 agnostic 元素；5 类 UB 各有规则 | 契约 value_domain 排除 + ref-NaN 时不 fallback；压力输入超出 original 有效域 → INVALID_INPUT | Ztt 版 agnostic 模型（约束表 §3）：描述符=0 的寄存器不断言或断言"不变" |
| oracle | **跨编译器 / 跨优化等级差分**（主力）；等价程序差分（仅 4 个 crash bug） | reference PyTorch 实现 vs candidate（两路）；+ original vs mutant（三路） | 手算参考模型（生成器内置）；无第二实现 |
| 盲区处理 | 无（只生成，不评估测试套件本身） | **核心**：探针存活 = 测试盲区；EMD 分级 + FaultToStressMap | 无 |
| 对非法输入的态度 | 刻意不测 UB（良定义程序） | 契约外单列 `EXTENDED_CONTRACT_FAILURE` | **保留**边界维度（UN/trap/BAD_DESC），约束表 §6 |
| 变化粒度 | 寄存器分配、序列长度、调度位置 | 单点源码改动 | 维度矩阵采样 |

**关键区别一句话**：RVISmith 回答"怎么生成更多样的程序"；MutaKernel 回答"**我的测试套件对哪类故障是盲的**"。前者是测试输入生成器，后者是**测试套件评估器**。MutaKernel 的 16 个算子全部绑定 CUDA/Triton/PyTorch 语法模式，对我们零复用价值；它评估测试套件的方法论（探针→存活→归因）才是可迁移的。

---

## 3. 迁移到 Ztt/gem5 的具体方案

### 3.1 种子：`cases_r1/*.json` + `gen_variant.py` 输出是否合适？

**合适，但需要三类种子，且三类种子扮演不同角色。**

| 种子类型 | 来源 | 在变异框架中的角色 | 理由 |
|---|---|---|---|
| **S1 良定义基础例** | `cases_r1/*.json`（38 个，人工） | **主种子**。每个都是"单指令 + 精确 expect + 已 PASS" | 变异测试的种子必须是已通过的程序；这些是人工审查过、gem5 实测 PASS 的最小良定义程序 |
| **S2 良定义变化例** | `gen_variant.py --count N` 输出中 `outcome == "ok"` 的 | **次种子**。维度已覆盖（寄存器、数据模式、stride） | 比 S1 更多样，但预期是生成器算的，**先要用 `crosscheck.py` 复算过的那批** |
| **S3 UN / probe 例** | `outcome ∈ {"un", "probe"}` | **不做种子，做对照** | 变异 S3 会把"UN 路径"和"变异效果"混在一起，无法归因。MutaKernel 的 `INVALID_INPUT` 行就是这个问题 |

**不能做种子的**：`examples/*.json`（含 `madd.ew`、`mmulacc.2d` 等 R2 指令，且 `ownership-trap.json` 是 trap 例）。

**一个硬性前提**：MutaKernel 要求种子"已被现有验证器判定通过"（铁律 R1 的 "already passed"）。所以我们**必须先确认每个种子在 gem5 上 PASS**，再变异。`docs/02_方法论与变异方案.md` §5 说第一轮 93 用例有 4 FAIL + 27 UNRESOLVED（全是生成器预期错），所以 S2 只能用第二轮 221 用例中 PASS 的那部分。

### 3.2 按指令类别的变异算子表

**通用约定**：
- 列"变异哪个字段"指 case JSON 的字段路径；`fields.*` 是目标指令的编码字段，`types.*` 是描述符预置，`before/after` 是辅助指令序列
- "预期来源"给 Ztt v0.6 节号；"类型"：**(a)** 等价变异（结果不变）/ **(b)** 语义变异（结果按规则改变）/ **(c)** 边界非法（预期 trap 或 UN）
- 对 (b) 类，"预期推导"一列说明新 expect 怎么从旧 expect 算出来——这就是 MutaKernel 的 "reference"，只不过我们的 reference 是**规范公式**而不是第二个程序
- `?` 标记的是规范模糊或 gem5 行为未实测的点，建议先归 probe 不猜预期

#### 3.2.1 所有权（2 条：`ame.acquire`、`ame.release`）

| ID | 变异哪个字段 | 变异后 | 预期来源 | 类型 | 预期推导 / 判定 |
|---|---|---|---|---|---|
| OWN-1 | `registers.a0`（acquire 描述符） | `0x40`、`0x100`、`0x8000`（RESERVED[XLEN-1:6]≠0） | §5.3.1 描述符表 + STATUS 表 | (c) | `rd = 0x08`（SUCCESS=0, STATUS=0x04 BAD_DESC）；`ameown` 保持 0；**MS 不变** |
| OWN-2 | `registers.a0` | `0x2` / `0x3`（WAIT_MODE 保留） | §5.3.1 "Other encodings are reserved" | (c) | `rd = 0x08` |
| OWN-3 | `registers.a0` | `0x1` + TIMEOUT_CLASS 保留值（如 `0x1 | (0x5<<2) = 0x15`） | §5.3.1 "all other values are reserved" | (c) | `rd = 0x08` |
| OWN-4 | `registers.a0` | `0x1`（BOUNDED_WAIT, SHORT） | §5.3.1 | (b)? | 单 hart 空闲后端：GRANTED `0x01` **或** TIMEOUT `0x0B` 都合法——**不可判定**，归 probe |
| OWN-5 | 在 `before` 末尾追加 `["ame.acquire", {"rd":<另一寄存器>, "rs1":0}]`（已是持有者时再 acquire） | 重复 acquire | §5.3.1 "A request from the current owner returns GRANTED without changing the bound state or MS" | (a) | rd=0x01；**所有后续 expect 不变**（Md/M 数据保持）。这是 V2 的 "先验等价"：规范直接证明状态不变 |
| OWN-6 | `before` 追加 `[ame.acquire rd=5]` → `[msettyp m3, i32]` → `[ame.acquire rd=5]` → 目标 `mgettyp a10, m3` | 同上但显式验证 Md 不变 | §5.3.1 + §6.38 | (a) | expect `m30`（read-back）= `[0x40000020]*16`；`amestatus=0` |
| OWN-7 | `acquire: false` + `before` 加 `[ame.acquire rd=5, rs1=0]`，目标改为 `ame.release`，`after` 加 `[mgettyp a10, m3]` | release 后再访问 | §5.2 "OWNED=0: every AME instruction other than acquire/release raises illegal-instruction" | (c) | `expect_trap: 2`，mepc 指向 `mgettyp`——**框架限制**：`expect_trap` 只认 `pc == ztt_target`（`main.c` 第 32 行），trap 发生在 `after` 里会被判 `FAIL unexpected trap`。**此算子需扩框架** |
| OWN-8 | `acquire: false`，目标 `ame.release`，无 before | 未持有 release | §5.3.2 "no-op that preserves MS" | (a) | `ameown = 0`；已有 `var/ame.release.noown.json` |
| OWN-9 | `before` 加 acquire → msettyp(m3,i32) → mmove32 预置非零 → release → acquire；目标 `mgettyp a10, m3` | acquire-release-acquire 后初态 | §5.3.1 "A new grant atomically binds architectural initial state ... zero-valued Md" | (b) | `mgettyp` 返回 0；read-back `m30 = [0]*16` |
| OWN-10 | `fields.rd` | 5 → 其他（如 10） | §5.3.1 rd 任意 | (a) | **用户报告 rd≠5 时写回异常（疑似 gem5 bug，待源码确认）**。本报告未见本地记录。建议：先写 1 个探针 `fields.rd=10, expect.a10=0x1`，看 gem5 是否 PASS；若 FAIL 则**不是变异算子，是 gem5 bug 线索**（MutaKernel 的 ACCIDENTAL_REPAIR 回流逻辑） |

#### 3.2.2 类型状态（4 条：`msettyp`、`mgettyp`、`asettyp`、`agettyp`）

| ID | 变异哪个字段 | 变异后 | 预期来源 | 类型 | 预期推导 |
|---|---|---|---|---|---|
| TYP-1 | `types.m<k>`（非目标寄存器） | 换另一种受支持描述符（i32↔u32↔f32） | §6.38 mgettyp "无条件良定义" | (b) | 目标 `msettyp` 的 expect 不变；但 read-back 用 `mbcast` 时 `rs2` 须同步改（`gen_variant.readback_desc` 固定 I32） |
| TYP-2 | `registers.a1`（msettyp 的 rs1） | 换 i32/u32/f32 | §6.119 "Md[md] = X[rs1][31:0]; raw_bits(M[md..]) = 0" | (b) | `mgettyp` read-back = 新描述符；目标 M 数据 = 全 0（raw-bit clear，与类型无关） |
| TYP-3 | `registers.a1` | `0xFFFFFFFF` 或其他乱码 | §6.119 字面：任何 32 位值可写；§2.4.4：用 UN 探测 | (c) | **规范有张力（约束表 Y3）**：gem5 实测 = UN=1 且 Md 不写。预期：`amestatus=1`，`mgettyp` read-back = 旧值。**需 `initial_status` 检查放宽**（`case_recipe.py` 第 133-140 行假设 setup 后 UN=0；此例 UN 在目标指令产生，setup 仍是 0，所以**可直接跑**——前提是 `types` 块里只放受支持描述符） |
| TYP-4 | `registers.a1` | `0` | 同上 | (c) | 同 TYP-3，UN=1，Md 不写 |
| TYP-5 | `before` 里 `msettyp` 改 `types` 块写法（等价重排） | — | — | (a) | **框架禁止**：`types` 块在 `before` 前执行，顺序固定。跳过 |
| TYP-6 | `fields.md` | 换寄存器 | §6.119 | (b) | read-back 目标同步换；**非目标寄存器 expect 不变**（已有 `var/msettyp.md4.json`） |
| TYP-7 | 目标 `mgettyp`，`types.m<k>` | 描述符为 0（删掉 types 条目） | §6.38 "读描述符为 0 返回 0，不置 UN" | (b) | `a10 = 0`，`amestatus = 0`；已有 `var/mgettyp.two.json` 思路 |
| TYP-8 | `fields.ad`（agettyp/asettyp） | 4、5、31 | §3.1.3、§4.2：ad ≥ AME_NUM_ACC_REGS → Illegal Instruction | (c) | `expect_trap: 2`。**框架限制**：`case_recipe.py` 第 96 行 `re.fullmatch(r"acc[0-3]", name)` 只在 `types` 块限制；`fields.ad` 是整数，`encode.py` 只查 0-31，**可直接写** `fields.ad=4` |
| TYP-9 | 目标 `asettyp`，`before` 顺序 | 把 `mmov.a.m` 移到 `asettyp` 之前 | §6.119 raw-bit clear 会清掉刚搬的数据 | (b) | acc 数据 = 0 而非搬入值。这正是踩坑 `case.3Azw4S` 的规范化版本：**预期 acc=0 + 描述符=新值**（若 Ad 已是受支持类型则不 UN） |
| TYP-10 | 目标 `msettyp`，`tiles.m<target>` 预置非零 | — | §6.119 raw-bit clear | (b) | 已有 `var/` 思路；expect target = 全 0，**与描述符种类无关**（i32/u32/f32 都全 0） |
| TYP-11 | 目标 `mgettyp`，`fields.rd` | 10 → 11 | §6.38 | (a) | 标量期望换寄存器名；注意约束表 §3.4 的采样时机坑（标量在 `after` **之前**采样） |

#### 3.2.3 访存·加载（5 条：`mls.{1r,rm,cm,st,tst}`）

| ID | 变异哪个字段 | 变异后 | 预期来源 | 类型 | 预期推导 |
|---|---|---|---|---|---|
| LD-1 | `fields.md` | 换寄存器 m<k'> | §6.48-6.52 | (a)/(b) | 新寄存器得到原 expect；旧寄存器保持原值（若旧寄存器有 expect 则改为"不变"） |
| LD-2 | `registers.a0`（base） | `word` 偏移 +1 | §2.6 "base address naturally aligned to element_bytes = ceil(E/8)"；§2.6.3 misaligned | (c) | `expect_trap: 4`（Load address misaligned）；目的不变。**框架限制**：`registers.*.word` 只能按 4 字节字选（`case_recipe.py` 第 126 行 `4 * offset`），**测不了 base+1/2/3**。需扩 `byte` 偏移 |
| LD-3 | `registers.a0` | `word` 偏移 +4（对齐但越界 buffer） | §2.6.3 memory fault | (c) | `expect_trap: 5/7`（access fault），**取决于 gem5 内存布局**——buffer 在 .data 段，越界可能落在合法页。归 probe |
| LD-4 | `types.m<k>` | 换 i32↔u32 | §2.6 "E = sizeof(dtype)"；传输与符号无关 | (a) | **位完全不变**（约束表 Q3 未测）。这是最有价值的等价变异之一：若 gem5 对 u32 做了符号扩展就会暴露 |
| LD-5 | `types.m<k>` | 删除（描述符 0） | §2.6.3 "unsupported datatype sets UN, neither M nor memory modified" | (c) | `amestatus=1`；`m<k>` 保持预置哨兵；buffer 不变。对 `.1r` 则是 (a)：**不读 Md**，结果不变（§6.48 "does not read Md[md]"） |
| LD-6 | `.st/.tst` 的 `registers.a1`（stride） | 32 → 24 / 40 / 48 | §2.6 段地址公式 | (b) | 重新按 `st_load_expect(src, stride)` 算；`gen_variant` 已有此函数 |
| LD-7 | stride | 16（段恰好相邻） | §2.6 | (b) | 同上，等价于连续行主序读 |
| LD-8 | stride | 0 | §2.6 "segment begins at (base + seg*stride)"；load 重叠各自独立读 | (b) | 4 行全部 = base 处 16 字节（**不是**后段胜出——那是 store 规则；约束表 §1.3 已澄清） |
| LD-9 | stride | 4 / 8 / 12（字对齐重叠） | §2.6 | (b) | `st_load_expect` 从**未修改的**内存图算（load 不改内存） |
| LD-10 | stride | 1 / 2 / 3（非字对齐） | §2.6 "No other alignment is architecturally required" | (b)? | gem5 实测不 trap、按字节移位读（约束表 Q1）。预期可算但**规范沉默**——建议跑两次：一次用实测行为做 expect（看是否稳定），一次归 probe 记录 |
| LD-11 | stride | 巨大值（如 `0x7FFFFFFF_FFFFFFF0`） | §2.6 "modulo 2^XLEN" | (c)? | 段 1 落在非法地址 → fault。mcause 值依赖 gem5，归 probe |
| LD-12 | `mls.rm` ↔ `mls.cm` 互换 `instruction` | 目标指令换 | §6.49 vs §6.50 | (b) | 新 expect = 旧 expect 的转置（`gen_variant.transpose`）；**只有 buffer 是行主序图时才成立** |
| LD-13 | `mls.st` ↔ `mls.tst` 互换 + stride 不变 | — | §6.51 vs §6.52 | (b) | 新 expect 用 `tst_load_expect` / `st_load_expect` 从同一 buffer 算 |
| LD-14 | `mls.1r` → `mls.rm`（i32 下） | `instruction` 换 | §2.6.1 "They behave as mls.rm ... for a unit datatype" | (a) | **expect 完全不变**（当 Md=i32/u32/f32，E=32=UDS）。若 Md=0 则 mls.rm 变 UN |
| LD-15 | `buffers.*` 数据 | 全 0 / 全 F / 负 / 哨兵 | §2.6 "Elements are packed back-to-back" | (b) | expect = buffer 切片；**纯数据变异不改变指令语义**——这是 MutaKernel 的 stress 输入维度的 Ztt 版 |
| LD-16 | `mls.1r`，`types.m<k>` 设为 f32 且 buffer 含 NaN 位模式 | — | §6.48 "does not transfer a raw physical bit pattern: the memory image is the one mss.rm produces for a unit datatype" | (b) | **微妙点**：1r 是"unit datatype 的 rm 传输"，不是 raw move。E=32 时位模式应原样；但若 gem5 对 f32 做了 NaN canonicalize 就会暴露（类比约束表 Q2 的 mbcast f32→f32 canonicalize）。预期 = 原位（bit-identical），**值得专门测** |

#### 3.2.4 访存·存储（5 条：`mss.{1r,rm,cm,st,tst}`）

| ID | 变异哪个字段 | 变异后 | 预期来源 | 类型 | 预期推导 |
|---|---|---|---|---|---|
| ST-1 | `fields.ms1` | 换寄存器 | §6.128-6.132 | (b) | 内存 = 新源寄存器内容 |
| ST-2 | `registers.a0` | `word` +1 | §2.6.3 "performs no explicit data-memory write" | (c) | `expect_trap: 6`（Store/AMO address misaligned）；**buffer 不变**。同样受 word 粒度限制 |
| ST-3 | `types.m<k>` | i32↔u32 | §2.6 | (a) | 位不变 |
| ST-4 | `types.m<k>` | 删除（0） | §2.6.3 "neither M group nor memory modified" | (c) | UN=1；buffer = 哨兵不变；**M 寄存器也不变**（store 不该改源，但 UN 契约要求断言） |
| ST-5 | stride | 0 | §2.6 "later segment wins" | (b) | 内存 = **最后一段**（`.st` 第 4 行 / `.tst` 第 4 列）。gem5 已实测（Q4） |
| ST-6 | stride | 4 / 8 / 12 | §2.6 staging 顺序 | (b) | `st_image` / `tst_image` 已实现（Q4/Q10 已 PASS） |
| ST-7 | stride | 24 / 40 | §2.6 | (b) | 段间有 gap，gap 保持哨兵 |
| ST-8 | `mss.st` ↔ `mss.tst` | 互换 | §6.131 vs §6.132 | (b) | 同一 M 寄存器写出不同的内存图：`.st` 行段、`.tst` 列段 |
| ST-9 | `mss.rm` ↔ `mss.cm` | 互换 | §6.129 vs §6.130 | (b) | 内存图互为转置 |
| ST-10 | `mss.1r` → `mss.rm` | 互换 | §2.6.1 | (a) | 内存不变（E=UDS 时） |
| ST-11 | `before` 里追加 `[mss.1r m<k>, a0]`，目标改为 `mls.1r m<k>, a0`（store 到源数据所在内存） | 源快照 | §6.1.2 "source snapshot ... before the instruction begins" | (b) | 约束表 §1.4 说框架层应避免；**规范上是良定义的**。预期 = store 先写、load 再读回同一值。可做但收益低 |
| ST-12 | `tiles.m<k>` 数据 | 哨兵 → 全 0 / 全 F / 负 | §2.6 | (b) | 内存 = 新 tile 按 `.st/.tst/.rm/.cm` 规则展开 |
| ST-13 | stride | 1/2/3 | §2.6 段地址无对齐要求；"store writes unused high bits as zero" | (b)? | **比 load 更微妙**：非字节对齐段叠加时，"later segment wins" 按字节粒度。gem5 实测（用户说明：`.st/.tst` 非 4 倍数 stride 不 trap）但最终图未记录。归 probe |

#### 3.2.5 清零（2 条：`mzero.2d.{m,acc}`）

| ID | 变异哪个字段 | 变异后 | 预期来源 | 类型 | 预期推导 |
|---|---|---|---|---|---|
| ZR-1 | `types.m<k>` | i32↔u32↔f32 | §6.142 `D[i] = zero(Md[md])`；§6.1.3 标准类型 zero 由规范定义 | (a) | 三种类型的语义零都是位全 0。**这是 mzero 与 msettyp 的区别点**：msettyp 是 raw clear，mzero 是语义零——对 i32/u32/f32 结果恰好相同 |
| ZR-2 | `tiles.m<k>` 旧值 | 换模式 | §6.142 | (a) | 结果仍全 0 |
| ZR-3 | `types.m<k>` | 删除（0） | §6.1.3 "required datatype is zero → unsupported → UN, leaves every destination unchanged" | (c) | UN=1；M 保持旧值。gem5 已实测（Q9） |
| ZR-4 | `types.m<k>` | fp16/bf16 | §6.142 + §2.4.3 | (a) | 全 0（16 个 16 位零 = 32 字节 0）。**与 msettyp 的 raw clear 在位级无差别，但两者走不同代码路径**——若 gem5 的 mzero 实现为 `memset` 则无差别，若按元素循环则可能只清 16 个 32 位 |
| ZR-5 | `fields.acc` | 4 | §3.1.3 | (c) | `expect_trap: 2` |
| ZR-6 | `mzero.2d.m` → `mzero.2d.acc` | 互换指令 | §6.141 vs §6.142 | (b) | 需要 acc 有受支持 Ad；expect 从 `mmov.m.a` 读回 |
| ZR-7 | `types.m<k>` = f32，`tiles.m<k>` 含 `-0.0`（0x80000000）、NaN | — | §6.142 语义零 = +0.0 | (b) | 结果 = 全 0x00000000（不是保持 -0.0）。gem5 已测 f32 全 0，但 **-0.0 输入未测** |

#### 3.2.6 广播（1 条：`mbcast.m.x`）

| ID | 变异哪个字段 | 变异后 | 预期来源 | 类型 | 预期推导 |
|---|---|---|---|---|---|
| BC-1 | `registers.a1`（rs2 = 源描述符） | i32↔u32 | §6.31 "If sizeof(src_dtype) < XLEN, only low bits used" | (b) | 位不变（u32 不做符号扩展——规范说"X-register bit pattern"）。gem5 已测 i32↔u32 位相同 |
| BC-2 | `types.m<md>`（目的） | i32↔u32 | §6.31 | (b) | 位不变 |
| BC-3 | `registers.a0`（标量） | `0x7FFFFFFF` / `-1` / `INT_MIN` / `0xFFFFFFFF` | §6.31 | (b) | 每个元素 = 低 32 位；**f32 目的时**按 §6.2.3 舍入 |
| BC-4 | `registers.a0` | 高 32 位非零（如 `0x1_0000_0007`） | §6.31 "higher X-register bits are ignored" | (a) | 结果不变 = 7。**这是验证"只用低位"的等价变异**；XLEN=64 时可构造 |
| BC-5 | `registers.a1` | `0` / 乱码 | §6.31 "source and destination encodings must be supported ... otherwise UN" | (c) | UN=1；目的保持哨兵 |
| BC-6 | `types.m<md>` | 删除（0） | §6.31 | (c) | UN=1 |
| BC-7 | src=i32, dst=f32 | — | §6.31 + §6.2.3 "rounds once using destination datatype's rounding mode" | (b) | `struct.pack('<f', float(v))`；RNE 由描述符 bits[25:22]=0000 固定。gem5 已测 7→0x40e00000 |
| BC-8 | src=i32=`2147483647`, dst=f16 | — | §6.2.3 "OF is set when rounded result's magnitude exceeds destination's finite range" | (b) | f16 max=65504，65504 < 2^31-1 → **+Inf**（描述符 Inf=1）+ `amefflags.OF`。需 `amefflags` 读回（框架 `CSRS` 含 `amefflags`） |
| BC-9 | src=f32=`NaN`, dst=f32 | — | §6.2.3 "Any NaN input produces canonical quiet NaN" | (b) | 0x7FC00000。gem5 已测（Q2'） |
| BC-10 | src=f32, dst=bf16 | — | §6.2.3 | (b) | RNE 截断：`struct` + 手算 bf16 舍入（round-to-nearest-even on 16-bit boundary）。Python `numpy.float32 → ml_dtypes.bfloat16` 或手写 |
| BC-11 | src=bf16, dst=f16 | — | §6.31 + §6.1.3 "conversion must be supported" | (b)/(c)? | 规范未枚举支持的转换对；gem5 未测。归 probe |
| BC-12 | `fields.md` | 换寄存器 | §6.31 | (b) | 新寄存器 = 广播值；旧寄存器保持哨兵 |

### 3.3 Oracle：单一 gem5 实现，没有第二个实现可差分

**MutaKernel 的 oracle 结构**：reference（PyTorch）/ original / mutant 三路。我们是：规范文本（人读）/ gem5（被测）/ 变异后的用例。**没有 "original" 程序可跑**——种子和变异体跑的是**同一个 gem5**，只是输入不同。

| MutaKernel oracle 策略 | 可否借用 | 在 Ztt/gem5 上的形态 |
|---|---|---|
| 等价变异"结果不变" | ✅ **最有价值** | 上表所有 (a) 类：LD-4（i32↔u32 位不变）、LD-14（1r↔rm）、BC-4（高位忽略）、ZR-1（三种类型零相同）、OWN-5（重复 acquire 状态不变）。**不需要参考模型**，只需证明"变异前后 expect 相同"，而 expect 已由种子给出。这正是 MutaKernel "先验等价" 的用法——规范证明等价，gem5 若表现不同 = bug |
| 变异前后差分 | ✅ | 同一 gem5，种子跑出 `actual_seed`，变异体跑出 `actual_mut`。对 (a) 类断言 `actual_mut == actual_seed`（**不依赖 expect 是否算对**）。对 (b) 类断言 `actual_mut == f(actual_seed)`，其中 f 是规范公式（转置、切片、重排）。**这把 oracle 从"手算 16 个字"降为"两个实际输出的关系"**，绕开了生成器预期算错的风险（R1变化例扩充方案 §5 第一轮 4 FAIL 全是预期错） |
| contract 检查 | ✅ | 约束表 §0.1 的执行优先级表 = 契约。变异体生成时按优先级**预测** outcome 类（trap > UN > ok），与 gem5 实际结果比。**outcome 类预测错 = 生成器 bug，不是 gem5 bug**，要分开统计 |
| reference vs candidate 两路差分 | ❌ | 没有第二个实现。**但**可以构造"伪 reference"：用标量指令（`lw`/`sw`/`li`）写一段纯 RISC-V 汇编做同一件事（如 16 次 `lw` 代替 `mls.1r`），作为**独立推导的参考路径**。这是 BACKEND_ADAPTATION.md "Bring-up checks" 第 1 条 "agrees with an independently justified reference" 的 Ztt 版。成本高，建议只对 mls.1r/mss.1r/mls.rm 做 1 个 |
| NaN 位置感知比较 | 部分 | 只对 f32/bf16/f16 的 mbcast 和 mls.1r（LD-16）有意义；整数路径全部逐位比 |
| 容差层 | ❌ | Ztt 位精确，`atol=rtol=0`。唯一例外：如果以后测 R2 的 `mmulacc.2d`，浮点累加顺序实现定义（§6.2.1 "implementation uses a fixed, deterministic permutation"），那时才需要容差 |
| 崩溃 = FAIL(candidate_crash) | ⚠️ 需反转 | gem5 panic / assert / 无限循环 **不是 FAIL 而是 INCONCLUSIVE**（模拟器崩溃≠ISA 错误）。而 guest 内 trap 是 ISA 定义的，按 `expect_trap` 判 |
| ref-NaN 时作废该轮 | ✅ 对应 | 种子在 gem5 上 UNRESOLVED（setup UN≠0）→ 该种子不能用于变异，而非 FAIL |
| 位点指纹 → 策略排序 | ⚠️ 退化 | 我们的"位点"就是 JSON 里的字段。指纹 = "这个种子用了哪些维度"（stride/类型/寄存器），用来**挑还没被变异过的维度**。`gen_variant.manifest.json` 的 `dims` 已是这个信息 |
| EMD 四层等价检测 | ⚠️ 简化 | 我们只需 Layer 1（静态规则）：规范能证明等价的 (a) 类。Layer 2 动态探测（100 轮 bitwise）对确定性模拟器无意义——**跑一次和跑一百次结果一样** |
| RealismGuard（探针 ↔ 真实错误） | ❌ 无数据 | 没有真实 gem5 bug 库可对照。约束表 §5 的 11 个模糊点是唯一的"真实偏差"来源，可作为初始 bug 模式库 |
| FaultToStressMap | ⚠️ 概念可借 | 产出 "gem5 偏离规范的点 → 哪类变异探针能稳定暴露它" 的映射表，指导后续扩 R2 |

**三值判定在现有框架里的对应**：

| 框架输出 | MutaKernel 类别 | 说明 |
|---|---|---|
| `PASS case` | PASS | 实际 = 预期 |
| `check_state`/`check_words` mismatch | FAIL(value) | 可归因 |
| `FAIL unexpected trap` + mcause/pc | FAIL(candidate_crash) 或 FAIL(value) | 若 trap 在目标指令且 mcause 非预期 = ISA 偏差 |
| `FAIL expected trap did not occur` | FAIL(value) | 该 trap 没 trap |
| `UNRESOLVED initial amestatus` / `UNRESOLVED profile` / gem5 超时 | **INCONCLUSIVE** | 框架已区分（exit code 2），但 `run.sh` 没细分原因 |
| gem5 自身 panic | **INCONCLUSIVE**（框架目前 exit≠0，未归类） | **建议**：`run.sh` 检查 `run.log` 里 gem5 的 "panic"/"fatal" 字样，单独标记 |

### 3.4 落地方式：扩 `gen_variant.py` 还是新写 `mutate.py`？

**推荐：新写 `mutate.py`，以 JSON 为种子。** 理由：

| 考量 | 扩 `gen_variant.py` | 新写 `mutate.py` |
|---|---|---|
| 范式冲突 | `gen_variant` 是**生成式**（从维度矩阵采样，预期由模型算出）；变异是**变异式**（从种子出发，预期由种子的 expect 变换得到）。混在一起会让 `Case` 类同时承担两种预期来源 | 两种范式各自独立，`gen_variant` 继续做覆盖引导生成 |
| 种子来源 | 只能用它自己生成的 case，**用不了 38 个人工 `cases_r1/*.json`** | 直接读任何 case JSON（人工/生成/历史 PASS 的都行） |
| 预期推导 | 要在每个 `gen_*` 函数里加变异分支，19 条指令 × N 个算子 = 大量 if | 一个 `transform(expect, operator) → expect'` 的纯函数表；(a) 类连 transform 都不需要 |
| 与 MutaKernel 的对应 | — | 一一对应：`find_sites(seed_json)` → 列出可变异字段；`apply(seed, site)` → 变异后 JSON；`generate_mutants(seed)` → 探针列表；`node_type` 先验标记 → (a)/(b)/(c) 分类 |
| 失败归因 | 生成器预期错 vs gem5 错混在一起 | **(a) 类不依赖预期**，是干净的自检；(b) 类预期错可回溯到 transform 函数 |
| 代码复用 | — | `gen_variant` 的 `tile/transpose/st_image/tst_image/st_load_expect/tst_load_expect/size_for` 可以 import 复用做 (b) 类 transform |

**`mutate.py` 的最小接口设计**（照 `base.py` 的 `MutationOperator` 抽象）：

```python
class CaseOperator:                      # 对应 MutaKernel 的 MutationOperator
    name: str                            # 如 "ld_dtype_sign_swap"
    category: str                        # "OWN"/"TYP"/"LD"/"ST"/"ZR"/"BC"
    prior: str                           # "equiv" (a) / "semantic" (b) / "illegal" (c) / "probe"
    def find_sites(self, case: dict) -> list[Site]   # 返回可变异的字段路径 + 当前值
    def apply(self, case: dict, site: Site) -> dict  # 返回新 case JSON
    def transform_expect(self, expect: dict, site: Site) -> dict | None  # (b) 类必需；(a) 返回原值；(c) 返回 trap/UN 预期
```

输出：`cases_mut/<seed>__<op>__<idx>__<prior>.json` + `manifest.json`（记录 seed 文件、op、site、prior、predicted_outcome、gem5 commit）。

**判定规则**（对应 MutaKernel 五值判定，退化为两路 + 先验）：

```
seed_verdict  = run(seed)     # 必须 PASS，否则该 seed 作废（对应 INVALID_INPUT）
mut_verdict   = run(mutant)

prior == (a) equiv:    PASS 当且仅当 mut PASS 且 actual_mut == actual_seed
                       （actual_* 从 probe.dis/exec.log 取，或扩 case.c dump 实际值）
prior == (b) semantic: PASS 当且仅当 mut PASS（expect 已按规范变换）
                       FAIL 时：先查 transform 是否算错（用 crosscheck.py），再归 gem5
prior == (c) illegal:  PASS 当且仅当 mut PASS（trap/UN 预期）
prior == probe:        只记录 actual，不判定
```

**关于"变异体存活 = 测试盲区"的 Ztt 版解读**：MutaKernel 的存活指"测试套件没杀死变异体"。我们没有测试套件可评估——**gem5 本身就是被评估者**。所以 "存活" 在这里的含义反转为："gem5 对这个变异**没有**表现出规范要求的行为差异" = **gem5 偏离规范**。例如 LD-4（i32→u32）是 (a) 类，gem5 若 PASS 说明它正确地忽略了符号；若 (b) 类 LD-12（rm↔cm 互换）gem5 跑出了与种子相同的结果，说明它没实现列主序 = bug。**换句话说，MutaKernel 的 "kill" 在这里对应 "gem5 正确"，"survive" 对应 "gem5 错误或规范模糊"。**

### 3.5 优先级排序（按"暴露 gem5 偏差的概率 / 实现成本"）

| 优先级 | 算子 | 理由 |
|---|---|---|
| P0 | LD-4, ST-3, BC-1/2（i32↔u32 位不变） | 约束表 Q3 "未测"；(a) 类零预期推导成本；u32 符号处理是常见 bug |
| P0 | LD-14, ST-10（1r ↔ rm 等价） | §2.6.1 明文；两条不同代码路径应产生相同结果 |
| P0 | ZR-4 + LD/ST 的 fp16/bf16 版本 | 组长要求的类型覆盖；(a)/(b) 类，零转换语义风险 |
| P1 | OWN-5/6（重复 acquire） | 约束表 Q7 "待重测"；§5.3.1 明文 |
| P1 | TYP-9（asettyp 清掉刚搬的数据） | 踩坑 case.3Azw4S 的规范化；§6.119 raw-bit clear |
| P1 | ZR-7（f32 -0.0 → +0.0） | 语义零 vs raw clear 的区分点 |
| P1 | LD-8 vs ST-5（stride=0：load 四行同 vs store 后段胜） | 一对镜像算子，容易在实现里混淆 |
| P2 | LD-12/13, ST-8/9（rm/cm/st/tst 互换） | 需要 transform，但 `gen_variant` 已有函数 |
| P2 | TYP-3/4（msettyp 乱码/零 → UN） | Y3 张力点；需确认 setup 不被框架判 UNRESOLVED |
| P2 | BC-4（XLEN 高位忽略） | §6.31 明文；XLEN=64 下可构造 |
| P3 | LD-2/ST-2（base 非对齐 trap） | **需扩框架**：`registers.*.byte` 偏移 |
| P3 | OWN-7（release 后访问 trap） | **需扩框架**：`expect_trap` 允许 `after` 里的指令 |
| P3 | LD-16（1r 的 f32 NaN 位模式） | 规范微妙点，价值高但预期有争议 |
| probe | LD-10, ST-13, LD-11, OWN-4, BC-11 | 规范沉默或 gem5 依赖，只记录 |

---

## 4. 数据类型覆盖：fp16 / bf16

### 4.1 描述符编码推导（规范 §2.4.1 + §2.4.3 Table 4/5）

**编码规则**（§2.4.3 Table 4，IEEE floating-point class）：

| 位 | 字段 | 含义 |
|---|---|---|
| 31 | Custom | 0 = 标准 |
| 30:26 | exp_width | 指数位数（FP16=5，BF16/FP32=8，FP64=11） |
| 25:22 | rounding_mode | 0000=RNE, 0001=RTZ, 0010=RDN, 0011=RUP, 0100=RMM, 0101=RNO |
| 21 | Inf | 1 = 支持 ±∞ |
| 20 | Denorm | 1 = 支持非规格化数 |
| 19:9 | reserved | 必须为 0 |
| 8 | FP | 固定 1（区分整数类的 bit8=0） |
| 7:0 | Size | 元素位数 |

**Table 5 给出的标准类型**：FP16 = `0 | 00101 | xxxx | 1 | 1 | 0..0 | 1 | 00010000`；BF16 = `0 | 01000 | xxxx | 1 | 1 | 0..0 | 1 | 00010000`；FP32 = `0 | 01000 | xxxx | 1 | 1 | 0..0 | 1 | 00100000`。Rnd 列 "xxxx" = don't care，每个类型名覆盖 4 种舍入模式编码。

**取 RNE（0000）时的 32 位值**（按上述位域独立计算，并用同一公式复现了 gem5 已验证的 i32=`0x40000020`、u32=`0x20`、f32=`0x20300120` 三个值，证明位域理解正确）：

| 类型 | 32 位值 | Custom | exp_width | rnd | Inf | Denorm | Rsv | FP | Size |
|---|---|---|---|---|---|---|---|---|---|
| **FP16** | **`0x14300110`** | 0 | 00101 (5) | 0000 | 1 | 1 | 0 | 1 | 0x10 (16) |
| **BF16** | **`0x20300110`** | 0 | 01000 (8) | 0000 | 1 | 1 | 0 | 1 | 0x10 (16) |
| FP32（已知） | `0x20300120` | 0 | 01000 (8) | 0000 | 1 | 1 | 0 | 1 | 0x20 (32) |
| FP64（参考） | `0x2C300140` | 0 | 01011 (11) | 0000 | 1 | 1 | 0 | 1 | 0x40 (64) |

**推导细节**：
- FP16 = `(5 << 26) | (0 << 22) | (1 << 21) | (1 << 20) | (1 << 8) | 16` = `0x14000000 | 0x00300000 | 0x100 | 0x10` = **`0x14300110`**
- BF16 = `(8 << 26) | ... | 16` = `0x20000000 | 0x00300000 | 0x110` = **`0x20300110`**
- BF16 与 FP32 只差 Size 字段（`0x20` vs `0x10`）；FP16 与 BF16 只差 exp_width（差 `0x0C000000`）
- 尾数位数（§2.4.3 "mantissa_bits = element_size − exp_width − 1"）：FP16 = 10，BF16 = 23（截断自 FP32 的 23），FP32 = 23

**其他舍入模式的编码**（Table 4 的 bits[25:22]，若需要测 RTZ/RDN 等）：

| 模式 | FP16 | BF16 |
|---|---|---|
| RNE | `0x14300110` | `0x20300110` |
| RTZ | `0x14700110` | `0x20700110` |
| RDN | `0x14B00110` | `0x20B00110` |
| RUP | `0x14F00110` | `0x20F00110` |
| RMM | `0x15300110` | `0x21300110` |
| RNO | `0x15700110` | `0x21700110` |

**规范层面的注意点**：
- §2.4 "datatype registers are similar to WARL CSR fields"——实现可以只存它支持的类型，gem5 可能根本不接受 fp16/bf16（msettyp 后 UN=1）。**这是探针要回答的第一个问题**。
- 同类型的 16 位整数（Int16=`0x40000010`，Uint16=`0x10`）也值得一起探，因为它们与 fp16/bf16 同尺寸，可以区分"gem5 不支持 16 位元素"和"gem5 不支持浮点 16 位"。
- §2.3 "A datatype that does not satisfy this rule [size must divide unit size] is reported as unsupported through amestatus.UN"——16 整除 32，fp16/bf16 是合法的 packed 类型（pack_factor = 2），**不是**unsupported。

### 4.2 19 条指令中哪些行为与类型相关

图例：**无关** = 行为与描述符值无关；**传输** = 描述符只决定 E（元素位数），不影响位内容；**转换** = 描述符决定数值转换；**门控** = 描述符必须是受支持的（非 0），否则 UN，但值本身不影响结果。

| 指令 | 规范 | 与类型的关系 | fp16/bf16 下的具体行为 | 预期是否与 i32 不同 |
|---|---|---|---|---|
| `ame.acquire` | §5.3.1 | **无关** | — | 否 |
| `ame.release` | §5.3.2 | **无关** | — | 否 |
| `msettyp` | §6.119 | **门控**（§2.4.4 探测式） | 写 fp16/bf16 描述符：gem5 若支持 → Md=该值、M 组 raw 清零；若不支持 → UN、Md 不写。`group_size = max(1, ceil(16/32)) = 1`，仍单寄存器 | 否（raw 清零与类型无关） |
| `mgettyp` | §6.38 | **无关** | 返回描述符原值 | 否 |
| `asettyp` | §6.8 | 门控 | 同 msettyp | 否 |
| `agettyp` | §6.7 | 无关 | — | 否 |
| `mls.1r` | §6.48 | **固定 E=UDS=32，不读 Md** | 即使 Md=fp16，也按 32 位元素传输 16 个（§2.6 "For mls.1r and mss.1r, E = AME_UNIT_DATATYPE_SIZE and P = 1"）。**它传的是"unit datatype 的 rm 图像"而非 raw bits**（§2.6 第 1020-1022 行）——E=32 时位模式原样 | 否 |
| `mss.1r` | §6.128 | 固定 E=32，不读 Md | 同上 | 否 |
| `mls.rm` | §6.50 | **传输**：E=sizeof(Md) | E=16，P=pack_factor=2：从内存连续读 `P×16×16 = 512 bit = 64 字节`，**两个 packed square** 装入一个 M 寄存器（§2.6.1 "a packed datatype transfers pack_factor squares in a single instruction"） | **是**：传输 64 字节而非 32；元素按 16 位排布 |
| `mls.cm` | §6.49 | 传输 | 同上，列主序 | 是 |
| `mss.rm` | §6.130 | 传输 | 写 64 字节，两个 square 展开 | 是 |
| `mss.cm` | §6.129 | 传输 | 同上 | 是 |
| `mls.st` | §6.51 | 传输 | `.st` 有 N=4 段，每段 `P×N×E = 2×4×16 = 128 bit = 16 字节`（§2.6 "Segment i contains P * N * E bits"）；"the .st forms place the sub-squares side by side within each row"（§2.6.2） | **是**：段大小从 16 字节（i32 的 4×32）变为 16 字节（2×4×16）——**恰好相同**！但段内布局不同：i32 是 4 个 32 位元素，fp16 是 2 个 square × 4 个 16 位元素并排 |
| `mls.tst` | §6.52 | 传输 | `.tst` 有 `P×N = 8` 段（§2.6 ".tst has P * N segments"），每段 `N×E = 64 bit = 8 字节`；"the .tst forms stack them vertically" | **是**：段数 4→8，段大小 16→8 字节。stride 语义随之变化 |
| `mss.st` | §6.131 | 传输 | 同 mls.st | 是 |
| `mss.tst` | §6.132 | 传输 | 同 mls.tst，8 段 | 是 |
| `mzero.2d.m` | §6.142 | **门控 + 语义零** | `zero(fp16)` = 16 个 16 位 +0.0 = 32 字节全 0 | 否（位全 0，与 i32 相同） |
| `mzero.2d.acc` | §6.141 | 门控 + 语义零 | 同上 | 否 |
| `mbcast.m.x` | §6.31 | **转换**：src=X[rs2] → dst=Md[md] | `sizeof(src)=16 < XLEN=64` → 只用 X[rs1] 低 16 位；转换 fp16→fp16 / i32→fp16 / fp16→f32 等；舍入模式由**目的**描述符 bits[25:22] 决定（§6.2.3）；溢出 → ±Inf（描述符 Inf=1）+ `amefflags.OF` | **是**：这是唯一有真正数值语义的指令 |

**对生成器的直接影响（16 位元素）**：
- **`.rm/.cm` 传输量翻倍**（64 字节）：`case_recipe.py` 的 `buffers` 可以任意长度，不是障碍；但 `gen_variant.size_for()` 和 `st_image/tst_image` 都硬编码 `N=4, NELEM=16, 32 位字`，(b) 类 transform 需要参数化 E 和 P
- **`.st/.tst` 的段结构变了**：现有 `st_image(t, stride, size)` 假设每段 4 个 32 位字；fp16 下 `.st` 每段仍是 16 字节但内含 8 个 16 位元素（2 square × 4），`.tst` 变成 8 段 × 8 字节。**这是最容易出 gem5 bug 的地方**，也是最值得设计探针的地方
- **read-back 路径**：`gen_variant.readback_desc` 用 `mbcast.m.x ... rs2=I32` 把描述符广播到 M 再 `mmove32.x.m` 读出。fp16 目的寄存器要用 `mmove32.x.m` 读 32 位——规范 §6.68 说它"does not read Md"，所以**读回不受类型影响**，但读出的是两个 16 位元素拼成的 32 位字

### 4.3 `case_recipe.py` 的 16 字 × `mmove32` 预置是否成为障碍？

**结论：不是障碍，`move_tile` 不需要改；需要的是 (1) `TYPES` 表加两项，(2) 生成器层面按类型计算传输量。**

逐条核对 `case_recipe.py`：

| 代码位置 | 现状 | 对 fp16/bf16 的影响 | 是否需要改 |
|---|---|---|---|
| 第 12 行 `TYPES = {"i32":…, "u32":…, "f32":…}` | 三个命名类型 | 加 `"f16": 0x14300110, "bf16": 0x20300110`。**注意**第 94 行已支持 `integer(dtype, 32)`——JSON 里写 `"types": {"m3": "0x14300110"}`（裸十六进制字符串）**现在就能用**，不改代码 | 可选 |
| 第 67-76 行 `move_tile`：`li t3, 16` 循环 16 次，每次 `mmove32.m.x`/`mmove32.x.m` 读写 4 字节 | 固定 16 × 32 位 = 64 字节 | **无影响**。`mmove32` 按 32 位元素操作，"independent of the configured datatype Md[md]"（§6.64），"never sets amestatus.UN"。一个 M 寄存器 = 16×32 位 = 64 字节（N=4, UDS=32），16 次 32 位 move 正好填满 | **不需要** |
| 第 101 行 `values(symbol, words(data_words, 16))` | tiles 固定 16 个 32 位字 | 预置 M 寄存器时用 32 位视角写 64 字节——fp16 下就是 32 个 16 位元素（2 square × 16）。JSON 里仍写 16 个 32 位字，**语义上每个字 = 两个 fp16 元素**（小端：低 16 位是元素 2k，高 16 位是 2k+1，§2.6 "lowest-addressed byte contains bits 7:0"） | **不需要**（但生成器算 tile 时要按 16 位打包） |
| 第 161-167 行 expect 读回：`words(value, 16)` + `move_tile(read=True)` | 固定 16 字 | 同上，读回 64 字节原始位 | **不需要** |
| 第 111 行 `buffers` 的 `words(data_words)` | 任意长度 | `mls.rm` fp16 读写 64 字节 = 16 个 32 位字——**恰好等于一个 tile 的字数**，buffer 长度够用 | **不需要** |
| 第 126 行 `la {reg}, {symbol}+{4 * offset}` | 指针只能按 4 字节对齐 | fp16 的 `element_bytes = 2`，base 需 2 字节对齐；4 字节对齐自动满足 | **不需要** |
| 第 133-140 行 `initial_status` 检查 | 假设 setup 后 UN=0 | 若 gem5 不支持 fp16，`types` 块里的 `msettyp` 就 UN → UNRESOLVED。**这正是探针要区分的**，所以探针不能用 `types` 块（见 §4.4） | 不改，探针绕开 |

**真正的障碍在生成器**（`gen_variant.py`）：
- 第 38-42 行 `N=4, NELEM=16, I32/U32/F32` 常量——`tile()` 生成 16 个 32 位值，fp16 下要生成 32 个 16 位值并打包成 16 个 32 位字
- 第 177-243 行 `size_for / st_image / tst_image / st_load_expect / tst_load_expect` 全部假设 E=32、P=1、`.tst` 4 段——fp16 下 `.tst` 是 8 段 × 8 字节，公式要重写为参数化 `(E, P)`
- 第 124-129 行 `set_type` 断言 `dtype in DTYPE_NAME.values()`——加 fp16/bf16 到 `DTYPE_NAME` 即可，但**只有 gem5 支持后才能加**（否则 setup UN）

**最小改动清单**（按优先级）：
1. `case_recipe.py`：`TYPES` 加两项（可选，裸十六进制已可用）
2. `gen_variant.py`：加 `E_BITS = {"i32":32, "u32":32, "f32":32, "f16":16, "bf16":16}`，`PACK = lambda d: 32 // E_BITS[d]`；`tile()` 按 E 生成；`size_for/st_image/tst_image/*_load_expect` 参数化 E、P
3. `mutate.py`（新）：(b) 类 transform 同样参数化 E、P；先只对 E=32 的 (a) 类和 `mzero`/`mbcast` 的 fp16 版本做（这两个不需要重算传输量）

### 4.4 验证 fp16/bf16 在 gem5 上是否受支持的最小探针 JSON

**设计约束**（来自约束表 §1.1 实测修正 + 用户说明）：
- `types` 块只能写受支持的描述符——否则 setup 阶段就 UN，框架判 UNRESOLVED
- `types` 块在 `before` 之前执行；`acquire:false` 的用例不能有 `types` 块
- UN 是 sticky，标准探测手法（§7.1 Listing 1）：`csrwi amestatus, 0` → `msettyp` → `csrr amestatus` → `andi 1`
- **但框架的 `before`/`after` 只接受 `inventory` 里的 AME 指令**（`case_recipe.py` 第 57-61 行 `insn()` 调 `encode(inventory[name], …)`），**不能插 `csrwi`**（约束表 §7 遗留第 3 条已指出）
- 框架在 `acquire` 后、`before` 前、`expect` 含 `amestatus` 时会采样 `ztt_initial_status` 并检查 == `initial_status`（默认 0）

**绕法**：acquire 后 UN 本来就是 0（新 grant 的 CSR 复位值，§5.3.1），所以**不需要 `csrwi`**——把 `msettyp` 放进 `before`，目标指令用一个"透传"指令，然后 `expect.amestatus` 读 UN。

**探针 1：FP16 是否被接受为 M 描述符**

```json
{
  "instruction": "mgettyp",
  "fields": {"rd": 10, "ms1": 3},
  "before": [
    ["msettyp", {"md": 3, "rs1": 11}]
  ],
  "registers": {"a1": "0x14300110"},
  "expect": {"amestatus": 0}
}
```

**读法**（已用 `case_recipe.build()` 对 6 个探针做 dry-run，全部被框架接受；生成的汇编顺序为 `acquire → types 块 → before → initial_status 采样 → 目标 → amestatus 采样 → after`）：
- `UNRESOLVED initial amestatus=0x00000001` → **gem5 不接受 fp16**：`before` 里的 `msettyp` 置了 UN，被紧随其后的 `initial_status` 采样捕获。**这是"不支持"的信号，不是框架故障**——与约束表 §1.1 实测修正（msettyp 乱码 → UN 且不写 Md）一致
- `PASS` → gem5 接受 fp16（UN 保持 0），目标 `mgettyp` 正常执行，`amestatus` 仍为 0
- `FAIL`（`check_state("amestatus")` mismatch）→ `msettyp` 没置 UN 但 `mgettyp` 置了——不太可能，若出现值得深究
- `UNRESOLVED profile` / `UNRESOLVED case setup` → 真正的基础设施问题（profile 不符或 acquire 失败）

**探针 2：BF16**

```json
{
  "instruction": "mgettyp",
  "fields": {"rd": 10, "ms1": 3},
  "before": [
    ["msettyp", {"md": 3, "rs1": 11}]
  ],
  "registers": {"a1": "0x20300110"},
  "expect": {"amestatus": 0}
}
```

**探针 3：同时读回描述符值**（确认 gem5 存的是原值而非规范化值——约束表 Q8 的 gem5 行为是"拒绝则不写"，接受时应存原值）

```json
{
  "instruction": "mgettyp",
  "fields": {"rd": 10, "ms1": 3},
  "before": [
    ["msettyp", {"md": 3, "rs1": 11}]
  ],
  "after": [
    ["mbcast.m.x", {"md": 30, "rs1": 10, "rs2": 12}]
  ],
  "registers": {"a1": "0x14300110", "a2": "0x40000020"},
  "types": {"m30": "i32"},
  "expect": {
    "m30": ["0x14300110","0x14300110","0x14300110","0x14300110",
            "0x14300110","0x14300110","0x14300110","0x14300110",
            "0x14300110","0x14300110","0x14300110","0x14300110",
            "0x14300110","0x14300110","0x14300110","0x14300110"],
    "amestatus": 0
  }
}
```

**注意**：探针 3 的 `types.m30 = i32` 是受支持的（gem5 已验证），所以 setup 不 UN。`mbcast` 的 src 是 i32（a2=0x40000020），dst 是 m30 的 i32——与被探的 Md[3] 无关，`mgettyp` 只读描述符不读数据。这是 `gen_variant.readback_desc` 的手法。

**探针 4：fp16 下 `mls.rm` 是否传输 64 字节**（只有探针 1 PASS 后才有意义）

```json
{
  "instruction": "mls.rm",
  "fields": {"md": 3, "rs1": 10},
  "types": {"m3": "0x14300110"},
  "buffers": {
    "src": ["0x00010000","0x00030002","0x00050004","0x00070006",
            "0x00090008","0x000B000A","0x000D000C","0x000F000E",
            "0x00110010","0x00130012","0x00150014","0x00170016",
            "0x00190018","0x001B001A","0x001D001C","0x001F001E"]
  },
  "registers": {"a0": {"buffer": "src", "word": 0}},
  "expect": {
    "m3": ["0x00010000","0x00030002","0x00050004","0x00070006",
           "0x00090008","0x000B000A","0x000D000C","0x000F000E",
           "0x00110010","0x00130012","0x00150014","0x00170016",
           "0x00190018","0x001B001A","0x001D001C","0x001F001E"],
    "amestatus": 0
  }
}
```

**读法**：内存放 32 个 16 位元素（0x0000..0x001F），小端打包成 16 个 32 位字。§2.6 "Packed squares occur in ascending slot order; within each square, elements occur in row-major order"——所以 M[3] 的 64 字节应与内存 64 字节**逐字节相同**。若 gem5 只传了 32 字节（后 16 字节是 0 或旧值）= 没实现 pack_factor。**这个探针用了 `types` 块，前提是探针 1 已 PASS。**

**探针 5（可选）：对照 Int16**——把探针 1 的 `a1` 换成 `0x40000010`（Int16），区分"gem5 不支持 16 位元素"和"gem5 不支持 16 位浮点"。

**探针 6（可选）：fp16 的 `mzero`**

```json
{
  "instruction": "mzero.2d.m",
  "fields": {"md": 3},
  "types": {"m3": "0x20300110"},
  "tiles": {"m3": ["0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF",
                   "0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF",
                   "0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF",
                   "0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF","0xFFFFFFFF"]},
  "expect": {"m3": [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0], "amestatus": 0}
}
```

**执行方式**：`bash isa/run.sh case <probe>.json`。每个探针约 1 分钟（gem5 minor CPU）。

**已验证的部分**：6 个探针 JSON 均已通过 `case_recipe.build()` 的 dry-run（生成 `case.S`/`case.c`，无 gem5）——字段白名单、编码范围、`types`/`before`/`after` 顺序都合法。探针 4 的 buffer 数据是 32 个 16 位元素 `0x0000..0x001F` 按小端打包成 16 个 32 位字（字 i = `((2i+1)<<16) | 2i`）。

**未验证的部分**：我**没有在 gem5 上运行**任何探针，上面"读法"里的 PASS/UNRESOLVED 分支是规范推导 + 框架代码推导，不是实测。

---

## 5. 有没有更合适的方法：面向"模拟器 ISA 符合性测试"的公开方法评估

**只简要评估**，与 MutaKernel 的取舍并列。

| 方法 | 范式 | oracle | 对 Ztt/gem5 的适配度 | 与 MutaKernel 的取舍 |
|---|---|---|---|---|
| **riscv-dv**（Google/lowRISC，RISC-V 处理器随机测试生成器） | 生成式：从指令数据库随机生成**汇编序列**，带寄存器依赖跟踪（`rcg`）、覆盖率闭环（functional coverage → seed 调整） | **Spike / 参考模型**（ISS）比对最终寄存器/内存快照；或 hand-coded 自检 | **中**。它是为标准 RV32/64 指令设计的，扩展自定义指令要改 generator + ISS 两端；但它的"指令数据库 + 随机序列 + 覆盖闭环"与我们 `gen_variant.py` 的思路同源。**没有 ISS 可比**是硬伤（除非自己写 Ztt 参考模型） | riscv-dv 是生成器，MutaKernel 是测试套件评估器；我们已经在走 riscv-dv 路线（`gen_variant`），MutaKernel 补的是"评估"这一环 |
| **DifuzzRTL**（HPCA 2021，处理器 RTL fuzzing） | 生成式：对 RTL 做**差分模糊测试**，用覆盖率（line + toggle）引导 mutation | **两个实现**：RTL vs ISS（或两个 RTL 配置） | **低**。我们没有第二个 Ztt 实现；gem5 是 C++ 模拟器，RTL 覆盖率工具不适用。但其"用 mutation 而非纯随机、用覆盖率引导"的思路与 MutaKernel 的位点指纹同源 | 都依赖"两个实现"；DifuzzRTL 的覆盖率引导比 MutaKernel 的位点指纹更重（需要 RTL instrument），我们没有这个基础设施 |
| **处理器随机测试 + 参考模型**（经典：IBM Genesys-Pro、Intel MicroGP、学术界 RaPS等） | 生成式：约束随机 + 参考模型比对；RaPS 用"倾向性激活罕见微架构场景" | **手写参考模型**（ISS 或功能模型） | **中-高**（如果愿意写模型）。我们已有雏形：`gen_variant.py` 内置的手算模型（`st_image` 等）就是一个**部分参考模型**；`pilot/reference.py` 是另一个。把它独立出来、用标量 RISC-V 汇编实现，就是"参考模型" | 这是 RVISmith 笔记 §3 已列的"手算参考模型"路线。MutaKernel 的增量价值是：**不需要完整参考模型**也能做 (a) 类等价变异——这恰恰是参考模型路线最贵的部分 |
| **（补充）RISC-V Architectural Test Framework / compliance suites** | 手写定向测试 + 签名（test-signature）比对 | 预期值手算 | 这就是我们 `cases_r1/*.json` 的路线。覆盖靠人，不靠工具 | MutaKernel 的探针思路可以把手写用例"自动化扩展"为 N 个变异体，是对手写路线的直接增强 |

**综合建议**：
1. **短期**（本迭代）：`mutate.py` 做变异探针（MutaKernel 方法论）+ `gen_variant.py` 做覆盖引导生成（RVISmith/riscv-dv 路线）。两条腿，不冲突。
2. **中期**：把 `gen_variant` 里的 `st_image/tst_image/*_load_expect` 抽成独立 `ztt_model.py`（参数化 E、P、N），既是生成器的预期来源，也是 (b) 类变异的 transform 函数，还是未来的"参考模型"。
3. **不建议**：移植 MutaKernel 代码（torch 依赖、CUDA 解析器、KernelBench 结构，三层都与 Ztt 无关）；也不建议引入 riscv-dv 全套（学习成本 > 对 19 条指令的收益）。

---

## 6. 风险与局限：MutaKernel 的哪些假设在"模拟器 + 规范"下不成立

| # | MutaKernel 的假设 | 在 Ztt/gem5 上的现实 | 后果 / 应对 |
|---|---|---|---|
| A1 | 有一个**独立的 reference 实现**可差分 | 只有规范文本（人读）+ gem5。没有机器可执行的参考 | 两路/三路差分退化为"种子 vs 变异体"同实现差分。只能检出**规范能证明应有差异/无差异**的情况。规范沉默点（Q1/Y3）无法判定 |
| A2 | 待验证对象是**数值程序**，输出是张量，容差有意义 | 待测是 ISA 实现，状态是寄存器/内存/CSR 的**位**，无容差 | oracle 的 dtype/device/layout/NaN 位置层全部用不上；只剩"逐位相等"。但 `exact_equal` 与 `within_tolerance` 分离的**思想**仍有用（LD-16 的 f32 NaN 位模式） |
| A3 | 变异体**编译失败 = STILLBORN**，从分母剔除 | JSON 变异后总是"可编译"（`case_recipe.py` 只校验字段白名单和编码范围）；但语义上可能**不可执行**（如 stride 巨大 → fault） | 没有 STILLBORN 类别；(c) 类 trap 预期覆盖了"不可执行"。但**框架拒绝的 JSON**（字段越界、`types` 写了不支持的描述符）要单独归 INCONCLUSIVE(infra) 而非剔除 |
| A4 | 非确定性（GPU 竞态）需要 repeated 维度 | gem5 是确定性的（同 seed 同输入同结果） | repeated 维度无意义；但**不同 gem5 版本/配置**（`--cpu minor` vs `o3`）可以当"重复维度"的替身——ISA 语义不应随 CPU 模型变 |
| A5 | 等价检测 Layer 2 靠 100 轮随机 bitwise | 确定性系统跑 1 轮 = 100 轮 | 等价判定只需 Layer 1（规范证明）。但**规范证明等价而 gem5 表现不同** = gem5 bug，这比 MutaKernel 的"等价探针无测试价值"更有价值 |
| A6 | RealismGuard 用真实 LLM 错误日志校准算子 | 没有真实 gem5 bug 库 | 算子的"现实性"无法验证。初始 bug 模式库 = 约束表 §5 的 11 个模糊点 + 踩坑记录（case.3Azw4S / vCGYsh / xXlAYf） |
| A7 | 契约可以**机器校验**（shape/dtype/value_domain） | 我们的"契约"是约束表 §0.1 的执行优先级表 + 良定义条件，目前是人读的 Markdown | 需要把优先级表编码进 `mutate.py` 的 `predict_outcome()`。**契约冻结先于观测**在这里的含义：先按规范写 `predict_outcome`，再跑 gem5；gem5 不符时不能改 `predict_outcome`（那是 Y3 式的规范张力，要单列） |
| A8 | 探针存活 = **测试套件**的盲区 | 没有"测试套件"可评估；gem5 是被评估者 | 语义反转：存活 = gem5 偏离规范或规范模糊。**不能直接用 MutaKernel 的 mutation score 口径** |
| A9 | 位点指纹基于源码 AST/正则 | 我们的"源码"是 JSON，位点 = 字段 | 指纹退化为"该种子已覆盖哪些维度"，信息量远小于源码指纹。但 JSON 结构化程度高，`find_sites` 几乎零成本 |
| A10 | 压力输入（near_overflow/denormals 等 21 策略）作用于浮点张量 | 只对 mbcast 的 f32/f16/bf16 转换有意义；load/store/move 是位传输，数据分布无关 | 21 策略中只有 `near_overflow`（→ Inf + OF）、`denormals`、`near_zero`（-0.0）三种对 BC 算子有用。约束表 §7 第 5 条"标量 0/7/-7/INT_MIN/INT_MAX/0xFFFFFFFF"已够 |
| A11 | 规范是完整无歧义的（PyTorch 参考实现即规范） | Ztt v0.6 有 11 个已识别的模糊点（约束表 §5） | MutaKernel 没有"规范沉默"这个类别。我们要加第四类 **probe**（`gen_variant.py` 已有此设计）：只记录 actual，不判定 |
| A12 | 单次验证调用是毫秒级，可以 93 次/变异体 | gem5 minor CPU 启动 + 模拟 ≈ 1 分钟/用例 | 预算要按**十**量级规划，不是百。P0 算子（§3.5）控制在 ~30 个用例 |
| A13 | 变异后程序在**同一信任域**执行，不做对抗性防护 | 同样成立（gem5 不是对抗性的） | 无影响 |
| A14 | `candidate_crash` = FAIL | gem5 自身 panic（C++ assert、`panic()`）≠ guest trap | 必须区分：guest 内 `trap mcause=` 行是 ISA 行为；gem5 的 `panic` / `fatal` 是基础设施故障 → INCONCLUSIVE。`run.sh` 目前只看 exit code 和 `PASS case` 字样，**建议加一行 grep** |

---

## 附 A：MutaKernel 仓库与 `方法V2_*` 文档的出入

| 项 | 仓库代码 | 方法学文档 | 以哪个为准 |
|---|---|---|---|
| Block1/2/3/5 文档 | 文件头自标 "Historical pre-FSE design/result note ... obsolete pilot protocol" | `方法V2_00` §1.1 说 V1 数字降级为 pilot | **以 `方法V2_*` 为准**；Block 文档只用于理解算子细节（算子实现本身未变，`方法V2_03` §三说 "完整继承 V1"） |
| EMD 等价检测 | `equivalent_detector.py` 仍是 Layer 0-2 + static rules | `方法V2_05` 要求输出证据向量 + 四级等级 + q_pre | 代码是 V1 形态 + 部分 V2（`static_equiv_rules.py` 已有 `machine_proof()`）；证据向量 schema 未在本地源码中找到实现 |
| 三路差分五值判定 | `src/cse/verdict.py` 存在（4 KB），未详读 | `方法V2_06` 定义 SPEC_VIOLATION 等五值 | 文档是设计稿（"2.0-draft-1"），`方法V2_06` §四自己说 "重构 → `src/cse/engine.py`（建议）"——**即尚未实现** |
| 位点指纹 | `fingerprint.py` 已实现，`build_site_fingerprint()` | `方法V2_03` §3.3 | 一致 |
| 位点定向计划 | `src/validator/site_directed.py`（8 KB），`方法V2_08` §七.2 说 `derive_site_directed_plan` 已实现并测试锁定 | — | 一致 |
| 1,646 探针 / 939 killed 等数字 | `LEGACY_RESULT_VALIDITY.md` 标 `REQUIRES_RERUN` | `方法V2_00` §1.1 "全部降级为 pilot 证据" | 一致：**不可引用** |

## 附 B：本报告未读/未验证的清单

- 未读：`src/mutengine/operators/{arithmetic,gpu_parallel,ml_semantic,llm_pattern}.py` 的实现细节（只读了 `base.py` 和 Block1 文档对它们的描述）；`src/mutengine/realism_validator.py`；`src/stress/*`；`src/cse/verdict.py`；`scripts/*`；`方法V2_04/07/09` 和 `old_*` 系列文档
- 未运行：MutaKernel 任何代码；§4.4 的探针 JSON 只过了 `case_recipe.build()` dry-run，未跑 gem5
- 未确认：gem5 是否接受 fp16/bf16 描述符；`ame.acquire` rd≠5 的异常（任务说明提供，本地结果文档未见）
- 未核对：`instructions.csv` 与 PDF §6.3 编码表的一致性（只用 csv 做了 `encode()` 的字段名确认）
