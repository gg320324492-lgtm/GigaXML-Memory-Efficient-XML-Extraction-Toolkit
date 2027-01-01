# GigaXML 全系统提升计划（Master Plan）

| 项目 | 内容 |
|---|---|
| 版本 | v1.0 |
| 制定日期 | 2026-12-27 |
| 制定角色 | 主会话 / 主指挥（Claude Code） |
| 证据来源 | `audit/first-principles` 分支提交 `3172499`：`docs/first-principles-audit.md` + `docs/audit/*`（脚本与原始数据）；主会话复核意见；既有桌面 UI 设计文档 `docs/desktop-ui-redesign.md` |
| 适用范围 | `src/gigaxml/` 核心流水线、inspection、CLI、`src/gigaxml/web/`、`src/gigaxml/gui/`、`web/static/`、`tests/`、`benchmarks/`、CI 与文档 |
| 硬约束 | 不新增依赖/硬件/服务资源；不牺牲功能、正确性、稳定性、可维护性；默认单进程路径必须保持**内存有界**（CSV 峰值增量 ≤ 基线 +1 MiB）；默认行为与输出字节不变 |
| 不在本轮 | 编译型解析/抽取（Rust/C/Go 扩展）——单列为需产品/架构决策的 R&D 项 |

---

## 0. 一页摘要（给决策者）

1. **事实基线**：`s100.xml`（100.655 MiB / 291,200 条记录，6 字段 CSV）完整写出 6.566s（44,351 rec/s），CLI 端到端 8.391s（34,704 rec/s），峰值 32.26 MiB / 增量 4.91 MiB；`s400.xml`（403.451 MiB / 1,164,800 条）完整写出 30.463s（38,236 rec/s），峰值 32.30 MiB / 增量 4.89 MiB。**内存有界性真实成立。**
2. **成本结构**：时间不在 lxml 的 C 解析，而在 Python 逐事件（3.64M 次 start/end）、逐字段 `findall` + `normalize_text`、逐单元格 `_render`。单核有界路径的实测上限约当前完整流水线的 **1.2–1.3x**；即使把 `tag=` 过滤带回来也只有 1.6x 左右且**违反内存有界**（峰值 1.29 GB / 120 MB 并随输入线性增长）。
3. **原始吞吐 100x 在当前约束下不成立**：8–16 进程按记录边界分块 + 直接抽取 + CSV 写出，`s400` 实测 366,698 rec/s（较 CLI 12.7x，乐观上限）；完整字段层估算 240k–310k rec/s（**6–8x**）。32 进程反而退化，串行切块/启动/写出使 Amdahl 上限明显低于线性。要接近 100x 必须引入编译型核心或改变依赖。
4. **100x 在“感知延迟”维度成立**：4 GiB 文件上 `sample -n 20` 估算约 0.4–0.7s，而 README 全量 `inspect` 声明 284.67s（**约 400–700x**，估算）；只扫描前 10 MiB 做“初步候选发现”约 1.05s（`s10` 实测），约 **240–280x**（估算）。代价是样本偏差与“精确计数仍需全量扫描”，必须显式标注。
5. **最大可删减工作不是解析器，而是桌面端 4 次全量 inspect**：一次典型桌面流程 7.513 + 7.416 + 8.028 + 12.211 = **35.168s**，其中 4 次全量扫描；消除 3 次后预计降到约 8s（**约 4.4x** 交互提升，8s 为估算待验证）。这是当前投入产出比最高的优化。
6. **治理缺口**：`tests/web` 47 个测试不在 CI；GUI 通过 `gigaxml.config` 传递加载 `lxml`/parser 而 AST 守卫未查；README 与 `inspect.py` docstring 声称 `inspect` 不读全文档但实测为全量扫描（`s100` 9.197s）；`inspect --infer-types --json` 花 5.96s 采样但 `value_samples` 不进入 JSON；`docs/` 被 `.gitignore:60` 忽略。
7. **执行顺序**：P0（1–2 天）先修真相与门禁 + 单核快路径 + 桌面去重复扫描；P1（1–2 周）共享 parser-free 模型、有界类型推断、可选采样 inspect、writer/CLI 微优化、CI/guard 加固；P2（2–4 周）opt-in 并行分块、桌面 UI Phase 1–3、双 UI 产品决策；R&D 单列编译型核心。

---

## 1. 第一性原理：我们要提升的“能力”是什么

GigaXML 的核心能力定义（沿用审查报告 §1.1）：

> 在**内存有界**的前提下，把任意大型 XML 文档按配置转换为**类型正确、可恢复、可审计**的表格流；同时让用户在不知道 schema 的情况下，以可接受的交互延迟发现记录路径、生成配置、预览并启动运行。

因此“提升”不是单一吞吐数字，而是六项可测能力 + 一项体验能力：

| 编号 | 能力 | 指标 | 当前基线 | 计划目标（默认路径） |
|---|---|---|---:|---:|
| C1 | 全量抽取吞吐（单核有界） | rec/s、秒、输出 sha256 | CLI 34,704 rec/s / 进程内 44,351 rec/s | **+15–20%**（单核快路径）；opt-in 并行另计 6–13x |
| C2 | 延迟 / 首次反馈 | 秒 | `sample -n 20` 0.379s（s100）；`inspect` 9.197s（s100）/ 33.145s（s400） | 4 GiB 上首批行约 0.4–0.7s；初步候选发现约 1.05s（`s10` 实测） |
| C3 | 内存有界性 | peak MiB、delta MiB | 32.26 / 4.91（s100）；32.30 / 4.89（s400） | 默认路径不退化（≤ 基线 +1 MiB）；并行 opt-in 单列预算 |
| C4 | 交互效率 | 秒、全量扫描次数 | 桌面 35.168s / 4 次 inspect；Web inspect 7.41s + sample 0.322s + extract 7.226s | 桌面 ≤ 10s / 1 次 inspect；Web 流程不退化 |
| C5 | 正确性 / 可恢复性 | 输出字节、行数、测试通过数 | 2,119 测试；非性能 2,088 passed + 2 标签环境失败 + 1 skip | 全量测试保持通过；新增语义锁测试；输出哈希不变 |
| C6 | 可维护性 / 交付成本 | 重复实现、CI 覆盖、导入边界 | `tests/web` 47 未入 CI；约 80–150 行重复配置逻辑；GUI 传递加载 lxml | Web 入 CI；共享 parser-free 模块；GUI 严格无 parser |
| C7 | 产品体验（桌面 UI） | 导航/空状态/反馈/可达性 | 8 个纯文字页签、空状态贫瘠、无图标/快捷键 | Phase 0–3 落地 C1/C4 视觉体系与交互反馈 |

**北极星指标**：`C1 × C4` 的“单位时间有效产出”——用户在标准 100 MB / 4 GB 文档上从打开到拿到首行/完成抽取的总耗时，同时所有正确性与内存门槛不变。

**反指标（必须同时盯住）**：峰值内存、输出 sha256、错误语义、测试通过数、CI 时长、代码重复度、GUI 进程是否加载 parser。

---

## 2. 根因诊断（为什么现在不够好）

| 根因 | 证据（审查报告/代码） | 影响 | 对应工作流 |
|---|---|---|---|
| R1 Python 逐事件循环占据解析大头 | `streaming.py:362-460`，3.64M start/end 事件；cProfile `__iter__` 4.417s/14.543s | 单核 parse 2.4–2.8s 已接近 lxml 有界下界 | WS1 |
| R2 每字段 `findall` + 每值 `itertext().join().split()` | `fields.py:255-266`、`:384-414`；`normalize_text` 1,164,800 次 / 1.019s；`str.join` 2.9M 次 | 抽取约 3.5–4.0s，是最大可优化 Python 成本 | WS1 |
| R3 逐单元格 `_render` + 逐行生成器 + `_check_batch` | `writers.py:395-411, 461-478`；`_render` 1,747,200 次 | writer-only 0.6–0.8s | WS4 |
| R4 桌面面板各自起 CLI 子进程、各自全量 inspect | `execution.py:404-432`、`structure.py:586-626`、`fields.py:317-360`；实测 4 次全量 = 35.168s | 用户等待放大 4 倍；典型流程 35s 中 ~27s 是重复工作 | WS2 |
| R5 桌面端面板间状态不共享 | `main_window.py:439-476` 未把 doc/report/config 传给 Execution；Web 已共享 doc/draft | 用户手动重填、错配风险 | WS2 |
| R6 配置校验/候选生成在 Web 与 CLI 两套实现 | `web/workspace.py:169-250, 279-332` vs `config.py` / `inspection/config_generator.py:64-213` | 规则漂移；约 80–150 行重复；GUI 被迫通过 `config.py` 传递加载 lxml | WS3 |
| R7 `inspect --infer-types` 全量值采样 | `inspection/scanner.py:400-405`；实测 15.314s vs 9.354s（+64%）；`value_samples` 未进入 JSON（`models.py:183-226`） | 桌面 Fields 每次重生成 +12.2s；JSON 场景白花 5.96s | WS5 |
| R8 `inspect` 只能全量扫描 | 实测 s100 9.197s / s400 33.145s；README 4 GiB 284.67s | 大文件首次反馈慢；文档还错误宣称不读全文档 | WS5 + WS6 |
| R9 门禁盲区 | `.github/workflows/test.yml:140` 与 `tools/ci_selfcheck.py` 不含 `tests/web`；`test_gui_no_parsing.py:52-58` 仅查直接导入 | Web 回归可悄悄进主干；GUI “无 parser” 承诺不成立 | WS6 |
| R10 桌面 UI 只是 QSS 皮肤 | 8 个纯文字页签（`main_window.py:172-182`）、无图标/快捷键、空状态贫瘠、内联颜色 8 处 | 点击反馈弱、首次使用“初心感” | WS7 |
| R11 checkpoint 无法快速跳过 | `cli_pkg/extract_cmd.py:218-222`；s100 从 100k 恢复 8.189s ≈ 全量 | 中断恢复在中段几乎无收益 | 不删；P2 由并行分块顺势解决（按块恢复） |

---

## 3. 战略框架：四层出击

```
                   ┌──────────────────────────────────────────────┐
  L4 R&D / 决策层  │ 编译型流式核心（需依赖决策） · 双 UI 去留决策    │  单列，不进默认路线图
                   ├──────────────────────────────────────────────┤
  L3 规模层(P2)    │ opt-in 并行分块  ·  可选报告缓存  ·  UI Phase 2-3│  高收益/高成本，严格门禁
                   ├──────────────────────────────────────────────┤
  L2 结构层(P1)    │ parser-free 共享模型 · 有界 infer-types · 采样    │  消除重复与全量扫描
                   │ inspect · writer/CLI 微优化 · UX Phase 1         │
                   ├──────────────────────────────────────────────┤
  L1 止血层(P0)    │ 文档纠错 · CI 门禁 · 单核快路径 · 桌面去重复扫描   │  低风险、可立即验证
                   └──────────────────────────────────────────────┘
```

### 3.1 指导原则

1. **先消除工作，再加速工作**：删掉重复的 3 次全量 inspect（4.4x）比把 parser 优化 18% 对用户更有感。
2. **先定义语义，再改快路径**：任何“快路径”必须输出字节完全一致；语义锁测试（混合内容/CDATA/空白/命名空间/注释/PI）先写后改。
3. **默认路径守内存，吞吐走 opt-in**：默认单进程有界；并行分块只能 `--workers N` 显式开启，默认 1，且单列内存预算。
4. **单一语义核心**：配置校验、候选→配置、报告模型只保留一份 parser-free 实现，CLI/Web/GUI 共用。
5. **真相优先**：README、docstring、审查报告中的数据必须与代码/实测一致；估算必须标注 `[估算]`，假设必须标注 `[假设]`。
6. **每次优化都可复现**：用 `docs/audit/` 脚本在全新子进程测 2–3 次取中位数，记录机器/版本/数据 sha256；不得用单次或带剖析的数字宣传。
7. **不赌不确定的收益**：每个阶段有停止条件与回退方案；未验证的假设只进 spike，不进主干。

### 3.2 目标叙事（产品口径）

- **能宣传的**：全量抽取单核快路径 +15–20%；桌面交互流程 ~4.4x；4 GiB 首次反馈约 0.4–1s（`[估算]`，来自 sample/前 10 MiB 实测外推）；opt-in 并行 6–13x（乐观/完整层估算，明确标注）。
- **不能宣传的**：“全量抽取 100x”。原始吞吐 100x 需依赖变更；把 sample/采样 inspect 的 100x 写成全量 100x 是错误表述。

---

## 4. 工作流总览与优先级

| 工作流 | 名称 | 优先级 | 预期收益 | 成本 | 风险 | 证据等级 |
|---|---|---|---|---:|---|---|
| WS0 | 基线与验证基础设施（先固化） | P0 | 防止回归、避免“优化了但说不清” | S | 低 | 实测 |
| WS1 | 核心单核快路径（normalize_text + reader） | P0 | 完整写出 -17.9%（7.071→5.808s，原型实测）；输出 sha256 一致 | M | 低–中 | 实测原型 |
| WS2 | 桌面端去重复扫描 + 状态共享 | P0 | 35.168s → 约 8s（约 4.4x，估算）；少 3 次全量 inspect | M | 中 | 实测+估算 |
| WS3 | 文档纠错 + CI/守卫加固 | P0 | 47 个 Web 测试进入门禁；消除错误声明；GUI 无 parser 承诺成立 | S | 低 | 实测 |
| WS4 | 共享 parser-free 配置/报告/工作台模型 | P1 | 去重 80–150 行；三端一致；GUI 去 lxml 传递导入 | M | 中 | 代码证据 |
| WS5 | inspection 策略：有界 infer-types + 可选采样 inspect + JSON 修复 | P1 | infer-types 15.3→约 9.4–10.1s（估算 -34%~-39%）；4 GiB 初步候选约 1s | M | 中 | 实测基础+估算 |
| WS6 | Writer/CLI 微优化 + 启动延迟 | P1 | 完整流水线约 3–6%；启动约 0.1s（估算） | S | 低 | 实测 writer-only |
| WS7 | 桌面 UI 设计系统与交互升级（Phase 0–3） | P0/P1/P2 | 导航/空状态/反馈/可达性；与 Web C1/C4 视觉统一 | M–L | 低–中 | 设计评审+截图 |
| WS8 | opt-in 并行分块抽取 | P2 | s400 16 进程直接抽取+CSV 366,698 rec/s（12.7x CLI 乐观上限）；完整层 6–8x | L | 高 | 乐观实测+估算 |
| WS9 | 报告缓存（可选） | P2 | 重复相同 inspect >1000x（窄场景） | M | 中 | 估算/假设 |
| WS10 | 双 UI 去留 / 共享工作台产品决策 | P2/决策 | 维护性；退役桌面端可减 ~9.8k 行 + PySide6 依赖 | L | 高 | 代码证据 |
| R&D | 编译型流式解析/抽取 | 单列 | 假设接近/超过 100x 原始吞吐 | XL | 高 | 假设；新增依赖 |
| 不建议 | 8 页签合并、默认并行、checkpoint 删除 | — | 无直接收益/破坏契约 | — | — | 审查结论 |

---

## 5. 各工作流详细设计

### WS0 基线与验证基础设施（P0，0.5 天）

**目的**：让后续每一项优化都有同一把尺子。

| 任务 | 内容 | 产出 | 验收 |
|---|---|---|---|
| WS0-1 基线固化 | 把审查分支 `docs/audit/` 的脚本/原始 JSON 作为唯一基准；在本工作区可复现 `measure_pipeline.py baseline` / `measure_pipeline.py formats` / `measure_pipeline.py inspect` / `measure_ui.py` / `measure_desktop.py` / `measure_optimized.py` | 写入本计划附录 A 的基线快照；`docs/audit/README.md` 的复现命令校验通过 | 同机 3 次中位数与报告差异 ≤10% 或已解释 |
| WS0-2 测试标签环境 | 确保 CI/评审环境 fetch 全部 release tags（`v0.9.0`–`v2.0.0`），否则 `test_benchmark_provenance.py` 2 项失败 | CI 脚本/本地命令注释说明；记录到审查报告争议点 10 | 全量非性能测试从 2088 passed+2 failed 变为 2090 passed |
| WS0-3 性能门槛不放松 | 基线门禁仍是 `benchmarks/perf_baseline.py` 的 60% 吞吐/60 MiB 峰值；优化后用实测决定是否更新参考值 | 决策记录 | 未经实测不得放宽门槛 |
| WS0-4 变更记录模板 | 每个优化 PR 必须附：改动文件、基准命令、优化前后中位数、输出 sha256、内存峰值、测试结果、停止条件检查 | PR 模板/Checklist | 主指挥 review 时逐项核验 |

**停止条件**：基线复测无法复现且无法解释 → 先解决测量方法，不进入优化。

---

### WS1 核心单核快路径（P0，2–3 天）

**目标**：在不改默认有界语义的前提下，把单核完整写出从 7.071s 降到 ≤5.9s（原型已 5.808s），输出字节完全一致。

**范围**：`src/gigaxml/fields.py`（`normalize_text`、`extract_record`）、`src/gigaxml/parser/streaming.py`（锚定路径匹配）、必要时 `src/gigaxml/run.py` 热循环。

**设计方案**：

1. **`normalize_text` 叶子快路径**（`fields.py:255-266`）：
   - `len(elem) == 0` 时直接 `elem.text`（空/None → `""`），仍做 `split()/join` 空白归一化，保持语义；有子元素回退 `"".join(elem.itertext()).split()`。
   - 更激进但不默认：对已验证无混合内容的字段预编译“纯文本读取器”；必须由语义测试开路。
2. **锚定 reader 匹配**（`streaming.py:347-360, 362-460`）：
   - `anchored=True` 时用 `record_depth` 计数与首个 mismatch 深度标记，避免每 start 调用 `_matches` 和切片构造 tuple；`any-ancestor` 路径保留栈比较。
   - 快速判断 `elem.tag == chain[-1]` 后再做链校验；不引入 `tag=` 过滤（内存红线）。
3. **不做的部分（本轮）**：不把 `extract_record` 改成固定 schema 的 C 式硬编码（只作为上限基准/原型，不进默认产品）；不引入新的 XML 库。

**预期收益**：完整写出 7.071 → 5.808s（-17.9%，实测原型），parse-only -6.3%，峰值 32.1–32.4 MiB 不增；CLI 端到端预计同向约 -10–15%（估算）。

**风险与缓解**：

| 风险 | 缓解 |
|---|---|
| 混合内容/嵌套元素语义变化 | 先补语义锁测试：`<a>x<b>y</b>z</a>`、CDATA、注释、PI、空白、嵌套同名字段、命名空间前缀/默认命名空间；与旧实现逐字节对照 |
| `normalize_text` 快路径对 `itertext` 边缘差异（CDATA 段、实体、tail） | 用 lxml 行为写黄金测试；任何差异立即回退 |
| `RecordPathError` 零匹配错误信息变化 | 保留现有错误测试 `test_record_path_chain.py`、`test_namespace.py` |
| 性能退化/回归 | 基准：`measure_optimized.py` 完整写出中位数 + parse-only；内存 `tests/performance/test_memory.py` |

**任务拆分**：

| ID | 任务 | 文件 | 估算 |
|---|---|---|---|
| WS1-1 | 补语义锁测试（先写、对旧实现跑通） | `tests/unit/test_fields.py`、`tests/integration/test_streaming.py` 等 | 0.5d |
| WS1-2 | `normalize_text` 叶子快路径 | `src/gigaxml/fields.py` | 0.5d |
| WS1-3 | 锚定 reader 快匹配（depth/mismatch 计数） | `src/gigaxml/parser/streaming.py` | 1d |
| WS1-4 | 基准复测与输出哈希对照 | `docs/audit/measure_optimized.py` | 0.5d |

**验收（全部满足才算完成）**：

- 3 次中位数完整写出 ≤ 5.9s（s100，6 字段 CSV），相对基线 -15% 以上；parse-only 不劣于基线；
- 输出 CSV/JSONL/Parquet sha256 与基线一致；行数 291,200；
- 全量非性能测试通过；`test_memory.py` 峰值增量 ≤ 基线 +1 MiB；
- `docs/audit/profile.json` 复测中 `normalize_text` / `__iter__` 时间下降，无新热点异常。

---

### WS2 桌面端去重复扫描与状态共享（P0，2–3 天）

**目标**：把桌面典型流程从 35.168s（4 次全量 inspect）降到 ≤10s（约 1 次 inspect + sample + 纯函数配置生成），并消除预览/执行的手填错配。

**现状证据**（`docs/audit/desktop.json`）：

| 步骤 | 耗时 | 触发 |
|---|---:|---|
| Execution `_probe_total` | 7.513s | 选源文件后全量 inspect 取总数 |
| Structure 分析 | 7.416s | 全量 inspect |
| Structure 选中候选示例值链 | 8.028s | `inspect --generate-config` + `sample -n 1`（点选即触发） |
| Fields 从候选重新生成（`--infer-types`） | 12.211s | 全量 inspect + 值采样 |
| **合计** | **35.168s** | 4 次全量 inspect |

**设计方案**：

1. **单一 Report 事实源**：`StructurePanel.report()` 产出的 inspect report 作为共享状态传给 `FieldConfigPanel` 和 `ExecutionPanel`；Execution 的进度分母直接使用 report 的候选计数，无 report 时进度条为 indeterminate（不猜总数）。
2. **候选→配置改为纯函数**：点击候选不再启动 `inspect --generate-config` 子进程；使用共享的 candidate→config 纯函数（见 WS4），保证与 CLI `inspect --generate-config` 语义/字节一致。示例值只启动 `sample -n 1`（约 0.3–0.4s）。
3. **Fields 从候选生成不再全量扫描**：复用同一个 report；`--infer-types` 只在有界样本上推断（WS5），不再触发全量值采样。
4. **同步 source/config 到 Execution**：`MainWindow._on_document_changed` / `_on_fields_changed` 同步到 `_execution`，用户显式修改优先（保留 override 语义）。
5. **受控更新测试契约**：现有 8 页签测试（`test_gui_window.py:110-125`）与八步测试保持；新增“点击候选/切换 Fields 不再启动 inspect 子进程”的计数断言（通过 monkeypatch `CliProcess`/记录命令）。
6. **子进程等待期间 UI 响应**：保留现有异步机制；长操作显示局部加载/禁用主按钮，避免重复点击。

**预期收益**：桌面流程 35.168s → 约 8s（估算，约 4.4x；由 1 次 inspect 7.4s + 1 次 sample ~0.4s + 纯函数生成毫秒级构成）；`s400` 预计省约 3×33s。**8s 为估算，必须用 `measure_desktop.py` 复测确认。**

**风险与缓解**：

| 风险 | 缓解 |
|---|---|
| 纯函数生成的配置与 CLI 输出不一致 | WS4 先完成共享实现；新增 CLI/Web/桌面三端对照测试（同一 candidate → 字节/语义一致） |
| GUI 加载 parser 违反守卫 | 与 WS4 一起拆 parser-free 模块；补 GUI 传递导入 AST 守卫（WS3） |
| 用户手动覆盖 source/config 被同步覆盖 | 区分“自动同步”和“用户显式编辑”标志；仅未显式编辑时同步；八步测试保障 |
| report 为空/损坏/过期 | 无 report 时退回明确的手动状态（不改默认 CLI 行为）；不展示过期数据 |

**任务拆分**：WS2-1 共享 report 传递（0.5d）→ WS2-2 候选纯函数生成 + 示例值 sample（1d）→ WS2-3 Execution 分母/同步（0.5d）→ WS2-4 新测试 + 基准复测（1d）。

**验收**：`measure_desktop.py` 复测流程 ≤10s（目标 8s）且 inspect 启动次数从 4 降到 1；配置与 CLI 一致（对照测试）；GUI 传递导入守卫通过；全量 GUI 集成测试通过。

---

### WS3 文档纠错 + CI/守卫加固（P0，0.5–1 天）

| 任务 | 内容 | 验收 |
|---|---|---|
| WS3-1 README/docstring 纠错 | `README.md:115` 的 "inspect does not read the whole document" 改为准确表述（全量扫描、但有界内存）；`src/gigaxml/inspect.py:1-5` 同步；确认 `README.md:431` 的 inspect 更慢示例在 1 GB 下是否成立（未重跑则改为 s400 实测口径或标注） | 文案与 `inspect` 实测一致；不夸大 |
| WS3-2 `tests/web` 纳入 CI | `.github/workflows/test.yml` 的 3 处 pytest 路径（:140/:231/:293）与 `tools/ci_selfcheck.py` 的 `TEST_DIRECTORIES` 加入 `tests/web`；`--cov-fail-under=95` 若因 Web 模块未覆盖失败，补测试而非降门槛 | 收集 47 个 Web 测试且 CI 通过；coverage 门槛维持 95% |
| WS3-3 GUI 传递导入守卫 | 参照 `tests/web/test_web_no_parsing.py:21`，把 `gigaxml.config` 视为传递加载 parser；在 WS4 拆出 parser-free 模块前，先记录已知违规（xfail/显式名单），拆分后移除 | 守卫能阻止新违规；WS4 后全部通过、无豁免 |
| WS3-4 `inspect --infer-types` 与 JSON 关系 | 明确产品语义：`--infer-types --json` 要么序列化 `value_samples`（含采样说明），要么 JSON 模式不采集并提示/忽略；与 WS5 一起改 | 不再出现“花 5.96s 采样但输出无值”的无声浪费 |
| WS3-5 消除“4.3 MB”误读 | 在审查文档/审查报告说明：上一会话的 4.3 是峰值 RSS 不是 JSON 体积；基线统一采用 `docs/audit/baseline.json` | 审查报告争议点 1/2 关闭 |
| WS3-6 文档跟踪策略 | ✅ 已决策（D6，2026-12-27）：`docs/` 脱离 `.gitignore` 正式跟踪；移除 `.gitignore` 的 `docs/` 规则并更新注释；审查报告、计划、测量数据随分支入库（`tools/ci_selfcheck.py` 的 tracked 检查要求已跟踪文件不得命中提交的 `.gitignore` 规则，此项同时消除该冲突） | 决策记录；新成员 clone 后可见交付文档；`git check-ignore docs/...` 不再命中 |

**停止条件**：加入 `tests/web` 后暴露失败/覆盖率缺口 → 先在分支内修复并补测试，不带病合并；不降 coverage 门槛。

---

### WS4 共享 parser-free 配置/报告/工作台模型（P1，3–5 天）

**目标**：消除 Web/CLI/GUI 三端的重复规则与漂移，并让“界面进程不加载解析器”在桌面端真正成立。

**现状**：`web/workspace.py:169-250`（`normalize_config`）≈ `config.py`；`web/workspace.py:279-332`（`config_from_candidate`）≈ `inspection/config_generator.py:64-213`；`gui/field_rows.py:34` → `config.py:48` 传递导入 `lxml`；report 模型/序列化在 Web/桌面各有适配。

**设计方案**：

1. **拆出 `gigaxml/config_shape.py`（暂名，parser-free）**：纯 mapping 的配置校验/规范化、字段路径字符串的语法校验（不解析文档）、默认值/`version` 处理。`config.py` 保留路径解析与 parser 依赖，并 re-export 保持现有 import 兼容。
2. **拆出 `gigaxml/inspection/candidate_config.py`（parser-free）**：candidate dataclass/字典 → config mapping 的纯函数；`inspect --generate-config`、Web `config_from_candidate`、桌面候选生成全部调用它。注意保留字段命名规则、注释/警告、`version: 1`、默认类型、排序。
3. **共享 report 序列化模型**：`inspect` report 的 JSON schema（含 `preliminary`/`sample` 元数据，见 WS5）在 CLI/Web/桌面共享一份；Web 只做 HTTP/Job 适配，桌面只做展示适配。
4. **共享 Qt-free 工作台模型（可选第二阶段）**：把 `doc/report/draft/config/job` 状态与转换规则抽为 `gigaxml/workbench_state.py`（无 Qt、无 httpx），Web/GUI 各自绑定。先做 config/report 共享，再评估状态模型合并（避免一次改动过大）。
5. **守卫与测试**：Web AST 守卫保持通过；GUI 守卫升级为传递导入检查；新增三端对照测试：同一组 candidate fixture（命名空间、属性、嵌套、多候选）→ CLI/Web/桌面生成配置完全一致；错误消息/退出码 snapshot。

**收益**：去重约 80–150 行；消除三端配置漂移风险；GUI 进程不再加载 `lxml`/`gigaxml.parser`（减少启动/内存，兑现无 parser 承诺）。
**风险**：行为细节差异（Web 与 CLI 的 `version` 处理、错误消息、字段顺序）；缓解：逐项对照 + snapshot 测试，先加对照测试再切实现。

**验收**：三端配置生成对照测试全绿；`tests/web/test_web_no_parsing.py` 与升级后的 GUI 守卫全绿；`test_cli_architecture.py`/`test_gui_no_parsing.py` 通过；`python -c "import gigaxml.gui.main_window; print('gigaxml.parser.streaming' in sys.modules)"` 输出 `False`（或在 WS4 完成后由 pytest 断言）。

---

### WS5 inspection 策略（P1，3–5 天）

**5.1 `inspect --infer-types` 有界采样**

- **做法**：`collector.freeze()` 采样只覆盖前 N 条候选记录（或每 K 条抽 1 条），保留每槽 32 值/4096 槽上限；默认 N 建议 2000（可配置），在报告/生成的 config 注释中写明“类型基于前 N 条样本推断，可手工调整”；`decimal` 等仍不自动推断。
- **收益**：`s100` 15.314s → 约 9.4–10.1s（估算 -34%~-39%，依据实测普通 inspect 9.354s）；桌面 Fields 重生成从 12.211s 降至约 8–9s（若仍全量类型推断）或更低（若叠加 WS2 候选直生）。
- **风险**：样本偏差导致类型推断变化（尾部新类型）；在 fields 校验/运行时仍会按配置类型严格检查并报错可纠正；报告标注样本范围。
- **验证**：`test_inspect.py`、`test_inspection_fact_inference.py`、`test_inspect_cli.py`、`test_inspect_namespaces.py`、`test_inspect_perf.py`；新增头尾结构不同的 fixture（前 N 条全 int、尾部出现 string）验证推断结果与标注；旧的全量行为可作为 `--infer-types-all`/关闭采样保留？——若增加选项，默认行为需产品确认。建议默认有界并标注，保留全量 opt-in。

**5.2 可选采样 inspect 用于“初步候选发现”**

- **做法**：新增 `inspect --sample-bytes M` / `--sample-records N`（仅 opt-in，默认仍全量）；像 `sample` 一样读取到样本边界后停止，输出 `preliminary: true`、`sampled_bytes`/`complete: false`；候选计数标为“初步”，不声称精确；不改变默认 inspect 输出 schema/退出码。
- **收益**：`s10` 实测 1.049s；4 GiB 初步候选约 1s（估算，约 240–280x vs 284.67s）；大文件首次反馈质变。
- **风险**：漏尾部/头部结构、命名空间声明后置、多根/DTD 文档；必须在 UI 明示“初步”，并给“继续全量分析”入口；对不完整样本不能做精确计数/大小结论。
- **验证**：新增头尾不同结构的 fixture（尾部出现新路径/记录名）；召回率测试（在前 10 MiB 覆盖演示数据全部路径时召回 100%，否则输出 preliminary + 提示）；默认 inspect 输出回归；CLI surface 测试。

**5.3 报告缓存（可选，P2 先评估）**

- **做法**：以 `(path, size, mtime, sha256)` 为键缓存 `inspect` report（本地缓存目录、可清理、隐私说明）；默认关闭或仅 CLI flag？建议评估后再定。
- **收益**：重复相同 inspect 9.197s → ms 级（窄场景 >1000x 之类估算，不作通用承诺）。
- **风险**：失效/并发/隐私/磁盘占用；只对重复同一文件有效，不能替代全量。
- **验证**：缓存命中/失效/并发/损坏测试；不改变默认无缓存路径行为。

---

### WS6 Writer/CLI 微优化（P1，1–2 天）

- **JSONL**：复用 `json.JSONEncoder`（保持 `ensure_ascii=False`、默认分隔符、`Decimal`/`date` 处理）；预期少量收益，主要是减少每行 encoder 构造。
- **CSV**：按字段类型预计算 renderer（减少 `_render` 1,747,200 次 isinstance 分支）；保留空值策略/浮点格式/换行/引号规则字节一致。
- **`_check_batch`**：`row.keys()` 比较替代 `set(row)` 构造；公共 API 校验保留，内部可信路径可标记跳过（需证明无外部输入绕过）。
- **CLI 延迟导入**：`gigaxml/cli.py` 的命令模块延迟导入，降低 `--version`/`sample`/`inspect` 启动成本（当前 `--version` 0.238s，目标省约 0.1s，估算）。
- **收益与风险**：writer-only 0.6–0.8s 中省约 0.2–0.4s（完整流水线 3–6%，估算）；风险是输出字节/JSON 空格/日期格式/退出码/CLI surface 变化。快照对比 + property roundtrip 测试 + `tests/unit/test_cli_surface.py`/`tests/unit/test_version.py`。

---

### WS7 桌面 UI 设计系统与交互升级（跨 P0–P2）

与审查报告并行：技术性能提升 4.4x 解决“等”，UI 升级解决“初心感”。采用 `docs/desktop-ui-redesign.md` 的 Editorial Workbench 方向（C1 配色 + C4 标题排版/留白），严格分阶段：

| 阶段 | 范围 | 验收 | 依赖 |
|---|---|---|---|
| UI-P0（0.5–1d） | 已完成（`9717ad5` 初版；后续 UI-P1/P2/P3 与 v1.6 UI/UX 审计补齐）：去重页眉 + GX 标记入标签栏 + 菜单/状态栏 QSS；8 页签图标 + `Ctrl+1…8` 快捷键 + 激活态指示；统一 `EmptyState` 替换 batch/history/result 等空态；补齐按钮 hover/pressed/disabled/focus 与输入 focus 环 | 截图对照 Web C1 风格；空批量页有图标+说明+主按钮；键盘可切页；无重复品牌名 | 无 |
| UI-P1（2–3d） | `PageHeader / SectionCard / EmptyState / StatCard / ToastHost` 组件；左侧 `NavRail`（或升级 QTabWidget 方案 B：图标/分组/下划线）；全局操作区（打开/保存配置/主题/语言） | 所有页面使用统一页眉与卡片；导航有图标/分组/反馈；切换 180ms 过渡 | WS2 状态共享设计（避免返工） |
| UI-P2（2–3d） | 批量/执行/历史/文档四页重排（运行态大百分比+统计卡+曲线+日志+停止；批量空态引导；历史统计卡） | 三种典型场景（批量空态/运行中/历史空态）截图评审通过 | WS2/WS5（采样/去重） |
| UI-P3（1–2d） | 动效（导航指示条/Tab 过渡/Toast 进出场/进度过渡）、菜单快捷键、深色模式专项、高 DPI 125%/150%、离屏截图回归测试 | 浅/深色 × 中/英文 × 100%/150% 无溢出错位 | UI-P2 |

**注意**：8 页签的测试契约（`test_gui_window.py:110-125`）在 UI-P1 前不要改；若采用 NavRail 需保留 `_tabs` 兼容层或先做方案 B。GUI 只通过共享 parser-free 模块获取配置/报告（WS4）。

---

### WS8 opt-in 并行分块抽取（P2，1–2 周，高门槛）

**收益证据**（乐观直接抽取；完整字段层仅估算）：

| 实验 | 吞吐 | 相对 CLI | 树峰值内存 |
|---|---:|---:|---:|
| `s100` 8 进程，直接抽取 + CSV | 245,515 rec/s（1.186s） | 7.1x | 268.8 MiB |
| `s400` 16 进程，直接抽取 + CSV | 366,698 rec/s（3.176s） | 12.7x | 558.35 MiB |
| `s400` 16 进程，extract-only | 510,981 rec/s（2.280s） | 11.2x（同口径抽取阶段） | 556.78 MiB |
| 完整字段层（估算） | 240k–310k rec/s | 6–8x | 557+ MiB |

**设计原则（未满足任一即不合并）**：

1. **默认不变**：`--workers` 默认 1；默认路径完全走现有单进程有界实现；`--workers 1` 输出字节与默认一致。
2. **限定输入**：仅本地常规文件；已知记录路径；无 DTD/外部实体；编码声明可处理（UTF-8/声明一致）；命名空间可注入/继承；不支持 stdin/gzip 的并行（保持单进程）。
3. **切块正确性**：按字节寻找到记录开始边界（不能简单按行首 `<product` 假设），支持命名空间声明补齐、混合内容/嵌套同名、注释/PI/CDATA；每个 worker 有界流式解析 + 完整 `extract_record` 校验；错误记录带全局记录序号（quarantine index）与顺序。
4. **有序合并**：父进程按块顺序收集/合并输出（或每块写临时分片后按序合并到最终 writer，保持原子移动与 checkpoint 语义）；`--infer-types` 等不并行（保持单进程）。
5. **资源预算**：`workers` 上限建议 `min(8, cpu_count−1)` 起步（16 进程内存 ~558 MiB 树峰值，若宣传 16 需明确内存预算）；worker 启动/切块扫描成本纳入基准；不默认开启。
6. **错误/恢复/checkpoint**：并行模式下 checkpoint/resume 需按块偏移重新设计；在未完成前明确拒绝并行 + checkpoint 组合（报错而非静默）。
7. **验证矩阵**：命名空间（默认/前缀/嵌套）、DTD/实体拒绝、CDATA/注释/PI/XML 声明、gzip（拒绝并行）、嵌套同名、混合内容、错误记录（quarantine 顺序/index）、空块/单块/尾部块、`--workers 1` 字节一致、输出 sha256 与完整流水线一致（完整字段层）、内存/worker 上限、Windows spawn 启动。
8. **停止条件**：任一正确性边界失败、默认行为变化、内存超预算、完整字段层 < 4x 或测试不稳定 → 不合并，保留为实验脚本/文档。

**收益**：`s400` 16 进程乐观 12.7x CLI（366,698 rec/s）；完整字段层估算 6–8x；适合已知形状大文件的批处理场景。它不是默认能力，也不进 CI 硬门禁，仅记录基准。

---

### WS9 报告缓存（P2，先 1 天评估）

- 仅作为可选缓存；评估 cache key（path+size+mtime+sha256）、失效、并发读写、损坏恢复、隐私（缓存含路径/字段名）与磁盘上限。
- 若启用只作为 `inspect` 的 opt-in 本地缓存（默认关）；文档明确“不替代全量”。
- 验证：命中/失效/并发/损坏/权限测试；重复 inspect 基准；不改变默认无缓存输出与退出码。**若无法证明默认不变与隐私安全，不进入产品。**

---

### WS10 双 UI 与 8 页签产品决策（P2/决策）

- **事实**：GUI 9,817 行 Python；Web 2,101 行 Python + 5,110 行 TS/TSX/CSS；8 页签被 `test_gui_window.py:110-125` 精确断言；两者共享 `CliProcess`/`sampling`/`job_history`/`settings`。
- **建议**：不先合并页签或退役桌面端；先在 WS4 共享 Qt-free 模型与报告/配置逻辑；用使用数据（启动次数、离线/本地文件需求、打包体积）做 P2 产品决策：
  - 选项 A：保留双端 + 共享模型（推荐，风险最低）；
  - 选项 B：Web 为唯一 UI，桌面退役（减 9.8k 行 + PySide6 640 MiB 安装，但需评估离线/本地文件/深色/字体/拖放体验与用户习惯）；
  - 选项 C：合并 8 页签为更少步骤（必须同步改 8 步测试与产品叙事，非性能收益，暂不做）。
- **决策输入**：安装包体积、用户使用数据、维护成本、测试规模、发布渠道。

---

### R&D（单列）：编译型流式解析/抽取核心

- **动机**：单核 Python 逐事件下界 + 多核上限显示，本机 32 逻辑核完美线性外推也仅约 3.15M rec/s（乐观单核 98k×32），仍远低于 3.5M+ 目标且 32 进程实测退化；原始 100x 需要 Rust/C/Go 编译扩展或外部二进制。
- **决策门槛（任一不满足即不做）**：
  1. 产品是否将“全量原始吞吐”作为核心卖点；
  2. 是否接受新增构建链/多平台 wheel/崩溃安全审查/打包体积（PyInstaller 单文件约束）；
  3. 是否先用 1–2 周 spike 证明单核 ≥300k rec/s 且内存 ≤35 MiB、输出字节完全一致、错误语义可复现；
  4. 维护者能否长期维护 C/Rust 扩展（安全、ABI、CI 交叉编译）。
- **阶段**：先 spike（不动主干）；若通过再考虑作为 opt-in 后端（`--engine native`，默认 lxml 保持稳定）；不纳入本轮“无新增依赖”路线图。

---

## 6. 分波-roadmap（建议 6 周内完成 P0+P1，P2 按需）

| 波次 | 时间盒（估算） | 内容 | 退出标准（Gate） |
|---|---|---|---|
| Wave 0：止血+尺子 | 第 1 周前半（1–2d） | WS0 基线固化；WS3 文档纠错/`tests/web` 入 CI/守卫清单；WS2 只做设计评审与测试脚手架 | 基线可复现；CI 收集 47 web 测试；文档与实测一致 |
| Wave 1：P0 收益 | 第 1 周后半（3–4d） | WS1 单核快路径；WS2 桌面去重复扫描；UI-P0 快赢（图标/快捷键/空态/QSS 状态） | 完整写出 -15%+ 且 sha 一致；桌面流程 ≤10s；全量测试通过；截图评审 |
| Wave 2：P1 结构 | 第 2–3 周（1–2 周） | WS4 parser-free 共享模块；WS5 有界 infer-types + 采样 inspect；WS6 writer/CLI 微优化；UI-P1 组件化与导航 | 三端配置一致；GUI 无 parser 守卫通过；infer-types ≤10.5s；完整流水线再 -3–6%（如达标）；UI 组件覆盖全部页 |
| Wave 3：P2 规模与体验 | 第 4–6 周（按需） | WS8 opt-in 并行（先 spike/测试矩阵）；WS9 缓存评估；UI-P2/P3 页面深化与动效；WS10 双 UI 决策材料 | 并行仅 opt-in 且正确性矩阵通过；UI 三场景截图通过；产品决策记录 |
| Wave 4：R&D 决策 | 第 6 周后 | 编译型核心 spike 或正式立项评审 | 达到上述 4 项门槛才进入 |

**关键路径**：WS0 → (WS1 ∥ WS2 → 依赖 WS4 的纯函数) → WS5/WS6 → WS8。WS3 中的文档/CI 可与任何步骤并行。UI 工作流与后端解耦但 UI-P1 需 WS2/WS4 状态共享接口先定。

---

## 7. 全量任务清单（主指挥视角）

### P0（必须做，低风险高确定性）

| ID | 任务 | 负责工作流 | 估时 | 预期收益 | 验收/停止 |
|---|---|---|---:|---|---|
| P0-1 | 文档纠错（README:115、inspect.py、README:431、4.3MB 说明） | WS3 | 0.25d | 可信度 | 文案与实测一致 |
| P0-2 | `tests/web` 入 CI + `ci_selfcheck` 目录清单 | WS3 | 0.25d | 47 测试成门禁 | CI 通过且 coverage ≥95 |
| P0-3 | 语义锁测试（混合内容/CDATA/注释/PI/命名空间/空白） | WS1 | 0.5d | 为快路径护航 | 旧实现测试全绿 |
| P0-4 | `normalize_text` 叶子快路径 + 锚定 reader 快匹配 | WS1 | 1.5d | -17.9% 完整写出（原型） | ≤5.9s、sha 一致、内存不增、全测通过 |
| P0-5 | 桌面 report 共享 + 候选纯函数 + Execution 总数/同步 | WS2 | 2–3d | 35.168s → ≤10s（约 4.4x 估算） | 子进程计数减少、配置三端一致、GUI 守卫 |
| P0-6 | UI-P0 页签图标/快捷键/EmptyState/QSS 状态 | WS7 | 0.5–1d | 导航/反馈明显改善 | 截图与键盘验收 |
| P0-7 | fetch tags 的测试环境修复记录 | WS0/WS3 | 0.1d | 消除 2 项环境失败 | 全量非性能测试 2090 passed |

### P1（结构优化）

| ID | 任务 | 工作流 | 估时 | 预期收益 | 验收/停止 |
|---|---|---|---:|---|---|
| P1-1 | `config_shape` + `candidate_config` 共享 parser-free 模块；Web/CLI/GUI 迁移 | WS4 | 3–5d | 去重 80–150 行；GUI 不加载 lxml | 三端对照 + Web/GUI 守卫全绿 |
| P1-2 | `inspect --infer-types` 有界采样 + 文档/注释标注 | WS5 | 1–2d | 15.3s → ≤10.5s（估算） | 类型/候选回归；采样上限保持 |
| P1-3 | `inspect --sample-bytes/--sample-records`（opt-in preliminary） | WS5 | 2–3d | 4 GiB 初期候选约 1s（估算） | preliminary 标注；默认不变；召回测试 |
| P1-4 | Writer 微优化（JSONL encoder、CSV renderer、`_check_batch`）+ CLI lazy import | WS6 | 1–2d | 完整流水线 -3–6%（估算）；启动 -0.1s | 输出字节/CLI surface/退出码一致 |
| P1-5 | 共享 report 序列化模型 + 前端/桌面适配 | WS4/WS5 | 1–2d | 减少重复/便于采样元数据 | 报告 schema 一致；旧字段兼容 |
| P1-6 | UI-P1 组件化（PageHeader/SectionCard/EmptyState/StatCard/ToastHost）+ NavRail/方案 B | WS7 | 2–3d | 界面质感/交互统一 | 组件用于全部页；测试/截图 |
| P1-7 | 评估 `inspect --infer-types --json` 语义与 `value_samples` 序列化 | WS3/WS5 | 0.5d | 消除 5.96s 无效采样 | 决策记录 + 行为一致 |

### P2（规模/体验/决策）

| ID | 任务 | 工作流 | 估时 | 预期收益 | 验收/停止 |
|---|---|---|---:|---|---|
| P2-1 | opt-in 并行分块：切块器/worker 协议/有序合并/错误与恢复限制 | WS8 | 1–2wk | s400 16 进程乐观 12.7x；完整层 6–8x（估算） | 正确性矩阵/内存预算/默认不变；否则不合并 |
| P2-2 | 报告缓存评估（可选） | WS9 | 1d 评估 | 重复 inspect >1000x（窄） | 默认安全不变；隐私/失效通过；否则不做 |
| P2-3 | UI-P2 页面深化（批量/执行/历史/文档） | WS7 | 2–3d | 任务完成效率/感知 | 三场景截图评审 |
| P2-4 | UI-P3 动效/深色/高 DPI/截图回归 | WS7 | 1–2d | 细节质感/可达性 | 组合矩阵无溢出错位 |
| P2-5 | 双 UI/8 页签产品决策材料（使用数据/包体/维护成本） | WS10 | 1d 调研 | 维护性决策 | 决策会签记录 |
| R&D-1 | 编译型核心 spike（独立分支，不进主干） | R&D | 1–2wk | 假设 100x 原始吞吐 | 单核 ≥300k、≤35 MiB、输出一致、可维护性评估；否则终止 |

---

## 8. 验证与质量门禁体系

### 8.1 三层验证

1. **正确性（语义锁）**：全量现有测试 + 新增语义锁测试（快路径/配置/并行矩阵）。基线：`tests/unit`(735) + `integration`(1,147) + `golden`(15) + `security`(99) + `property`(48) + `web`(47) = 2,091 非性能测试，CI 覆盖率门槛 95%；`performance`(28) 相关子集单独跑：`test_memory.py`、`test_writers_perf.py`、`test_inspect_perf.py`、`test_resume_perf.py`。
2. **性能（可复现基准）**：用 `docs/audit/` 脚本；全新子进程、peak_wset 自读、基线 import 后、CLI 进程树 RSS、重复 2–3 次取中位数、记录环境/数据 sha256、输出 sha256 对照。对比表格入 PR。
3. **体验（截图/交互）**：桌面端离屏截图对比（浅/深 × 中/英 × 100%/150%）；关键交互（切页、空态按钮、Toast、运行中状态）可测；Web 端构建 `npm run build` + 前端测试/截图。

### 8.2 统一验收表

| 变更 | 性能通过线 | 正确性通过线 | 内存通过线 | 否决线（任一触发即回退） |
|---|---|---|---|---|
| WS1 快路径 | 完整写出 ≤5.9s（s100，6 字段 CSV，-15%+） | 全部 2,091 + 新语义锁；输出 sha 一致 | 峰值增量 ≤ 基线 +1 MiB（CSV）；Parquet ≤90 MiB | 输出字节/行数/错误语义变化；语义测试失败 |
| WS2 桌面去重 | `measure_desktop.py` ≤10s（目标 8s）；inspect 子进程 4→1 | 全部 GUI 集成测试；新增子进程计数断言；配置 vs CLI 一致 | 不增加全量扫描；GUI 不加载 parser | 8 页签/八步/守卫失败；配置不一致 |
| WS4 共享模块 | 三端配置对照（无性能回退；不新增扫描） | Web/GUI 守卫 + 三端 snapshot；test_cli_architecture | GUI 进程无 lxml/parser | 任一守卫/错误消息/默认值差异未解决 |
| WS5 有界 infer-types | s100 ≤10.5s（估算） | 类型/候选回归 + 头尾差异 fixture 标注 | 采样上限保持（32 值/4096 槽） | 用户可见误导且未标注；候选回归 |
| WS5 采样 inspect | s10 ~1.05s；大文件按比例 | 召回 fixture；preliminary 字段；默认输出不变 | 采样上限/有界释放 | 默认 inspect 行为变化；候选召回明显下降且无提示 |
| WS6 writer/CLI | writer-only 改善（≥0.2–0.4s 估算）；启动不退化 | 输出字节一致；CLI surface/exit code/version | 峰值不变 | 字节/退出码/CLI surface 变化 |
| WS8 并行 | s400 16 进程直接抽取+CSV ≥300k rec/s；完整层 ≥240k rec/s | 切块矩阵全绿；完整字段层 sha 与完整流水线一致 | 默认 1 进程不变；per-worker ≤35 MiB；总预算明确 | 任一正确性边界/默认路径/内存预算/checkpoint 语义失败 |
| WS7 UI | 交互验收 | 现有 GUI 测试 + 新组件测试；截图矩阵 | — | 测试契约破坏、深色/英文溢出 |

### 8.3 停止/回退总则（沿用审查报告 §6）

- 输出字节/行数/错误语义/退出码/CLI surface 任一变化且非有意 → 立即停止；
- 默认路径内存增量超过基线 +1 MiB（CSV）或 Parquet 90 MiB 上限 → 停止；
- 现有测试失败或 Web/GUI 无 parser 守卫失败 → 停止；
- 性能收益必须用 `docs/audit/` 脚本复测；不得用单次/带剖析/未记录环境的数字替代；
- 不改默认 inspect/extract/sample 的外部行为；新增能力只走 opt-in 并有明确标注。

---

## 9. 收益评估汇总（计划达成后）

| 指标 | 现状 | 计划后（默认路径） | 倍数/变化 | 证明状态 |
|---|---:|---:|---:|---|
| 单核完整写出（s100，6 字段 CSV） | 6.566s / 44,351 rec/s | ≤5.9s（原型 5.808s / 50,141 rec/s） | -10~-18% | 原型实测 [已知] |
| 单核 CLI 端到端 | 8.391s / 34,704 rec/s | 预计 ≤7.5s（估算） | -10~-15% | 估算（基于原型） |
| 桌面典型流程（s100） | 35.168s / 4 次 inspect | ≤10s（目标 8s）/ 1 次 inspect | 约 3.5–4.4x | 35.168s 实测；8–10s 估算 |
| `inspect --infer-types`（s100） | 15.314s | ≤10.5s（估算 9.4–10.1s） | -31~-39% | 基础实测 + 估算 |
| 4 GiB 首次预览 | 全量 inspect 284.67s（README） | sample 约 0.4–0.7s / 前 10 MiB 候选约 1s | 约 240–700x（感知） | 小文件实测 + 外推 [估算] |
| opt-in 并行（s400） | CLI 28,797 rec/s | 直接抽取+CSV 366,698 rec/s（16 进程） | 12.7x（CLI 口径）；完整层 6–8x | 乐观实测 + 估算；仅 opt-in |
| 内存峰值（默认） | 32.26 MiB / Δ4.91（s100） | 不增（+≤1 MiB gating） | 保持有界 | 实测门禁 |
| CI 覆盖 | tests/web 47 缺失 | 47 入 CI；GUI 传递守卫 | 门禁完整 | 实测缺口 |
| 代码重复 | 约 80–150 行重复配置逻辑 + 双端状态 | 共享 parser-free 单一核心 | 去重 | 代码证据 |

**投资回报排序**：WS2（4.4x 交互，2–3 天）> WS1（-18%，2–3 天）> WS5 采样（感知 240–700x，需标注）> WS3（门禁/可信度，0.5 天）> WS4（结构性，3–5 天）> WS8（6–13x，1–2 周，仅 opt-in）> R&D。

---

## 10. 风险登记册

| # | 风险 | 可能性 | 影响 | 缓解 | 触发回退 |
|---:|---|---|---|---|---|
| 1 | 快路径改变 XML 文本语义（混合内容/CDATA/空白） | 中 | 高（静默错误） | 先写语义锁测试；旧实现对照；输出 sha256；异常立即回退 | 任一语义/哈希差异 |
| 2 | reader 快匹配破坏命名空间/any-ancestor/零匹配 | 中 | 高 | 保留 `test_record_path_chain.py`/`test_namespace.py`；新增命名空间组合矩阵 | 路径测试失败 |
| 3 | 桌面配置与 CLI 漂移 | 中 | 高 | WS4 先落共享纯函数；三端对照测试；snapshot 错误消息 | 配置不一致 |
| 4 | 并行切块正确性（命名空间/DTD/实体/嵌套/顺序） | 高 | 高 | 仅限本地常规文件 + opt-in；完整测试矩阵；`--workers 1` 字节一致；完整字段层 sha 对照 | 任一矩阵失败/默认变化 |
| 5 | 并行内存超预算/Windows spawn 不稳定 | 中 | 中 | worker 上限、总内存预算、基准记录；CI 不启用 | 超预算/不稳定 |
| 6 | 类型推断采样偏差 | 中 | 中 | 默认有界 + 标注；保留全量 opt-in；头尾差异 fixture；用户可修正 config | 候选/类型回归且未标注 |
| 7 | 初始候选漏尾部结构 | 中 | 中 | preliminary 标注 + 提示；只用于首屏；精确计数仍全量；不改变默认 inspect | 召回明显下降且无提示 |
| 8 | CI 加 Web 后覆盖率 <95% | 中 | 中 | 补测试而非降门槛；分阶段纳入 | 覆盖率下降未修复 |
| 9 | GUI 仍传 lxml 导致守卫失败 | 高（拆分前） | 中 | WS4 拆 parser-free；守卫先记录/后强制 | 守卫失败 |
| 10 | 文档/数据漂移（如 4.3 MB、inspect 声明） | 高 | 中 | WS3 纠错 + PR 模板要求实测数字/引用；审查报告更新 | 文档与实测不符 |
| 11 | UI 重排破坏 8 页签/八步测试 | 中 | 中 | 保留 `_tabs` 兼容层；先方案 B；产品确认后再改 | GUI 测试失败 |
| 12 | 测试环境缺 tags 造成假失败 | 高（本地） | 低 | fetch tags 写入评审/CI 指南 | provenance 假红 |
| 13 | 缓存/报告泄露隐私（路径/字段名） | 低–中 | 中 | 默认关闭；本地缓存限权限/清理；评估后决定 | 未证明安全则不启用 |
| 14 | 范围蔓延导致半成品 | 中 | 中 | 波次 Gate；P2 不进 P0/P1 混合 PR；每波独立分支与评审 | 未过 Gate 不合并 |

---

## 11. 治理、分支与审查流程（主指挥执行）

1. **分支模型**：以 `feat/web-workbench`（当前）为基线；每个工作流/波次一条独立分支/工作树，例如 `perf/ws1-fastpath`、`perf/ws2-desktop-dedup`、`governance/ws3-ci`、`refactor/ws4-parser-free`、`ux/ui-p1`、`perf/ws8-parallel`。禁止不同工作流在同一分支混提交。
2. **独立审查**：每个 PR 由主指挥（本会话）审查：先看 diff 范围（必须限定在对应 WS 文件）、再看 PR 模板六项证据（基准命令/前后中位数/sha/内存/测试/停止条件）。不满足则退回。
3. **合并顺序**：WS0/WS3 → WS1 → WS4（先共享模块）→ WS2（依赖 WS4 纯函数，可先做 report 共享部分）→ WS5/WS6 → WS8（仅 P2，门禁全过）。UI-P0 可并行，UI-P1 等 WS2/WS4 接口定稿。
4. **代码评审清单**：
   - 是否引入新依赖/资源？（必须无，否则单独决策）
   - 是否改变默认输出字节/错误/退出码/内存上限？
   - 是否有新增语义锁或对照测试？
   - 基准是否用 `docs/audit/` 脚本、全新子进程、3 次中位数、sha256？
   - 是否引入重复实现？能否合并到共享模块？
   - 文档（README/docstring/计划/审查报告）是否同步？
   - GUI/Web 无 parser 守卫是否通过？
   - 是否触碰 8 页签/八步测试契约？是否经产品确认？
5. **度量节奏**：每个合并后运行 `docs/audit/measure_*` 关键项并追加到 `docs/audit/history/`（或 PR 记录）；每波结束在主会话更新本计划的状态表（已完成/偏差/新发现）。
6. **产品决策记录（2026-12-27 已由用户确认，全部采用推荐项）**：

| 编号 | 决策 | 结论 | 对计划的影响 |
|---|---|---|---|
| D1 | 100x 对外叙事 | **双轨表述**：原始全量吞吐 100x 不成立；宣传单核 +15–20%、桌面流程约 4.4x、感知延迟维度约 100x（标注估算）、opt-in 并行 6–13x | §3.2 作为对外口径；不得把采样/并行数字表述为全量 100x |
| D2 | GUI 无 parser 导入 | **严格要求**：经 parser-free 共享模块获取配置/报告，并升级 GUI 传递导入 AST 守卫 | WS4/P1-1 必做项；WS3-3 守卫；验收增加 `gigaxml.parser.streaming not in sys.modules` |
| D3 | `inspect --infer-types` 与 JSON | **默认有界采样（前 N 条并标注）+ JSON 序列化 `value_samples` + 保留全量 opt-in** | WS5-5.1 默认行为变更需在 README/报告说明；WS3-4/P1-7 实现 JSON 修复；验收补采样范围元数据 |
| D4 | opt-in 并行分块（WS8） | **仅 opt-in、已知形状**：默认单进程不变；本地常规文件 + 已知记录路径；workers 上限 + 内存预算；完整字段层目标 6–8x（估算） | WS8 范围收窄、8 条合并门槛不变；P2-1 按此范围执行 |
| D5 | 双 UI / 8 页签长期路线 | **保留双端 + 共享模型**：P2 前不合并/不退役；先做 WS4 共享，再用使用数据决策；8 页签契约保持 | WS10 改为数据驱动的 P2 复盘，不做页签合并 |
| D6 | `docs/` 入库方式 | **脱离 `.gitignore` 正式跟踪**：已移除 `.gitignore` 的 `docs/` 规则并更新注释；审查报告、计划、测量数据随分支入库 | 本部 `.gitignore` 已修改；合并审查分支后 `docs/audit/` 正式可见；`tools/ci_selfcheck.py` tracked 检查不再冲突 |
| D7 | 编译型核心 | **暂不立项，设观察点**：当原始吞吐成为核心卖点或 P2 并行仍不满足需求时，按四门槛重新评审 | R&D-1 从路线图移出，仅保留观察条件；本轮不投入 |

   **决策后的下一步顺序不变**：Wave 0 → Wave 1（WS3 治理 + WS1 快路径 + WS2 桌面去重 + UI-P0）。D6 已落地（`.gitignore` 改动），其余决策落入对应工作流执行。

---

## 12. 明确不做（Non-goals）

- ❌ 在无新增依赖前提下承诺“全量抽取 100x”。
- ❌ 把 `tag=` 过滤带回默认路径（内存泄漏红线）。
- ❌ 默认开启并行分块（内存/CPU/正确性风险）。
- ❌ 在 P0/P1 合并 8 个页签或退役桌面端（产品决策 + 测试契约）。
- ❌ 为“看起来快”而删掉 checkpoint/resume、quarantine、原子输出、哈希等正确性功能。
- ❌ 在未实测前调整 `perf_baseline.py` 门槛或宣传估算数字。
- ❌ 把 sample/采样 inspect 的 240–700x 表述为全量抽取性能。
- ❌ 在 D7 观察点未触发前投入编译型核心研发。
- ❌ 在 D4 范围之外扩展并行（gzip/stdin/checkpoint 并行化、默认开启）。

---

## 13. 时间表（建议）

| 周 | 主指挥安排的波次 | 关键交付 |
|---|---|---|
| 第 1 周 | Wave 0 + Wave 1 | 文档/CI 修复；WS1 快路径（-15%+）；WS2 去重（≤10s）；UI-P0 |
| 第 2–3 周 | Wave 2 | WS4 parser-free 共享；WS5 有界采样/采样 inspect；WS6 微优化；UI-P1 |
| 第 4–6 周 | Wave 3（按需） | WS8 并行 opt-in；WS9 评估；UI-P2/P3；WS10 决策材料 |
| 第 6 周后 | Wave 4（独立立项） | 编译型核心 spike 决策 |

---

## 附录 A：基线快照（来自 `docs/audit/`，本机 Windows 11 / 16 物理核 32 逻辑核 / 125.64 GB / Python 3.12.10 / lxml 6.2.1 / pyarrow 27.0.0）

| 项目 | s10（10.027 MiB / 29,120 条） | s100（100.655 MiB / 291,200 条） | s400（403.451 MiB / 1,164,800 条） |
|---|---:|---:|---:|
| 解析（parse-only，中位数） | — | 2.837s（2.54/2.863/2.837） | — |
| 解析+抽取 | — | 5.922s（6.093/5.903/5.922） | — |
| 完整写出（6 字段 CSV） | — | 6.566s / 44,351 rec/s（6.497/6.566/6.992） | 30.463s / 38,236 rec/s |
| CLI 端到端 | — | 8.391s / 34,704 rec/s（另测 7.89–8.15s） | 40.449s / 28,797 rec/s |
| 峰值 / Δ 内存 | — | 32.26 / 4.91 MiB | 32.30 / 4.89 MiB |
| `inspect` | 1.049s | 9.197s（输出 JSON 约 10,035 bytes） | 33.145s |
| `sample -n 20` | — | 0.379s | 0.660s |
| `--version` 启动 | — | 0.238s | — |
| `inspect --infer-types` | — | 15.314s（普通 9.354s；+64%，JSON 不输出值样本） | — |

其他原始数据：`docs/audit/optimized.json`（快路径原型 7.071→5.808s，sha 一致）、`parallel.json`/`parallel_s400.json`、`lxml_limits*.json`、`desktop.json`、`ui.json`、`formats.json`、`profile.json`、`pytest.log`。

## 附录 B：文件地图（计划触及）

| 文件/目录 | 工作流 | 变更性质 |
|---|---|---|
| `src/gigaxml/parser/streaming.py` | WS1 | reader 快匹配（保留 start+end 全量清理） |
| `src/gigaxml/fields.py` | WS1 | `normalize_text` 叶子快路径 |
| `src/gigaxml/run.py` | WS1/WS6 | 热循环/进度检查（仅必要时） |
| `src/gigaxml/writers.py` | WS6 | JSONL/CSV/校验微优化（字节不变） |
| `src/gigaxml/config_shape.py`、`inspection/candidate_config.py`（新增） | WS4 | parser-free 共享纯函数 |
| `src/gigaxml/config.py`、`inspection/config_generator.py` | WS4 | re-export/委托共享实现，兼容旧 import |
| `src/gigaxml/web/workspace.py` | WS4 | 删除重复 normalize/config_from_candidate，改委托 |
| `src/gigaxml/gui/field_rows.py`、`main_window.py`、`panels/{structure,fields,execution}.py` | WS2/WS4/WS7 | 去除传递 lxml 导入、report 共享、候选生成、状态同步 |
| `src/gigaxml/inspection/scanner.py`、`cli_pkg/inspect_cmd.py`、`inspect.py` | WS5/WS3 | 有界采样、采样模式、docstring 纠错 |
| `src/gigaxml/cli.py`、`cli_pkg/*` | WS6 | lazy import、微优化 |
| `web/static/src/**`、`src/gigaxml/web/**` | WS3/WS7 | tests/web 入 CI；如改 UI 保持构建 |
| `tests/unit/test_fields.py`、`tests/integration/test_streaming.py` 等 | WS1 | 新增语义锁测试 |
| `tests/integration/test_gui_*.py` | WS2/WS7 | 新增子进程计数/空态/交互测试（不破坏 8 页签契约） |
| `.github/workflows/test.yml`、`tools/ci_selfcheck.py` | WS3 | 加入 tests/web；保持覆盖门槛 |
| `README.md`、`docs/*`、`docs/audit/*` | WS3/WS5 | 纠错、决策记录、基准归档 |
| `benchmarks/perf_baseline.py`、`tests/performance/*` | WS0/WS1/WS6/WS8 | 门槛与相关性能测试（不放宽） |

## 附录 C：需求追溯矩阵（审查发现 → 计划任务）

| 审查发现/候选 | 计划任务 | 阶段 | 状态 |
|---|---|---|---|
| 快速 `normalize_text`/reader（-17.9%） | WS1-1..4 / P0-3、P0-4 | P0 | 原型实测 |
| 桌面 4 次全量 inspect（35.168s→~8s） | WS2 / P0-5 | P0 | 实测+估算 |
| `tests/web` 不在 CI（47 测试） | WS3-2 / P0-2 | P0 | 已确认缺口 |
| README/inspect 声明错误（不读全文档） | WS3-1 / P0-1 | P0 | 已确认 |
| GUI 通过 config 传递加载 lxml | WS3-3 + WS4 / P0-5、P1-1 | P0/P1 | 已确认 |
| Web/CLI 双套 normalize_config/config_from_candidate | WS4 / P1-1 | P1 | 代码证据 |
| `--infer-types` 全量采样（+64%，JSON 不输出） | WS5 / P1-2、P1-7 | P1 | 实测 |
| 采样 inspect（4 GiB ~1s vs 284.67s） | WS5 / P1-3 | P1 | 小文件实测+估算 |
| Writer/CLI 微优化 | WS6 / P1-4 | P1 | 实测基础 |
| opt-in 并行分块（6–13x 乐观） | WS8 / P2-1 | P2 | 乐观实测 |
| 报告缓存（>1000x 窄） | WS9 / P2-2 | P2 | 估算/假设 |
| 双 UI / 8 页签决策 | WS10 / P2-5 | P2 | 产品决策 |
| CPU/内存物理上限与 100x 不可行性 | §3.2 / R&D | 决策 | 已实测论证 |
| 编译型核心（假设 100x） | R&D-1 | 独立决策 | 假设 |
| 4.3 MB 误读/基线口径差异 | WS0/WS3-5 | P0 | 已澄清（4.3 为峰值 RSS） |
| checkpoint 恢复无法跳过 | 保留；P2 并行按块恢复再议 | P2 | 不删 |
| 8 页签合并/批量默认并行 | 明确不做 | — | 不建议 |
| 桌面 UI “初心感”/无图标/空态贫瘠 | WS7 / P0-6、P1-6、P2-3、P2-4 | P0–P2 | 设计文档+截图 |

---

## 14. 执行状态表（截至 2026-12-29）

基线：`main` @ `befffe2`（2026-12-29 合入 `feat/gigaxml-p1-p2-completion`）。本节只追加执行状态、实测结果、偏差与遗留项，不修改前文历史目标、阈值、审查报告或已确认决策（D1–D7）。原始测量与复测记录位于 `docs/audit/` 和 `docs/wave-p1-p2-validation.md`。

### 14.1 完成状态（按 Wave / 任务）

| Wave | 工作流 / 任务 | 状态 | 提交 / 证据 |
|---|---|---|---|
| Wave 0 | WS0-1 基线固化（审查报告 + `docs/audit/` 脚本与原始 JSON） | 已完成并合入 | `3172499`；`docs/first-principles-audit.md`、`docs/audit/README.md` |
| Wave 0 | WS0-2 / P0-7 测试标签环境（fetch tags 记录） | 已完成（记录项） | `docs/audit/README.md` §5.7、`docs/first-principles-audit.md` 争议点 10；CI checkout 使用 `fetch-depth: 0` |
| Wave 0 | WS3-1/3-2/3-3 文档纠错、`tests/web` 入 CI、GUI 传递导入守卫 | 已完成并合入 | `756b1e2`（`README.md`、`src/gigaxml/inspect.py`、`.github/workflows/test.yml`、`tools/ci_selfcheck.py`、`tests/web/test_web_coverage.py`、`tests/integration/test_gui_no_parsing.py`） |
| Wave 0 | WS3-4/3-5/3-6（infer-types JSON 语义、4.3 MB 口径、D6 docs 跟踪） | 已完成 | D6 于 `c4e5281` 落地（`.gitignore` 移除 `docs/` 规则）；WS3-4 由 WS5 `3a272c7` 实现；4.3 MB 口径见 `docs/first-principles-audit.md` |
| Wave 0/1 | PR #11 `feat/web-workbench` 合入 `main`（含 Wave 0/1 与 P1 前半） | 已合入 | `ab0c207`；中间合并 `019f11a`（audit）、`b3b62cc`（Wave 0/1）、`20b375c`（P1 WS4/WS5/WS6） |
| Wave 1 | WS1 单核快路径（P0-3 语义锁、P0-4 normalize/reader） | 已完成并合入 | `de9efe1` |
| Wave 1 | WS2 桌面去重复扫描 + 状态共享（P0-5） | 已完成并合入 | `8bdae12`（共享 report、parser-free 候选生成、Execution 同步；新增 `test_gui_shared_report.py` 等） |
| Wave 1 | WS7 UI-P0 壳层打磨（P0-6） | 已完成并合入 | `9717ad5` |
| Wave 2 | WS4 parser-free 共享配置/报告/运行形状模块（P1-1、P1-5） | 已完成并合入 | `d7d3217`（三端配置对照 `test_config_three_way.py`、GUI 无 parser 守卫清零豁免） |
| Wave 2 | WS5 有界 `--infer-types`、JSON `value_samples`、采样 inspect（P1-2、P1-3、P1-7） | 已完成并合入 | `3a272c7`（D3：默认前 2000 条有界采样、序列化 `value_samples`/`value_sampling`、保留全量 opt-in、`--sample-bytes/--sample-records`） |
| Wave 2 | WS6 writer/CLI 微优化与启动延迟（P1-4） | 已完成并合入 | `a63cef8`（JSONL 复用 encoder、CSV 特化 renderer、`_check_batch`、CLI lazy import/`--version` 快路径） |
| Wave 2 | WS7 UI-P1 组件化与分组导航（P1-6） | 已完成并合入 | `3ecbc58` |
| Wave 2 | 后续格式/夹具修复 | 已完成 | `8e204ed`、`824c9f9`、`dd1d4cf`、`87c49a3` |
| Wave 3 | WS8 opt-in 并行分块抽取（P2-1） | 已完成并合入（opt-in） | `c715464`（实现 + `docs/ws8-parallel-benchmark.md` + 17 项矩阵测试）、`e983dd6`（分片目录修复） |
| Wave 3 | WS9 报告缓存评估（P2-2） | 已完成评估；后续已按 opt-in 实现（见 §15.3） | `b0877dd` 评估；实现 `02e2d3c`；`docs/ws9-cache-evaluation.md`、`docs/ws9-cache-implementation.md` |
| Wave 3 | WS7 UI-P2/P3 页面深化、动效/主题/高 DPI（P2-3、P2-4） | 已完成并合入 | `8f0e6b2` |
| Wave 3 | WS10 双 UI / 8 页签决策材料（P2-5） | 已完成材料：推荐 Option A | `c13e53f`；`docs/ws10-dual-ui-decision.md`（按 D5 不合并页签、不退役桌面端） |
| Wave 3 | 上一轮 P1/P2 性能验证记录 | 已记录（高负载环境，非安静口径） | `78c3524`；`docs/wave-p1-p2-validation.md`（保留为历史记录） |
| Wave 4 | R&D-1 / D7 编译型流式核心 | 已完成 1–2 周 spike（仅原型；产品接入暂不立项，见 §15.4） | D7（`c4e5281` 计划 §11.6）；spike `987ac3d` / `50b8196`；`docs/rd-native-spike-report.md`、`docs/audit/d7-native-spike-benchmark.json` |
| 收尾 | 安静环境复测与状态回填（本卡） | 已完成并合并（审查通过，`4406b32`） | 分支 `docs/quiet-revalidation-2026-12-29`；仅改 `docs/`；安静窗口通过用户授权的 GROMACS 临时暂停（约 192s，SIGSTOP 17:21:56 → SIGCONT 17:25:08；记录 paused_seconds=197.8s 含恢复后采样）+ 基准高优先级获得，测后已 SIGCONT 恢复；原始记录 `docs/audit/quiet-*.json`、`quiet-window.json` |
| 后续 | 2026-12-29 follow-up（WS2 复测、WS8 勘误、WS9 缓存、D7 spike） | 已完成并合并（`9f6b5f7`） | §15.1–§15.4；提交 `85de723`、`014daea`、`02e2d3c`、`108dfe2`、`987ac3d`、`50b8196` |
| 后续 | WS10-A `gigaxml.web` 与 `gigaxml.gui` 解耦 | 已完成并合并/推送（`0ec025d`） | §15.5；提交 `6228985`、`0ec025d`；共享模型迁至 `gigaxml.workbench` |

### 14.2 实测结果与偏差

安静窗口说明：用户明确授权临时让基准进程 CPU 优先并在测试后恢复 GROMACS；实际执行时将 WSL 内 `gmx mdrun`（PID 5808）`SIGSTOP` 约 192 秒（17:21:56–17:25:08；套件 `paused_seconds=197.8s` 含恢复后采样到 17:25:14），期间系统 CPU 中位 4.2%，各 run 期间 psutil 1s 采样中位 9.7–10.8%、最大 23.6%，可用内存约 74 GiB；测完 `SIGCONT` 恢复（状态 R、CPU 约 1,150–1,500%，恢复后负载 55–65%）。详见 `docs/wave-p1-p2-validation.md` 与 `docs/audit/quiet-window.json`；非安静尝试保留在 `docs/audit/recheck-*.json` 与 `highprio-baseline.json`，不作结论依据。

| 指标 | 审查基线（`docs/audit/`） | 目标 / 门槛 | 上一轮验证（`78c3524`，46–64% 负载） | 安静环境复测（2026-12-29） | 结论 / 偏差 |
|---|---:|---|---:|---|---|
| WS1 完整写出（s100，6 字段 CSV） | 6.566s / 44,351 rec/s | ≤5.9s；-15% 期望≈5.58s | 5.835s / 49,903.5 rec/s（-11.1%） | **5.146s / 56,588.5 rec/s（-21.6%；3 次：5.146/5.116/5.213）** | 安静窗口门禁与 -15% 期望均达标；parse 2.227s、extract 4.601s、CLI 5.749s 均优于基线；上轮高负载 -11.1% 保留为历史 |
| WS1 峰值增量 / 输出 | Δ4.91 MiB；18,928,233 B；sha `7a7e080d…` | Δ≤5.91 MiB；字节/sha 不变 | Δ5.59 MiB；字节/sha 不变 | Δ5.56 MiB（peak 32.08）；18,928,233 B；sha 不变 | 门禁项通过（Δ5.56 ≤ 5.91） |
| WS5 `inspect --json --infer-types` | 15.314s（普通 9.354s） | ≤10.5s | 7.878s（普通 7.943s） | **7.159s（7.168/7.151；普通 7.397s：7.231/7.563）** | 安静窗口达标（-53.3% vs 15.314s）；普通 inspect -20.9% |
| WS5 普通 `inspect --json` 输出 | 10,035 B，sha `c8cf195c…` | 字节与基线一致 | 9,992 B（相对 `data` 路径短 43 B；内容同） | **10,035 B，sha `c8cf195c…` 一致** | 字节与 sha256 与基线逐字节一致 |
| WS5 `--infer-types` 输出差异 | 基线无 `value_samples`（sha 同普通） | 序列化 `value_samples` + 采样元数据（D3） | 17,885 B（相对路径）；含 `value_sampling` 有界元数据 | **17,928 B（绝对路径；较相对路径多 43 B），sha `7d82ce30…`** | 行为符合 D3；`value_sampling = {truncated: true, bounded: true, sampled_records: 2000, sample_limit: 2000, complete: false}`；`value_samples` 7 个顶层路径，记录路径 2000 条、每槽上限 32 值 |
| WS6 `--version` 启动 | 0.238s | 不劣于 0.238s | 0.066s（`--help` 0.114s） | **0.061s（0.065/0.061/0.061/0.054/0.063）** | 达标（-74.4% vs 基线；上轮 0.066s） |
| WS6 writer-only CSV / JSONL / Parquet | 0.608 / 0.769 / 0.583s | 改善约 0.2–0.4s（估算） | 0.539 / 0.769 / 0.447s（-0.069 / 0 / -0.136） | formats 单次：**0.371 / 0.523 / 0.354s（-0.237 / -0.246 / -0.229）**；3 次中位：**0.458 / 0.628 / 0.317s（-0.150 / -0.141 / -0.266）** | 未定论项已由安静窗口解决：改善真实存在且无回退；Parquet 与 formats 单次达 ≥0.2s，CSV/JSONL 的 3 次中位略低于 0.2s 估算下界 → **部分达标/边界**，不改门槛 |
| WS6 输出字节 | CSV 18,928,233；JSONL 40,768,191；Parquet 5,023,301 | 字节不变 | 一致 | **一致**（formats 与 writer-only 均核对）；sha：CSV `7a7e080d…`（同基线）、JSONL `e70388d8…`、Parquet `4ec1026a…` | 字节全部一致；JSONL/Parquet 基线文档未记录 sha，已登记本轮稳定值 |
| WS8 并行（s400） | CLI 28,797 rec/s（40.449s） | 16 workers 完整层 ≥240k rec/s；6–8x 估算；<4x 停止 | — | 未重测（可选；为缩短 GROMACS 暂停时间跳过） | `docs/ws8-parallel-benchmark.md`：16 workers 4.171s / 279,276 rec/s，5.85x vs `--workers 1` 24.381s；≥240k 达标，低于 6–8x 估算但高于 4x 停止线；sha `312ec55b…` 与单进程一致；树峰值 440.7 MiB（CSV）/459.2 MiB（Parquet），单 worker ≤35 MiB 预算（实测 29.8/30.4 MiB）；机器说明已由 §15.2 更正为 16 physical / 32 logical CPUs |
| WS9 报告缓存 | inspect 全量 9.197s（s100）/33.145s（s400） | 仅 opt-in 且证明默认不变与隐私安全才进入产品 | — | — | 原评估结论「暂不实现」；后续已按 opt-in 实现（§15.3，`02e2d3c`）：默认关闭，仅 `--cache`/`--cache-dir` 显式启用；实现/隐私/基准见 `docs/ws9-cache-implementation.md`，原评估见 `docs/ws9-cache-evaluation.md` |
| WS10 双 UI / 8 页签 | GUI 约 12.9k 行/479 tests；Web 约 1.9k 行 + 5.3k 前端/68 tests | 数据驱动决策材料 | — | — | 材料推荐 **Option A：保留双端 + 共享 Qt-free 模型**；按 D5 不合并 8 页签、不退役桌面端；后续 WS10-A 已完成并合并/推送（§15.5，`6228985`/`0ec025d`）：共享模型迁至 `gigaxml.workbench`，web 不再导入 `gigaxml.gui` |
| D7 编译型核心 | — | 四门槛（卖点、构建链、spike ≥300k rec/s/≤35 MiB/输出一致、长期维护） | — | — | 原「暂不立项」；2026-12-29 已完成 1–2 周 spike（§15.4，`987ac3d`/`50b8196`）：技术 spike GO，产品接入 `--engine native` 当前 NO-GO；见 `docs/rd-native-spike-report.md` |
| WS2 桌面流程 | 35.168s / 4 次 inspect（`desktop.json`） | ≤10s / 1 次 inspect | — | 安静窗口复测中位 8.478s / 1 次 inspect（§15.1） | 已合入共享 report/纯函数生成/状态同步与测试；`desktop.json` 为改造前基线；WS2 安静复测由 §15.1 关闭（遗留项 7 已关闭，`ws2-quiet-*.json`） |

### 14.3 遗留项与需主会话复核

1. 安静环境复测结果与 WS6 结论见 `docs/wave-p1-p2-validation.md`「Quiet-environment re-test (2026-12-29) — 安静环境复测」章节；原始记录为 `docs/audit/quiet-baseline.json`、`quiet-infer-types.json`、`quiet-formats.json`、`quiet-writer-only.json`、`quiet-startup.json`、`quiet-window.json`。
2. 安静窗口获取方式需主会话知悉：用户明确授权临时让基准进程 CPU 优先并在测试后恢复 GROMACS；实际执行时将 WSL 内 `gmx mdrun`（PID 5808）`SIGSTOP` 约 192 秒（17:21:56–17:25:08；套件 `paused_seconds=197.8s` 含恢复后采样），期间系统 CPU 中位 4.2%（各 run 期间中位 9.7–10.8%、最大 23.6%），测完 `SIGCONT` 恢复（恢复后状态 R、CPU 约 1,150–1,500%，负载 55–65%）。未停止其他用户进程；未改产品代码/阈值。
3. 非安静尝试记录保留在 `docs/audit/recheck-*.json` 与 `docs/audit/highprio-baseline.json`，均已明确标注为非安静口径，不作为结论依据（包括高优先级但未暂停 GROMACS 时 WS1 写出 6.689s 的 SMT/内存带宽争用现象）。
4. WS1 在安静窗口已同时满足 ≤5.9s 门禁与 -15% 期望（5.146s / -21.6%）；上轮高负载 5.835s / -11.1% 仅作历史对照；未调整任何门槛。
5. WS6 writer-only 结论为「部分达标/边界」：formats 单次三项均 ≥0.2s，3 次中位 Parquet -0.266s 达标、CSV -0.150s / JSONL -0.141s 略低于 0.2s 下界；启动、输出字节与 CSV sha 全部达标；未调整估算或门槛。
6. `docs/ws8-parallel-benchmark.md` 的机器说明写为 “16 logical CPUs”，而本机为 16 物理 / 32 逻辑核；本卡未修改该历史基准文档，留待主会话确认是运行环境差异还是文档笔误。WS8 可选安静复测未执行（为缩短 GROMACS 暂停时间跳过）。**状态：已关闭（§15.2）**——`docs/ws8-parallel-benchmark.md` 已更正为 16 physical / 32 logical CPUs，基准数字未改；WS8 未补测。
7. WS2 的 `measure_desktop.py` 安静环境复测未包含在本卡范围；如需关闭 C4 的 8–10s 估算，应单独补测。**状态：已关闭（§15.1）**——安静窗口复测完成（3 次中位 8.478s、每次 1 次全量 inspect；原始记录 `docs/audit/ws2-quiet-*.json`）。
8. 本卡只改 `docs/`，未修改 `src/`、`tests/`、`benchmarks/`、`.github/` 或任何阈值。

---

**计划维护**：每完成一个波次，由主指挥在本文档「状态表」更新实际数字、偏差、未决事项与下一步；所有数字必须可追溯至 `docs/audit/` 的原始 JSON 或新产生的基准记录。

---

## 15. 后续决策与执行记录（2026-12-29）

本节记录用户在 2026-12-29 决策弹框中确认的 4 项遗留跟进工作。全部工作位于独立分支
`feat/followup-decisions-2026-12-29`（基线 `main` @ `4406b32`），按 Part 1→4 顺序提交，
不合并到主会话分支，完成后由主会话审查。本节只追加记录，不修改前文历史目标、阈值、审查报告或 D1–D7 决策。

> **后续状态（2026-12-29）**：`feat/followup-decisions-2026-12-29` 已完成审查并合并为 `9f6b5f7`（Part 1–4 提交见 §15.4 末尾）；WS10-A 已完成并合并/推送，见 §15.5。

### 15.1 Part 1 — WS2 桌面流程安静窗口复测（关闭 §14.3 遗留项 7）

- **环境/方法**：Windows 11 x86_64，16 物理 / 32 逻辑核，125.64 GiB RAM，Python 3.12.10，lxml 6.2.1，PySide6 6.12.1；`PYTHONPATH=<worktree>/src`、`QT_QPA_PLATFORM=offscreen`、数据 `s100.xml`（105,544,518 B，sha `c2ca01aa…`）。原 `docs/audit/measure_desktop.py` 未修改（其在 WS2 后仍按面板隔离驱动 Execution，缺少共享 report 会等待 120s 超时）；改用等价临时脚本驱动真实 `MainWindow` 流程：打开文档 → Structure 分析（唯一一次全量 inspect）→ 选中候选（示例值 `sample -n 1`）→ Fields 从候选重生成（`--infer-types`，200 条有界 `sample`）→ Execution 从共享 report 取总数，并包裹 `CliProcess.start` 统计所有 CLI 子进程。（后续治理任务 4 已将该流程正式重写进 `docs/audit/measure_desktop.py` 并入库，见 `docs/audit/README.md`。）
- **GROMACS 暂停与恢复（用户授权）**：暂停 WSL Ubuntu-24.04 内 `gmx mdrun`（PID 5808，`SIGSTOP` 于 17:50:58 local，期间状态 `T`；`SIGCONT` 于 17:52:07 local，`paused_seconds=69.2s`）。暂停前负载 69.9/62.9/64.1%（中位 64.1），暂停后 3.7/5.2/33.6/11.0%（中位 8.1），可用内存 71.52→72.01 GiB；恢复后状态 `R`、约 1,333% CPU，负载 62.8/67.0/68.4/63.6%（中位 65.3），可用内存 71.68 GiB。未停止其他用户进程。
- **残余负载说明**：GROMACS 已确认暂停，但未获授权停止的其他进程（MsMpEng、WPS、Edge、其他 agent 会话）使三次 run 的 pre-run 中位为 13.6/31.8/13.6%、during-run 中位为 25.4/34.8/27.0%（最大 44.4%），harness `quiet_environment=false`；因此口径为「GROMACS 暂停 + 已记录残余负载」，非严格空闲机器。
- **结果（3 次，s100）**：

| 步骤 | 基线 `desktop.json` | Run 1 | Run 2 | Run 3 | 中位 | 相对基线 |
|---|---:|---:|---:|---:|---:|---:|
| Execution 总数探针 | 7.513s（全量 inspect） | 0.000s | 0.000s | 0.000s | **0.000s** | 无子进程，总数 291,200 来自共享 report |
| Structure 分析 | 7.416s（全量 inspect） | 7.779s | 8.424s | 7.855s | **7.855s** | 唯一一次全量 inspect（+0.439s，残余负载） |
| 示例值链 | 8.028s（inspect + sample） | 0.295s | 0.293s | 0.294s | **0.294s** | 仅 `sample -n 1` |
| Fields 重生成（`--infer-types`） | 12.211s（全量 inspect + 采样） | 0.391s | 0.328s | 0.329s | **0.329s** | 仅 200 条有界 `sample` |
| **流程合计** | **35.168s** | **8.465s** | **9.045s** | **8.478s** | **8.478s** | **-26.690s（4.15x）** |
| 全量 inspect 次数 | 4 | 1 | 1 | 1 | **1** | 4→1 |
| sample 次数 / CLI 子进程总数 | -- | 2 / 3 | 2 / 3 | 2 / 3 | **2 / 3** | -- |

- **结论**：三次均满足 WS2 门禁（流程 ≤10s、全量 inspect=1）；中位 8.478s 达成 ~8s 期望（Run 2 为 9.045s，受残余负载影响）。输出/候选/示例值/Fields 校验均正常；未调整门槛或产品代码。原始记录：`docs/audit/ws2-quiet-1.json`、`ws2-quiet-2.json`、`ws2-quiet-3.json`、`ws2-quiet-window.json`；详细记录见 `docs/wave-p1-p2-validation.md`「WS2 desktop quiet re-test (2026-12-29)」。
- **关闭遗留项**：§14.3 遗留项 7（WS2 `measure_desktop.py` 安静环境复测未包含）由本节关闭（历史条目保留不改）。

### 15.2 Part 2 — WS8 机器说明与文档勘误（只改文档，不补测 WS8）

- `docs/ws8-parallel-benchmark.md`：将机器说明从 “Windows x86_64, 16 logical CPUs, local NVMe, Python 3.12.10, lxml 6.2.1.” 更正为实际环境 “Windows 11 x86_64, 16 physical / 32 logical CPUs, 125.64 GiB RAM, local NVMe, Python 3.12.10, lxml 6.2.1.”；基准数字（`--workers 1` 24.381s / 47,775 rec/s、`--workers 16` 4.171s / 279,276 rec/s、5.85x、sha `312ec55b…`、内存 440.7/459.2 MiB 等）与结论均未改动。
- `docs/audit/README.md`：修正 D6 之前关于 `.gitignore:60` 忽略 `docs/`、需 `git add -f` 的过时表述（顶部说明与 §5 第 8 条），改为 `.gitignore` 已不忽略 `docs/`、docs 正式跟踪（`.gitignore:54-56`，D6）；历史测量数据未改。
- `BENCHMARK-METHODOLOGY.md`：同步修正同一过时说法（原第 7 行附近“docs/ 被 gitignore、克隆后不可见”），改为 D6 后 `docs/` 刻意跟踪；基准方法/数字未改。
- 保留不改：`docs/first-principles-audit.md`（按本卡约束不修改；其中 D6 之前的 docs/ 忽略表述作为历史审查记录保留）、`docs/gigaxml-improvement-plan.md` 前文历史、`docs/wave-p1-p2-validation.md` 历史章节中“16 logical CPUs 待主会话确认”的标注（该差异已在本节确认并修正）。`tests/unit/test_public_api.py` 与 CI 注释中的旧说法不在本卡文档勘误范围内，留待后续治理清理。
- **未补测 WS8**（按用户 2026-12-29 决策）；WS8 现有基准记录与 opt-in 实现保持不变。

### 15.3 Part 3 — WS9 opt-in inspect 报告缓存（实现 + 隐私/基准记录）

- **决策依据**：按用户 2026-12-29 决策，仅当 `docs/ws9-cache-evaluation.md` 五项条件全部满足才实现；缓存默认关闭，仅 `--cache`/`--cache-dir` 显式启用，未启用时输出、退出码与文件系统行为不变。
- **实现提交**：`02e2d3c`（`feat: add opt-in inspect report cache (WS9)`）；新增 `src/gigaxml/inspection/cache.py`、扩展 `src/gigaxml/cli_pkg/inspect_cmd.py` 与 `src/gigaxml/cli.py`、新增 `tests/unit/test_inspect_cache.py` 与 `tests/integration/test_inspect_cache_cli.py`；有意更新 `tests/unit/test_cli_surface.py` 固定 CLI 表面表（新增 3 个 inspect flag）与 `tests/integration/test_inspection_architecture.py` 允许列表/参数化模块清单（加入 `cache`）。全部实现仅用标准库，未新增运行时依赖。
- **CLI 与默认不变性**：`inspect --cache`、`inspect --cache-dir DIR`（隐含 `--cache`）、`inspect --clear-cache`（不接 source；与 source 组合退出 2）；空 `--cache-dir` 退出 2；stdin 与非普通文件跳过缓存并输出 stderr 警告；默认路径不调用缓存模块、不创建目录/文件；命中/未命中均无额外输出，`--json`、文本与 `--generate-config` 与未缓存运行逐字节一致。
- **键/存储/并发/隐私**：内容寻址键 = source 字符串 + 流式 SHA-256 + 大小 + inspect 选项（`max_paths`/`max_depth`/`collect_values`/`value_sample_records`/`sample_bytes`/`sample_records`/`namespaces`）+ cache/report/tool 版本；报告以完整浮点精度往返；兄弟临时文件 + `Path.replace`（`with_name`，不使用 `tempfile`）、LRU 上限（默认 32 MiB / 256 条）、损坏/缺失回退、`--clear-cache` 仅删除 gigaxml 缓存匹配文件；POSIX 目录 0700/文件 0600，Windows 权限依赖用户私有目录 ACL；内容、位置、权限、保留/清理与残余风险详见 `docs/ws9-cache-implementation.md`。
- **五项条件核对**：1 显式 opt-in/默认关闭（测试断言关闭时不创建文件且不调用默认目录）；2 内容寻址键与内容/选项/版本失效测试、输出字节一致；3 并发/损坏/锁/上限/清理测试；4 单元 + CLI 集成测试与 s100 cold/warm/uncached 基准；5 隐私审查文档。五项均满足。
- **基准（s100，提交 `02e2d3c` 干净工作树，GROMACS 运行中，非安静口径）**：raw `docs/audit/ws9-cache-benchmark.json`；uncached 9.2499/9.2240s 中位 **9.2370s**；cold 7.9240/8.1838s 中位 **8.0539s**（本次运行期间系统负载由 71–77% 降至 55–60%，cold 与 uncached 的差异不作为加速结论）；warm 0.2550/0.2375/0.2328s 中位 **0.2375s**（相对 uncached **38.89x**）；纯 SHA-256 0.0674–0.0815s 中位 **0.0721s**；三种模式 stdout 均 10,035 B / sha256 `c8cf195cc85bf2c0620f24dcb94a6af772f03c621cfefe3f8cabae47c384265d` 完全一致；缓存条目 8,658 B（1 条）。
- **验证**：缓存单元 + CLI 集成测试 49 passed in 3.57s；受影响定向套件 170 passed in 13.93s；`tests/unit tests/golden tests/security tests/web` 1015 passed, 1 skipped（`test_version` 在 HEAD 非 tag 时跳过）；完整 `tests/integration` 1285 passed, 7 warnings in 639.92s（7 个为既有 Qt drag 事件弃用警告）；`ruff check .`、`ruff format --check .`、`tools/check_comments.py`、`tools/ci_selfcheck.py shape/tracked/deps` 均通过。完整 integration 跑在实现代码上；其后仅对两个新测试文件做了 ruff 格式化与文档改动，无逻辑改动。
- **文档**：`docs/ws9-cache-implementation.md`（设计/隐私/基准/验证）、`README.md` 增补 opt-in 用法、`docs/ws9-cache-evaluation.md` 顶部状态注记、`docs/audit/ws9-cache-benchmark.json`（干净提交重跑）；未修改默认 `src/` 行为或任何基准阈值。
- **风险/留待主会话**：默认关闭故默认路径无行为变化；显式启用后才有磁盘/隐私面；跨平台 CI 未运行（Windows 锁文件/POSIX 模式以本机与模拟测试覆盖）；键包含 source 字符串，同内容文件移动路径会重新冷算；残余风险（同用户可读明文、缓存非完整性认证、原地同大小同 mtime 修改窗口、显式 world-readable cache-dir）已记录于实现文档。

### 15.4 Part 4 — D7 编译型流式核心 1–2 周 spike（仅原型，不接产品）

- **范围与约束**：按用户 2026-12-29 决策，D7 只做限时可行性 spike，不改变产品默认路径、`src/` 行为或任何基准阈值，不新增运行时依赖；原型完全隔离在 `spikes/native-extractor/`，报告为 `docs/rd-native-spike-report.md`，原始数据 `docs/audit/d7-native-spike-benchmark.json`。
- **原型**：仅用 Rust 标准库（无 crate）的单一二进制，支持固定六字段审计配置（`docs/audit/configs/six_fields.yaml`）：记录 `/catalog/products/product`，字段 `id`（`@id`）、`type`（`@type`）、`name`、`category`、`price`（float）、`manufacturer/name`；`src/main.rs` 1,041 行；`cargo build --release --offline` 约 2s；release 二进制 225,792 B（sha256 `c8bc4708…`）。流式 `BufReader`/`BufWriter`（各 1 MiB）+ 复用缓冲；输出写兄弟临时文件成功后 rename（Windows 上非崩溃原子）；支持 `--source`/`--output`/`--record-path`/`--stats`。
- **输出等价性**：s100 三次基准运行及 plateau 运行均输出 291,200 条记录（含表头 291,201 行）、18,928,233 B、sha256 `7a7e080d2eaa7fbeb68a7973be59fa9a4f3d9a9a052348e7c8ed9f61a05ffb0d`，与 `data/audit_out.csv` 逐字节一致（3/3）；s400 输出 1,164,800 条、76,215,553 B、sha256 `312ec55b542713c6e310071b54b0d81173361fc869e068f70f433a008c64b55c`，与 `data/audit_s400.csv` 一致；验证了表头、CRLF、字段顺序、嵌套 `manufacturer/name` 及 Python `str(float)` 格式（Rust Display 对 `1.0` 输出 `1`，原型在无小数点/指数时补 `.0`）。
- **性能/内存（非安静环境：GROMACS 运行中，未为 D7 暂停任何进程；原生 harness 前后负载 62.6%/58.9%，WS9 窗口 55–77%；可用内存约 74.5 GiB）**：
  - s100 原生 3 次：wall 0.4668/0.3675/0.4526s，中位 **0.4526s**；内部计时中位 0.4359s；吞吐中位 **668,062 rec/s**（范围 642,855–837,816）；峰值 **6,270,976 B（5.98 MiB）**，自读 `PeakWorkingSetSize` 与外部 2 ms 进程树采样一致。
  - s100 Python `gigaxml extract` 2 次：7.6788/7.2858s，中位 **7.6788s**；进程树峰值 40,996,864 B（39.1 MiB），单进程峰值 36,724,736 B（35.0 MiB）；原生中位 wall 加速 **16.97x**，峰值约为 Python 进程树的 1/6.5。
  - 内存平台期（原生各 1 次）：s10 10.5 MB → 0.0721s / 574,445 rec/s / 6,258,688 B；s100 105.5 MB → 0.3234s / 957,444 rec/s / 6,270,976 B；s400 423.0 MB → 1.5762s / 746,567 rec/s / 6,262,784 B。输入与记录数各增 40x，峰值波动 <0.3%（≤16 KiB），确认有界流式内存。
  - 对照 D7 原型门槛：≥300k rec/s 达标（中位 668k，最低 643k，约 2.1–2.8x 余量）；≤35 MiB 达标（约 5.98 MiB，约 5.8x 余量）；输出字节/行数一致达标；错误语义在退出码与不产生输出文件上达标。
- **错误语义（4 个夹具）**：缺失源文件、畸形 XML、记录路径不匹配、非法 float 四种情况下，原生与 Python 均退出 1 且不产生输出文件；stderr 文案不同（原生缺失文件含本地化 OS 错误；原生畸形 XML/路径/字段错误为自定义英文）。产品化前需稳定英文错误映射、结构化错误码与跨引擎错误夹具套件。
- **构建链/打包评估**：当前产品为 Python 3.11–3.13 纯 Python 包 + 三个 PyInstaller GUI 产物（windows-latest、macos-15 arm64、ubuntu-22.04 x64），CI 未安装 Rust 也未构建原生二进制；接入原生后端需在 CI 增加 Rust 工具链与三平台目标构建、签名/公证/校验和/SBOM 更新、PyInstaller sidecar 打包（或 PyO3 扩展，但会新增 crate/maturin 依赖）、跨引擎 parity 测试、FFI/unsafe 与解析器安全审查、以及 Python+Rust 双实现长期维护。原型仅验证 Windows MSVC 构建与 `psapi`/`kernel32` FFI，Linux `/proc/self/status` 与 macOS fallback 未编译测试。
- **Go/no-go 建议**：**技术 spike：GO**（原型四项技术门槛全部有裕量达成）；**产品接入 `--engine native`：当前 NO-GO**（不建议本周期接入：构建/签名/打包链成本高、CI 无 Rust、需双引擎 parity 与安全审查，而现有 Python 路径已满足 WS2/WS1/WS8 预算，且无原始吞吐为核心卖点的需求证据）。重新评审触发条件：原始吞吐成为核心卖点，或真实负载在 Python 路径超时/超内存且 opt-in 并行路径不适用；届时另立实现项目，本原型仅保留为参考，`src/` 不导入 `spikes/` 任何代码。
- **能力边界/风险**：仅固定六字段配置；仅简单根锚定记录路径；仅 UTF-8，不支持 gzip/stdin、命名空间、`//`/`*`/谓词、DTD/实体声明、quarantine/on-error、checkpoint/resume、进度/UI；极端数量级 float 格式与 Python 指数阈值可能不同；错误文案不同；仅 Windows 测试且非安静环境；Python 基线仅 2 次；合成审计数据、无 fuzzing/安全审计；输出替换在 Windows 非崩溃原子；`spikes/` 不在产品测试/CI 内。
- **验证与隔离**：`cargo build --release --offline` 通过；s100/s400 输出 sha 与行数核对通过；Part 4 只新增 `spikes/native-extractor/`（README、Cargo.toml、Cargo.lock、`.gitignore`、`src/main.rs`）、`docs/rd-native-spike-report.md`、`docs/audit/d7-native-spike-benchmark.json` 与本计划 §15.4；未修改 `src/`、默认 CLI、测试、阈值或依赖。Part 4 后再次运行 `ruff check .`、`ruff format --check .`、`tools/check_comments.py`、`tools/ci_selfcheck.py shape/tracked/deps` 应保持通过（见提交记录）。
- **最终 gate 与合并记录**：follow-up 分支 `feat/followup-decisions-2026-12-29` 的静态 gate 在 `9f6b5f7` 复核通过（`ruff check .`、`ruff format --check .`、`tools/check_comments.py`、`tools/ci_selfcheck.py shape/tracked/deps`）；各 Part 测试记录见 §15.1–§15.4。该分支已合并为 `9f6b5f7`（Part 1–4 提交：`85de723`、`014daea`、`02e2d3c`、`108dfe2`、`987ac3d`、`50b8196`）。

### 15.5 WS10-A — `gigaxml.web` 与 `gigaxml.gui` 解耦（已完成并合并/推送）

- **范围**：WS10-A 将 `gigaxml.web` 与 `gigaxml.gui` 解耦；共享 Qt-free 模块（`cli_process`、`progress`、`run_state`、`sampling`、`settings`、`document_info`、`job_history`、`recent_files`、`saved_configs`，以及因 `document_info` 依赖而一并迁出的 `i18n`）迁至 `gigaxml.workbench`。桌面 GUI 内部改用规范 workbench 路径；`gigaxml.gui.*` 保留兼容 shim（`run_state` 用代理模块保留 `__file__` 与属性写透）。web 不再导入 `gigaxml.gui`。
- **提交/合并**：分支 `feat/ws10a-web-decouple-gui`（基线 `9f6b5f7`）提交 `6228985`（重构）与 `0ec025d`（架构守卫测试）；已合并并推送到 `origin/main`，`main` 与 `origin/main` 均为 `0ec025d`。
- **验证**：完整 CI 测试集 `2354 passed, 1 skipped`；`ruff check .`、`ruff format --check .`、`tools/check_comments.py`、`tools/ci_selfcheck.py shape/tracked/deps` 通过；屏蔽 PySide6 后 `import gigaxml.web.server` 成功且不加载 `gigaxml.gui`。

## 16. 后续决策记录（2026-12-29）

本节记录用户对审查遗留 6 项决策的选择。除第 6 项按选择执行低优先清理外，其余均为保持现状/接受结论，不改产品代码、门槛或默认行为。

| # | 决策项 | 用户决定 | 记录/执行 |
|---|---|---|---|
| 1 | WS10 使用数据 | **不引入遥测**：保持零遥测现状，继续维护双端，不做使用数据收集 | 无代码/配置变更；双端继续维护，不收集桌面/安装器使用数据 |
| 2 | WS6 性能结论 | **接受「部分达标/边界」结论**：保留记录，不改门槛，不再投入微优化 | 保留 §14.2 WS6 记录与 `docs/wave-p1-p2-validation.md`；不调整 writer 门槛 |
| 3 | D7 原生核心 | **保持 NO-GO/观察点**：原型仅作参考，不接产品，仅在触发条件出现时重新评审 | 保持 §15.4 结论；`spikes/native-extractor/` 仅作原型，`src/` 不导入；不新增 `--engine native` |
| 4 | WS8 并行抽取 | **保持跳过安静复测**：沿用现有 WS8 基准记录，不再复测 | 沿用 `docs/ws8-parallel-benchmark.md` 与现有 opt-in `--workers N`；不追加安静复测 |
| 5 | 测试套件耗时 | **暂缓，不投入**：维持现状，等 CI 成本或开发节奏成为问题时再评估 | 不拆分/裁剪测试套件，不改 CI 测试目录；后续仅在触发条件出现时评估 |
| 6 | 低优先清理（assets 小图标与历史 audit JSON） | **两者都清理**：同时移除未引用小图标和重复历史 audit JSON，并更新相关脚本与文档 | 见同分支清理提交：删除 `assets/gigaxml-{16,32,64,128,256,512}.png`，保留 `gigaxml.png`/`gigaxml-1024.png`/`.ico`/`.icns`，更新 `tools/make_icon.py`；删除 `docs/audit/optimized-{1,2,3,rn-1,rn-2}.json`，保留 `optimized.json`，更新 `docs/audit/README.md` 与 `docs/first-principles-audit.md` 引用 |

### 16.1 分支与本地整理（2026-12-29）

- **本地分支**：已合并的 `feat/ws10a-web-decouple-gui`（`0ec025d`）、`chore/review-followups-2026-12-29`（`240ed50`）、`docs/decisions-2026-12-29`（`915c211`）全部删除；本地仅保留 `main`，三个 worktree 均对齐 main。
- **远端分支**：Dependabot PR #12（`softprops/action-gh-release` 3.0.3 → 3.1.0）合并为 `bbac118`；PR #7（`pypa/gh-action-pypi-publish` 1.14.2 → 1.14.3）原先因 `tests/unit/test_supply_chain_guards.py` 硬编码旧 pin 而 CI 失败，测试改为动态发现当前 SHA pin 与版本注释（`723c6a3`）后合并为 `521e714`；两个远端分支均已删除，`origin` 仅保留 `main`。
- **本地缓存整理**：清理三个 worktree 的 `.pytest_cache`、`.ruff_cache`、`.hypothesis`、`__pycache__` 与 `web/static/node_modules/.vite-temp`；保留 `.venv-revamp/`、`data/`、`state/`、`web/static/node_modules/`、`src/gigaxml.egg-info/`。主检出工作树干净。
- **历史分支说明**：前文出现的分支名（`feat/web-workbench`、`audit/first-principles`、`docs/quiet-revalidation-2026-12-29`、`feat/followup-decisions-2026-12-29`、`feat/gigaxml-p1-p2-completion`、`feat/ws10a-web-decouple-gui` 等）均为历史记录；相关分支已合并进 `main` 并清理，提交号保留可追溯。
- **当前 `main` / `origin/main`**：`fefc76a`。
- **已知问题（已修复）**：`test` 工作流在 Ubuntu 覆盖率任务失败——基线测试全部通过（2338 passed），但总覆盖率 93.35% 低于 `--cov-fail-under=95`（自 2026-12-27 波次起；Windows 任务通过）。已由 `c61cf86` 修复（新增并行扫描/worker/合并内部测试与 parser-free 辅助测试）：本地按 CI 同款完整覆盖率命令运行 `2409 passed, 1 skipped`，总覆盖率 **96.20%**（432/11,365 未覆盖，门槛 95%）；未修改 CI 配置或覆盖率门槛。
- **CI 验证（2026-12-29，run 52594329167，`fefc76a`）**：已执行的 job 全部通过——`test (3.11)`、`test (3.12)`、`test (3.13)`（含 95% 覆盖率门禁）、`test (windows-latest, 3.13)`、`performance-baseline`、`runtime dependency vulnerabilities`、`the workflow's own claims`；`test (macos-15, 3.13)` 两次尝试（attempt 1/2）均在 15 分钟内未分配到 runner 被 GitHub 取消（0 steps），属 runner 排队/基础设施问题，非代码失败，待后续重跑确认。（后续确认：`macos-26` 在 2026-12-31 的 run 52997447628、53004839396、53034581453 均已通过，见 §17。）

## 17. 收尾记录（2026-12-31，2027-01-01 完成）

- **v1.6 UI/UX 审计**：35 项（Web UI-W01–W16、桌面 UI-D01–D19）已由 PR #13 合入 `main`（修复提交 `8729734a`、`0e1c7ec9`；合并提交 `7ea6f82a`）。独立全量 pytest：`2546 passed, 8 skipped, exit 0`；CI run 52997447628、PR run 53004839396、main push run 53034581453 全部 8 个 job 通过。
- **分支清理**：本地与远端仅保留 `main`；`fix/ui-ux-audit-v16` 已删除；detached worktree 保留未动。
- **夜间 mutation 守卫修复**：`tools/mutation.py` 的 config/fields 变异目标随 parser-free 拆分迁移到 `config_shape.py` / `field_shape.py`，并修复 `writers-csv-bool-inverted`、`config-required-coerced` 与两个 self-test 锚点；`--self-test` 通过，完整 `--keep-going` 运行 **28 killed, 0 survived**（216.4s，exit 0）；`workflow_dispatch` 夜间 run 53042540775 通过（3m12s）。
- **发布页面与 tag**：GitHub Release v2.1.0 页面正文已同步 `packaging/RELEASE_NOTES.md`（含 v1.6 UI/UX 审计、Known limitations、peak guard 段落）；`v2.1.0` tag 从 `2df4febb` 移动到本次收尾提交（`git rev-parse v2.1.0`），由 `package` 工作流重新构建三平台产物并更新 Release 附件；`pypi-publish` 增加“版本已存在则跳过上传”的保护，避免重发 2.1.0 时失败。
- **基准记录更新**：`benchmarks/compare/results.json` 在 `ceee1e45` 干净工作树重跑 2.1.0 全量对比（100MB/1GB/4GB × 5 repeats；Windows 11、Python 3.12.10、lxml 6.2.1、xmltodict 1.1.1、pandas 3.1.2、125.6GB RAM，起始 CPU 负载约 76%，wall-clock 偏高且噪声较大）；`benchmarks/history/2.1.0.json` 写为 `recorded: true`，2.0.0/1.1.0 注记标明单槽 `results.json` 已迁移；`benchmarks/compare/REPORT.md` 顶部新增 2.1.0 当前记录表，`README.md` 对比表/文字与 `benchmarks/history/README.md` 同步更新；`verify_peaks.py` 检查 60 个读数、15 个近地板读数凭完整行数证据接受，rc 0；`test_benchmark_provenance.py` 按新数据形状更新（4GB pandas 现为 exit 0 但少写 1,429,504 行、峰值 72.5GB；1GB pandas 仍为 0/5 失败）。
- **文档与 issue/PR**：`docs/desktop-ui-redesign.md` Phase 0 状态与后续建议、`benchmarks/compare/README.md` peak guard 标题/时态、`docs/ws10-dual-ui-decision.md` follow-up 状态已同步；新增 `.github/ISSUE_TEMPLATE/bug_report.yml`、`feature_request.yml` 与 `.github/PULL_REQUEST_TEMPLATE.md`；GitHub open issues 与 open PR 均为 0。
- **仍保留的已知事项**：`benchmarks/perf-baseline.json` 仍是 CI 记录，不在开发机重录；D7 原生核心保持 NO-GO/观察点；WS6 接受部分达标；测试套件耗时暂缓；这些是 §16 的明确决策，不是遗漏。
