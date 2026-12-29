# GigaXML 全系统第一性原理审查

> 审查日期：2026-12-27
> 分支：`audit/first-principles`（基于 `feat/web-workbench`，`825852e`；`main` 为 `de1fe6c`）
> 约束：本次只新增 `docs/first-principles-audit.md` 与 `docs/audit/` 下的测量脚本/原始结果；**未修改** `src/`、`web/static/src/`、`tests/` 下的现有代码。
> 说明：仓库的 `.gitignore:60` 忽略了 `docs/`（`BENCHMARK-METHODOLOGY.md:7` 也明确记录了这一点）。本报告与测量脚本需要 `git add -f` 才能进入提交；是否调整 `.gitignore` 由主会话决定。
> 历史口径提示（2026-12-29）：本报告正文写于 D6 之前，其中“`docs/` 被 `.gitignore` 忽略、需要 `git add -f`”等表述是当时状态；D6（2026-12-27）已将 `docs/` 正式纳入跟踪，后续修正与状态回填见 `docs/gigaxml-improvement-plan.md` §15.2（以及 D6 决策）。相关分支（`audit/first-principles`、`feat/web-workbench`）已合并进 `main` 并清理，见计划 §16.1。

## 0. 结论摘要

1. **当前基线复核通过，但绝对数字与上一会话存在可解释的差异。** 本机 `s100.xml`（100.655 MiB，291,200 条）6 字段 CSV：解析 2.837s，解析+抽取 5.922s，完整写出 6.566s（44,351 rec/s，峰值 32.26 MiB，增量 4.91 MiB）；CLI 端到端 8.391s（34,704 rec/s，进程树峰值 39.18 MiB）。`s400.xml`（403.451 MiB，1,164,800 条）完整写出 30.463s（38,236 rec/s，峰值 32.30 MiB，增量 4.89 MiB），CLI 40.449s。内存有界性在 4 倍输入上保持平坦。
2. **原始全量吞吐的 100x 在当前硬件/依赖约束下不成立。** 单核有界路径的实测上限约为当前完整流水线的 1.2–1.3x（快速 `normalize_text` + 锚定 reader 原型：7.071s → 5.808s，-17.9%，输出哈希一致）；8–16 进程按记录边界分块 + 乐观直接抽取，含 CSV 写出的端到端在 `s100` 为 245,515 rec/s（7.1x CLI），在 `s400` 为 366,698 rec/s（12.7x CLI）；抽取-only 在 `s400` 16 进程为 510,981 rec/s（11.2x 同口径抽取阶段）。注意这些并行数字用的是直接抽取（保留原始文本，不做 `normalize_text`/`coerce_value`），其 CSV 与完整流水线 CSV 字节不同；完整字段层估算 6–8x。按上一会话 35,564 rec/s 基线，100x 目标为 3.56M rec/s（按本轮 CLI 34,704 rec/s 为 3.47M），距离实测最好结果仍有约 7–10x；即使 32 逻辑核按乐观单核 98k rec/s 完美线性外推也只有 3.15M rec/s，且 32 进程实测因启动/争用反而退化。**要接近原始 100x，必须引入编译型流式解析/抽取实现或改变依赖，这超出“不新增依赖”的前提。**
3. **100x 在“感知延迟/首次反馈”维度是可能的，但不是全量抽取。** `sample -n 20` 在 `s100` 为 0.379s、`s400` 为 0.660s；`inspect` 全量扫描为 9.197s / 33.145s（README 的 4.05 GiB 声明为 284.67s）。按线性外推，4 GiB 文件上“先看前 20 行”比“先全量 inspect”快约 **400–700x**（估算）；只扫描前 10 MiB 做候选发现约 1.05s（`s10` 实测），相对 4 GiB 全量 inspect 约 **240–280x**（估算）。代价是样本偏差、候选可能漏掉尾部结构、精确计数仍需全量扫描。
4. **最大的可删减工作不是解析器，而是桌面端重复全量扫描。** 在 `s100` 上，桌面端一次典型流程实测：执行面板 `_probe_total` 7.513s + Structure 分析 7.416s + 选中候选后的示例值链 8.028s + Fields 从候选重新生成（含 `--infer-types`）12.211s，合计 **35.168s**，其中包含 **4 次全量 inspect**；而 Web 端同一文档的 inspect 7.41s + sample 0.322s + extract 7.226s，没有重复全量扫描。桌面端消除 3 次重复扫描后，预计可把 35.2s 降到约 8s（估算，需实测验证），约 **4.4x** 的交互提升，且不增加依赖。
5. **Web 端架构明显优于桌面端的“每面板各自起子进程再全量扫描”模式，但存在两个治理缺口：** `tests/web` 的 47 个测试没有进入 `.github/workflows/test.yml` 的 pytest 路径（CI 只跑 unit/integration/golden/security/property），且 Web 的 `normalize_config`/`config_from_candidate` 与 CLI 的 `config.py`/`config_generator.py` 是两套实现；另外桌面端 `field_rows.py` 通过 `gigaxml.config` 间接加载了 `lxml`/`gigaxml.parser`，而 GUI 的 AST 守卫没有检查传递导入（Web 守卫检查了）。
6. **建议优先级：** P0 先做“文档纠错 + 快速 `normalize_text`/reader 微优化 + 桌面端去重复扫描 + 把 `tests/web` 纳入 CI”；P1 做“共享 parser-free 配置/报告模块 + `inspect --infer-types` 有界采样 + 可选采样 inspect + writer/CLI 微优化”；P2 再做“opt-in 并行分块抽取（默认仍单进程）+ 双端状态模型合并/是否保留双 UI 的产品决策”。原始 100x 的编译型路径单列为“依赖变更”决策，不在本轮默认路线图内。

---

## 1. 第一性原理定义与测量口径

### 1.1 被审查的“能力”是什么

GigaXML 的核心能力不是“能解析 XML”，而是：

> 在**内存有界**的前提下，把任意大型 XML 文档按配置转换为**类型正确、可恢复、可审计**的表格流；同时让用户在不知道 schema 的情况下，以可接受的交互延迟发现记录路径、生成配置、预览并启动运行。

据此拆成六项可测能力：

| 能力 | 定义 | 指标 | 本轮基线（`s100`，6 字段 CSV） |
|---|---|---|---|
| C1 全量抽取吞吐 | 解析 → 字段抽取 → 批量写出，端到端 | rec/s、MiB/s、秒 | 44,351 rec/s（进程内完整写出 6.566s）；CLI 34,704 rec/s（8.391s） |
| C2 延迟/首次反馈 | 启动、首批行、候选发现、预览 | 秒/毫秒 | `--version` 0.238s；`sample -n 20` 0.379s；`inspect` 9.197s |
| C3 内存有界性 | 峰值 RSS 与输入规模无关 | peak MiB、delta MiB | 32.26 MiB peak / 4.91 MiB delta（`s100`）；`s400` 32.30 / 4.89 |
| C4 交互效率 | 从打开到预览/运行所需的全量扫描次数与等待 | 秒、扫描次数、API ms | Web：inspect 7.41s + sample 0.322s；桌面：4 次全量扫描合计 35.168s |
| C5 正确性/可恢复性 | 行数、值、错误策略、checkpoint/resume、原子输出 | 输出哈希、测试通过数 | 291,200 行；输出哈希一致；非性能测试 2088 通过 + 2 个标签环境失败（补标签后通过）+ 1 skip |
| C6 可维护性/交付成本 | 代码量、重复实现、依赖、测试/CI 覆盖 | LOC、重复点、CI 路径 | 核心+inspection+CLI 约 8.3k 行；GUI 9.8k 行；Web 7.2k 行；2119 个测试收集 |

### 1.2 测量口径

- **机器**：Windows 11（`Windows-11-10.0.26300-SP0`），16 物理核 / 32 逻辑核，125.64 GB RAM。
- **运行时**：Python 3.12.10（项目要求 `>=3.11,<3.14`，`pyproject.toml:10`）；lxml 6.2.1；pyarrow 27.0.0；psutil 7.2.2；PySide6/pytest-qt 在项目 `.venv-revamp` 中可用。
- **数据**：`s10.xml` 10.027 MiB / 29,120 条；`s100.xml` 100.655 MiB / 291,200 条；`s400.xml` 403.451 MiB / 1,164,800 条；均由 `generate --seed 42` 生成，sha256 见 `docs/audit/data_manifest.json`（数据位于 `E:/Openoutland.com/_env/gigaxml-revamp/data/`，未提交到仓库）。
- **配置**：`docs/audit/configs/six_fields.yaml`（`id`、`type`、`name`、`category`、`price: float`、`manufacturer/name`）与 `one_field.yaml`（仅 `id`）。
- **峰值内存**：每个测量在**全新子进程**中运行，读取 `psutil.Process().memory_info().peak_wset`（Windows `PeakWorkingSetSize`）；`baseline_mb` 在所有 import 之后读取，`delta_mb = peak - baseline`。CLI 端到端另用 10ms 轮询进程树 RSS（包含 venv launcher 与真实解释器），因此 CLI 树峰值高于进程内 `peak_wset`，两者不混用。
- **时间**：`time.perf_counter()`；重复 2–3 次取中位数；文件在 OS 页缓存中（warm cache）；未做 CPU 绑核。cProfile 运行有剖析开销（14.543s vs 非剖析 6.6–7.0s），只用于相对热点排序。
- **标签约定**：
  - `[实测]`：本轮在本机直接运行得到，原始 JSON 在 `docs/audit/`。
  - `[复核]`：上一会话给出的基线，本轮重新测量或对比。
  - `[估算]`：由实测数据按比例/公式外推，未直接测量。
  - `[假设]`：尚未验证的设计判断或需要额外实验的路径。

### 1.3 基线复核与差异

| 指标 | 上一会话基线 `[复核]` | 本轮 `[实测]` | 说明 |
|---|---:|---:|---|
| `s100` 解析 | 2.934s | 2.837s（中位数；2.54/2.863/2.837） | 接近 |
| `s100` 解析+抽取 | 6.276s | 5.922s（6.093/5.903/5.922） | 本轮更快；配置/环境差异 |
| `s100` 完整写出 | 8.188s / 35,564 rec/s | 6.566s / 44,351 rec/s（6.497/6.566/6.992） | 本轮更快；上一会话“写出约 1.9s”与本轮 writer-only 0.608s/完整-抽取≈0.64s 不一致，需确认口径 |
| `s100` 峰值 / 增量 | 33.3 / 5.5 MiB | 32.26 / 4.91 MiB | 基线 27.8 vs 本轮 27.2 MiB；环境/import 差异 |
| `s100` CLI 端到端 | 8.188s | 8.391s（另测 7.89–8.15s） | 含启动、报告哈希、进程树采样 |
| `s400` 完整写出 | — | 30.463s / 38,236 rec/s；峰值 32.30 / 增量 4.89 MiB | 4 倍输入内存平坦 |
| `s400` CLI 端到端 | — | 40.449s / 28,797 rec/s；树峰值 38.48 MiB | 与 README 4GB 声明同向 |
| `inspect s100 --json` | 8.149s / 4.3 MB | 9.197s / **10,035 bytes** | **4.3 MB 无法复现**；本数据集仅 18 条路径、5 个候选 |
| `inspect s10` | 1.004s | 1.049s | 接近 |
| `--version` 启动 | 0.227s | 0.238s（0.245/0.231） | 接近 |
| lxml 全量 end 不清理 | 2.902s / 3.64M 事件 / 1290 MB | 2.171s / 3,639,194 事件 / 1291.64 MB | 时间更快，内存一致 |
| lxml tag-filtered + clear | 3.575s / 195 MB | 1.242s / 120.91 MB | 本轮更快/更低；lxml 版本或测量细节不同 |
| 乐观 tag-filtered 解析+直接抽取 | 4.381s / 66,464 rec/s | 2.958s / 98,459 rec/s（直接抽取）；3.171s / 91,834 rec/s（含 CSV） | 本轮更快；仍泄漏非记录兄弟节点 |
| 并行 8 进程（extract-only） | 0.778s / 374,217 rec/s | `s100` 1.025s / 284,208 rec/s；`s400` 2.634s / 442,267 rec/s | 本轮包含切块扫描 + 进程池启动；`s400` 摊薄启动后更高 |
| 并行 16 进程（extract-only） | 0.750s / 388,247 rec/s | `s100` 1.132s / 257,142 rec/s；`s400` 2.280s / 510,981 rec/s | 同上；16 进程在 `s400` 更优 |

**结论**：上一会话的基线方向与量级可复核；绝对数字受 lxml 版本、机器负载、测量口径（进程内 vs CLI、extract-only vs 完整写出、writer-only vs 完整流水线）影响。`inspect` 的 4.3 MB 输出与 `s100` 的 18 条路径/约 10 KB 明显矛盾，需主会话确认上一会话是否用了不同数据集或把其他输出计入了大小。

---

## 2. 证据

### 2.1 核心流水线：时间花在哪里

**代码路径**：

- `StreamingRecordReader.__iter__`（`src/gigaxml/parser/streaming.py:362-460`）用 `etree.iterparse(events=("start","end"))`，**故意不加 `tag=` 过滤**（`:412-423`），维护打开元素栈，在每个 `start` 调用 `_matches`（`:347-360`），在每个 `end` 调用 `_release`（`:322-345`）清理并删除前驱兄弟。这样做的原因是 `tag=` 过滤会漏掉非记录元素的 end 事件，导致兄弟子树常驻（模块 docstring `:6-23`；测试 `tests/performance/test_memory.py` 的 `test_non_record_subtrees_are_released`）。
- `extract_record`（`src/gigaxml/fields.py:326-381`）逐字段 `_descend`（`:417-437`），用 `_matches_for`（`:384-414`）按 `(node, tag)` 记忆化 `findall`；`normalize_text`（`:255-266`）对每个字段做 `"".join(elem.itertext()).split()`；`coerce_value`（`:269-323`）做类型转换。
- `consume_records`（`src/gigaxml/run.py:542-634`）逐记录调用 `extract_record` 并 `writer.write`；每 `check_every` 条记录检查一次进度（`:600`）。
- `CsvWriter._write_batch`（`src/gigaxml/writers.py:461-464`）对每行每字段调用 `_render`（`:466-478`）；`_check_batch`（`:395-411`）每行构造 `set(row)` 校验键；`_flush_batch`（`:380-393`）按 `batch_size=5000` 刷出。

**cProfile 热点**（`docs/audit/profile.json`，完整流水线 14.543s，含剖析开销）：

| 函数 | 调用次数 | tottime | 说明 |
|---|---:|---:|---|
| `streaming.py:362 __iter__` | 291,201 | 4.417s | 3.64M 个 start/end 事件的 Python 循环、栈操作、清理 |
| `fields.py:384 _matches_for` | 1,456,000 | 1.812s | 每字段每层 `findall` + dict 缓存查找 |
| `fields.py:326 extract_record` | 291,200 | 1.290s | 每记录建 dict、循环字段、调用 `_descend`/`normalize_text`/`coerce_value` |
| `fields.py:255 normalize_text` | 1,164,800 | 1.019s | 每个叶子字段 `itertext` + `join` + `split` |
| `writers.py:466 _render` | 1,747,200 | 0.606s | 每单元格 `isinstance` 分支 |
| `writers.py:462 <genexpr>` | 291,259 | 0.401s | 每行生成器构造 |
| `str.join` | 2,912,003 | 0.837s | 主要来自 `normalize_text` 与 CSV 渲染 |
| `_csv.writer.writerows` | 59 | 0.240s | 批量写 CSV |

**解读**：当前成本结构是“**Python 逐事件/逐记录/逐字段/逐单元格**”，不是 lxml 的 C 解析本身。`full_end_no_cleanup` 仅 2.171s 就遍历完 3.64M 事件（但内存 1.29 GB）；当前有界解析 2.4–2.8s 已接近有界单核下限。抽取与写出合计约 3.5–4.0s，其中 `normalize_text`、`_matches_for`、`_render` 是主要 Python 开销。

**基线表**（`docs/audit/baseline.json`、`baseline_s400.json`）：

| 阶段 | `s100` 中位数 | `s100` rec/s | `s100` peak / delta MiB | `s400` 单次 | `s400` rec/s | `s400` peak / delta MiB |
|---|---:|---:|---:|---:|---:|---:|
| 仅解析 | 2.837s | 102,627 | 29.47 / 2.12 | 11.004s | 105,851 | 29.36 / 2.02 |
| 解析+抽取 | 5.922s | 49,169 | 29.45 / 2.17 | 25.457s | 45,756 | 29.36 / 2.07 |
| 完整写出 CSV | 6.566s | 44,351 | 32.26 / 4.91 | 30.463s | 38,236 | 32.30 / 4.89 |
| CLI 端到端 | 8.391s | 34,704 | 39.18（树） | 40.449s | 28,797 | 38.48（树） |

> 注：`s100` 的“完整写出 - 解析+抽取”约 0.64s；本轮 writer-only 291,200 行 CSV 为 0.608s（`docs/audit/formats.json`），与 0.64s 一致。上一会话的“写出约 1.9s”与本轮 writer-only/完整-抽取均不一致，需确认其口径（可能包含抽取或不同 writer 配置）。

### 2.2 写出格式：CSV / JSONL / Parquet

`docs/audit/formats.json`（`s100`，6 字段，2 次中位数；writer-only 为 291,200 行一次性 `write_all`）：

| 格式 | 完整流水线 | rec/s | peak / delta MiB | 输出大小 | writer-only | rows/s | writer-only delta |
|---|---:|---:|---:|---:|---:|---:|---:|
| CSV | 7.023s | 41,469 | 32.16 / 4.84 | 18,928,233 B（18.05 MiB） | 0.608s | 478,819 | 1.16 MiB |
| JSONL | 6.889s | 42,277 | 32.25 / 4.93 | 40,768,191 B（38.88 MiB） | 0.769s | 378,613 | 0.79 MiB |
| Parquet | 6.367s | 45,748 | 48.08 / 20.80 | 5,023,301 B（4.79 MiB） | 0.583s | 499,595 | 15.32 MiB |

**解读**：

- 三种格式的完整流水线差异在 0.6s 内，主要受抽取/解析支配；writer-only 都在 0.6–0.8s，CSV 与 Parquet 接近，JSONL 最慢（每行 `json.dumps` + 重建有序 dict，`writers.py:488-496`）。
- JSONL 输出是 CSV 的 2.15x（字段名重复），Parquet 是 CSV 的 0.27x；Parquet 的峰值高 15.9 MiB、增量高 15.9 MiB，主要是 `import pyarrow` 与 Arrow 写侧工作区（README `:425-430` 也说明约 20 MB 是 pyarrow 固定成本；`tests/performance/test_writers_perf.py` 的 Parquet 绝对上限为 90 MiB）。
- 写出不是当前第一瓶颈；优化 writer 的收益上限约 0.2–0.4s（约 3–6%），低于消除重复扫描和 `normalize_text` 快路径。

### 2.3 inspect / sample / generate 扫描路径

**代码事实**：

- `inspect_document`（`src/gigaxml/inspection/scanner.py:258-437`）用 `iterparse(events=("start","end","start-ns"))` **完整遍历整个文档**（`:317-327`），对每个元素维护路径、子节点集合、shape、命名空间作用域，并在 `end` 时 `_release`（`:410`）。`collect_values` 开启时对每个叶子/属性调用 `normalize_text`（`:400-405`）。
- `inspect.py:1-5` 的模块 docstring 写的是“without reading it all”，`README.md:115` 写的是“`gigaxml inspect big.xml` — does not read the whole document”。**这两处与代码和实测矛盾**：`inspect` 必须走完整文档才能给出精确计数与完整路径表；`s100` 实测 9.197s，而 `sample -n 20` 仅 0.379s。
- `sample_records`（`src/gigaxml/sample.py:70-143`）复用 `StreamingRecordReader` + `consume_records(limit=...)`，只读前 N+1 条记录；`extract` 与 `sample` 共用 `run.consume_records`（`src/gigaxml/run.py:542`），这是正确的复用，不应拆成两套循环。
- `generate_config`（`src/gigaxml/inspection/config_generator.py:64-213`）只消费 `InspectionReport`，不重新读 XML；但 CLI 的 `inspect --generate-config`（`src/gigaxml/cli_pkg/inspect_cmd.py:16-44`）仍然先做一次完整 `inspect_document`，因为 CLI 没有现成 report。
- `--infer-types` 只影响 `collect_values`（`inspect_cmd.py:22`）；`InspectionReport.to_dict`（`src/gigaxml/inspection/models.py:183-226`）**没有输出 `value_samples`**，所以 `inspect --infer-types --json` 的输出与不带 `--infer-types` 完全相同（实测 stdout sha256 一致；原始 CRLF 10,035 bytes，LF 归一化 9,652 bytes），但耗时从 9.354s 增至 15.314s（+5.96s，+64%）。如果用户不带 `--generate-config`，这部分采样工作完全不可见。

**实测**（`docs/audit/inspect.json`、`inspect_s400.json`、`inspect_bytes.json`、`inspect_infer_types.json`）：

| 文档 | 大小 | 元素数 | 路径/候选 | `inspect --json` 中位数 | 峰值树 RSS | 输出字节（原始 CRLF） | `sample -n 20` 中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `s10` | 10.027 MiB | 363,768 | 18 / 5 | 1.049s | 30.46 MiB | 9,999 | 0.351s |
| `s100` | 100.655 MiB | 3,639,194 | 18 / 5 | 9.197s | 31.06 MiB | 10,035 | 0.379s |
| `s400` | 403.451 MiB | 14,558,756 | 18 / 5 | 33.145s | 31.17 MiB | 10,072 | 0.660s |

> 输出字节为 Windows 原始 CRLF 字节数；LF 归一化后分别为 9,616 / 9,652 / 9,689 bytes（`docs/audit/inspect_bytes.json`）。

- `inspect` 吞吐约 9.6–12.2 MiB/s，`s400` 相对 `s100` 约 3.6x 时间（4x 数据），峰值内存基本不变（31 MiB），符合有界设计。
- `sample` 基本不随文档大小增长（0.35–0.66s），主要成本是 CLI 启动（0.238s）与读取前 20 条记录。
- `inspect --infer-types` 在 `s100` 中位 15.314s（14.591/16.036），比普通 inspect 9.354s（9.385/9.322）慢 5.96s（+64%）；两者 stdout sha256 相同，`value_samples` 未进入 JSON（`docs/audit/inspect_infer_types.json`）。
- 上一会话的 `inspect s100 --json` 4.3 MB 输出无法复现；本数据集只有 18 条路径，JSON 约 10 KB（LF 归一化 9.6 KB）。若上一会话的 4.3 MB 来自另一个高基数路径数据集，需要单独复核。

### 2.4 lxml 上限实验：tag 过滤的诱惑与代价

`docs/audit/lxml_limits.json`（`s100`，全新子进程）：

| 实验 | 时间 | rec/s | 事件/记录 | peak / delta MiB | 输出 | 结论 |
|---|---:|---:|---:|---:|---:|---|
| `full_end_no_cleanup`：`events=("end",)` 不清理 | 2.171s | — | 3,639,194 事件 | 1291.64 / 1264.42 | — | lxml C 解析的“无内存约束”下限；内存随文档线性爆炸 |
| `tag_filtered_clear`：`tag="product"` + clear/unlink | 1.242s | 234,458 | 291,200 记录 | 120.91 / 93.90 | — | 快，但**非记录兄弟子树（orders）泄漏**；`s100` 已泄漏约 94 MiB |
| `tag_filtered_direct`：tag 过滤 + 直接字段读取 | 2.958s | 98,459 | 291,200 | 121.25 / 94.10 | — | 乐观抽取上限；仍泄漏 |
| `tag_filtered_direct_csv`：同上 + CSV | 3.171s | 91,834 | 291,200 | 120.96 / 93.84 | 18,957,180 B | 乐观直接抽取+CSV；仍泄漏 |
| `current_reader_direct`：当前有界 reader + 直接读取 | 5.433s | 53,595 | 291,200 | 29.43 / 2.26 | — | 有界；比完整 `extract_record` 快约 0.5s |
| `current_reader_direct_csv`：当前有界 reader + 直接读取 + CSV | 5.671s | 51,345 | 291,200 | 29.35 / 2.02 | 18,957,180 B | 有界；当前完整流水线约 6.6–7.0s |

**`s400` 的泄漏放大**（`docs/audit/lxml_limits_s400.json`，单次实验）：

| 实验 | 时间 | rec/s | peak / delta MiB | 输出 |
|---|---:|---:|---:|---:|
| `full_end_no_cleanup` | 13.055s | — | 5084.59 / 5057.32 | — |
| `tag_filtered_clear` | 6.231s | 186,950 | 401.62 / 374.41 | — |
| `tag_filtered_direct_csv` | 16.150s | 72,126 | 401.56 / 374.38 | 76,331,907 B |
| `current_reader_direct_csv` | 23.084s | 50,460 | 29.54 / 2.35 | 76,331,907 B |

> 单次实验，运行间有波动；本表采用保存的复测结果。`s400` 的 `full_end_no_cleanup` 峰值约 5085 MiB（约 4.97 GiB），说明无清理路径在 4 倍输入上内存线性增长。

**解读**：

- `tag=` 过滤把解析时间从 2.4–2.8s 降到 1.2s，但代价是 `orders` 子树常驻：`s100` 约 94 MiB，`s400` 约 374 MiB，随输入线性增长。这正是 `tests/performance/test_memory.py::test_non_record_subtrees_are_released` 要防的回归；**不能为了单核速度把当前无过滤 reader 换回 `tag=` 过滤**。
- 乐观直接抽取（不做通用 `normalize_text`/类型校验/多匹配报告）在 `s100` 上比当前完整流水线快约 2.1–2.2x，但它是“固定 schema 的手写脚本”上限，不是通用工具的可直接替换实现；而且仍泄漏内存。其 CSV 与完整流水线 CSV 字节不同（见 2.5），因为直接抽取保留原始文本（如 `price` 的 `5877.70`）。
- 当前有界 reader + 直接读取（5.433s）与完整 `extract_record`（5.922s）的差约 0.5s，说明字段抽取层还有约 0.5s 的 Python 开销；`normalize_text` 快路径可拿回其中约 1.2s（见 2.6）。

### 2.5 并行分块：10x 量级可达，但边界条件很硬

**实验方法**（`docs/audit/measure_limits.py`）：

- 按 `    <product ` / `    </product>\n` 的记录边界切块；每个 worker 用 `ChunkReader` 以**有界流式**方式读取自己的字节区间，外包 `<root>...</root>`，用 `iterparse(events=("end",), tag="product")` + 直接字段读取 + CSV 写临时 part；父进程写 header 后按顺序拼接 part。
- 切块扫描本身计入 `total_seconds`（`split_seconds` 单列）；进程池用 `multiprocessing.get_context("spawn")`（Windows 语义）；父进程 20ms 轮询进程树 RSS。
- 正确性：合并 CSV 的 sha256 与顺序直接抽取 CSV 的 sha256 对比；`s100` 为 `e3ae6e39...`，`s400` 为 `94036d6f...`，**完全一致**；行数分别为 291,200 / 1,164,800。**注意：顺序直接抽取 CSV 与完整流水线 CSV 字节不同**（`s100` 18,957,180 vs 18,928,233 B；`s400` 76,331,907 vs 76,215,553 B），因为直接抽取保留原始文本（如 `price` 的 `5877.70`）而不做 `normalize_text`/`coerce_value`；因此并行实验的 7.1x/12.7x 是乐观上限，不是完整字段层的等价替换。

**`s100` 结果**（`docs/audit/parallel.json`）：

| workers | extract 总时间 | extract rec/s | extract 树峰值 MiB | write 总时间 | write rec/s | write 树峰值 MiB | worker peak 合计（extract / write）MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3.475s | 83,792 | 74.96 | 3.881s | 75,036 | 74.68 | 27.85 / 27.88 |
| 2 | 1.989s | 146,369 | 102.28 | 2.147s | 135,662 | 102.31 | 55.40 / 55.44 |
| 4 | 1.355s | 214,895 | 157.27 | 1.541s | 189,016 | 157.93 | 110.27 / 110.74 |
| 8 | **1.025s** | **284,208** | 268.44 | **1.186s** | **245,515** | 268.80 | 221.45 / 221.76 |
| 16 | 1.132s | 257,142 | 489.69 | 1.303s | 223,552 | 491.21 | 442.98 / 444.49 |
| 32 | 1.450s | 200,832 | 840.05 | 1.814s | 160,510 | 846.52 | 884.76 / 887.63 |

**`s400` 结果**（`docs/audit/parallel_s400.json`）：

| workers | extract 总时间 | extract rec/s | extract 树峰值 MiB | write 总时间 | write rec/s | write 树峰值 MiB | worker peak 合计（extract / write）MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 4.289s | 271,597 | 224.76 | 4.457s | 261,315 | 224.55 | 110.79 / 110.55 |
| 8 | 2.634s | 442,267 | 335.54 | 3.213s | 362,584 | 335.82 | 221.63 / 221.95 |
| 16 | **2.280s** | **510,981** | 556.78 | **3.176s** | **366,698** | 558.35 | 443.08 / 444.34 |

**对比**：

- `s100`：8 进程 write 245,515 rec/s 相对 CLI 34,704 rec/s 为 **7.1x**；相对本轮完整流水线写出 44,351 rec/s 为 **5.5x**（直接抽取 vs 完整流水线，输出字节不同）；extract-only 284,208 相对解析+抽取 49,169 为 **5.8x**（直接抽取 vs 完整字段层）。
- `s400`：16 进程 write 366,698 rec/s 相对 CLI 28,797 rec/s 为 **12.7x**；相对完整流水线写出 38,236 rec/s 为 **9.6x**（同上，字节不同）；extract-only 510,981 相对解析+抽取 45,756 为 **11.2x**（直接抽取 vs 完整字段层）。8 进程 write 362,584 与 16 进程几乎持平，说明 8–16 是这台 16 物理核机器的甜点。
- 32 进程在 `s100` 明显退化（200,832 rec/s），extract 树峰值 840 MiB / write 847 MiB；继续加进程没有收益。
- **内存**：每个 worker 约 27–28 MiB peak；父进程树峰值 ≈ worker 数 × 28 MiB + 父进程/共享开销。它**不随输入大小增长**（`s100` 8 workers 268–269 MiB，`s400` 8 workers 336 MiB；worker peak 合计几乎相同），但它是当前 32 MiB 承诺的 8–17 倍。若“不增加资源”包括峰值内存/CPU 占用，则并行方案必须排除或严格 opt-in。
- **串行开销**：`s400` 16 workers extract-only 的 `pool_seconds=1.721s`，`total=2.280s`；切块扫描 0.551s + 合并/启动约 0.56s。write_16 的 `split_seconds=0.694s`、`pool_seconds=2.270s`、`total=3.176s`。切块扫描是 Python 正则扫 403 MiB，约 0.6s；在更大文件上线性增长，会限制 Amdahl 上限。
- **正确性边界**：本实验的切块器是 fixture-specific 的（只认 `    <product ` 行首）；通用 XML 需要处理：
  - 命名空间声明在祖先上（`<root xmlns=...>` 被切掉后，子块里的 `product` 不再匹配 `{uri}product`）；
  - DTD/实体声明、XML declaration、编码、CDATA、注释、PI；
  - 记录边界不在行首、嵌套同名记录、混合内容；
  - 记录内跨块、记录顺序、quarantine 的全局 index、checkpoint/resume 的 part 语义、原子输出；
  - gzip/流式 stdin（无法随机切块）。
  因此并行分块只能作为**已知形状/可选路径**，不能直接替换默认 reader。

### 2.6 单核优化原型：约 18% 收益，不是数量级

`docs/audit/measure_optimized.py` 在不改产品代码的前提下做两个局部原型：

1. `FastAnchoredReader`：对锚定路径用深度计数 + mismatch-depth，替代每个 `start` 的 `_matches` 调用与标签栈；保持相同的 `_release` 清理。
2. `fast_normalize_text`：当 `len(elem) == 0` 时直接 `" ".join((elem.text or "").split())`，有子元素时回退到原 `itertext` 规则。

**结果**（`s100`，3 次中位数；输出 sha256 全部为 `7a7e080d...`，与基线一致）：

| 模式 | 完整写出中位数 | 相对基线 | 备注 |
|---|---:|---:|---|
| baseline | 7.071s（7.244/6.895/7.071） | — | 输出哈希 `7a7e080d...` |
| reader 原型 | 6.601s（6.743/6.460） | -6.6% | 仅 reader 匹配优化 |
| normalize 原型 | 5.819s（5.886/5.752） | -17.7% | 仅叶子快路径 |
| both | 5.808s（5.828/5.540/5.808） | **-17.9%** | 输出哈希一致；峰值 32.1–32.4 MiB |
| parse-only baseline | 2.489s | — | — |
| parse-only both | 2.332s | -6.3% | — |

**解读**：`normalize_text` 叶子快路径是单核最大的一笔可拿收益（约 1.2s），reader 匹配优化在 normalize 已优化后几乎不再叠加（因为瓶颈转移）。两者都不改变输出字节、内存或 API；但必须用混合内容/CDATA/空白/嵌套字段测试锁住语义。单核继续深挖（`_matches_for`/`_descend`/`_render`/`_check_batch`）预计还能拿 0.3–0.6s，但不会改变数量级。

### 2.7 交互层：Web 与桌面

**Web 端**（`docs/audit/ui.json`，真实 `Workbench` + loopback HTTP + 真实 CLI 子进程，`s100`，2 次）：

| 操作 | 延迟 | 说明 |
|---|---:|---|
| `GET /api/state` | 0.018s | 空状态；读取 settings/recent/configs/history |
| `POST /api/open` | 0.0027s | 只 stat，不读 XML |
| `POST /api/inspect` 启动 | 0.008–0.012s | 立即返回 job_id |
| inspect job 完成 | 7.286 / 7.534s（中位 7.41s） | 真实 `inspect --json` 子进程 |
| `POST /api/sample`（20 行） | 0.322s | 真实 `sample` 子进程 + 读回 CSV |
| `POST /api/configs/generate` | 0.0018s | 从已持有的 report candidate 生成，**不重新扫描** |
| `POST /api/extract` 启动 | 0.008–0.009s | 立即返回 job_id |
| extract job 完成 | 7.156 / 7.297s（中位 7.226s） | 291,200 行，输出 18,928,233 B |
| job 轮询中位 | 1.7–1.8ms | SSE 之外的状态查询 |

Web 端的关键优点是**状态共享**：`store.tsx` 持有 `doc`/`report`/`draft`/`preview`/`job`；`StructurePage.tsx:67-72` 只在没有当前文档 report 时自动 inspect；`PreviewPage.tsx:40-53` 只在配置/limit 变化时自动 sample；`generateFromCandidate` 用已持有的 report（`store.tsx:466-479`），服务端 `config_from_candidate`（`web/workspace.py:279-332`）不读 XML。`tests/web/test_web_no_parsing.py:42-50` 用 AST 禁止 Web 包直接/传递导入 parser（包括 `gigaxml.config`，`:21`）。

**桌面端**（`docs/audit/desktop.json`，Qt offscreen，真实面板 + 真实 CLI 子进程，`s100`）：

| 步骤 | 实测 | 触发的全量扫描 | 代码位置 |
|---|---:|---|---|
| Execution `_probe_total`（选源文件后求总数） | 7.513s | `inspect <source> --json` | `gui/panels/execution.py:404-432`（`choose_source` 在 `:380-386` 调用） |
| Structure `analyze` | 7.416s | `inspect <source> --json` | `gui/panels/structure.py:285-306` |
| Structure 选中候选后的示例值链 | 8.028s | `inspect --generate-config` + `sample -n 1` | `structure.py:586-626`（选中即触发，`:544-558`） |
| Fields 从候选重新生成（`--infer-types`） | 12.211s | `inspect --generate-config --infer-types` | `gui/panels/fields.py:317-360` |
| **合计** | **35.168s** | **4 次全量 inspect** | — |

此外：

- `MainWindow._on_document_changed`（`gui/main_window.py:439-445`）只把文档传给 Structure/Preview/Fields，**没有传给 Execution**；`_on_fields_changed`（`:469-476`）只把配置传给 Preview，没有传给 Execution。桌面端 Execute 页需要用户重新填 source/config/output（测试 `tests/integration/test_gui_eight_steps.py:384-389` 也是手动设置），而 Web 端共享 `doc`/`draft`。
- 8 个页签（`gui/main_window.py:172-182`）被 `tests/integration/test_gui_window.py:110-125` 精确断言；合并页签会破坏现有测试/UX 契约，不建议在没有产品决策时直接做。
- 桌面端 `field_rows.py:34` 导入 `gigaxml.config`，而 `config.py:48` 导入 `gigaxml.parser.streaming`；实测 `import gigaxml.gui.field_rows` 与 `import gigaxml.gui.main_window` 后 `lxml`/`gigaxml.parser.streaming` 已在 `sys.modules`。GUI 的 AST 守卫（`tests/integration/test_gui_no_parsing.py:52-58`）只禁直接导入，且 `:342` 明确允许 `gigaxml.config`；Web 守卫（`tests/web/test_web_no_parsing.py:21`）则把 `gigaxml.config` 列为传递 parser 模块。**“界面进程不加载 parser”在桌面端并不严格成立**（虽然它不解析文档）。
- 双端代码量：GUI 约 9,817 行 Python，Web 约 2,101 行 Python + 5,110 行 TS/TSX/CSS；两者共享 `CliProcess`、`sampling`、`job_history`、`settings` 等 Qt-free 模块（Web 复用 GUI 是正确方向），但工作流状态、配置校验/生成、报告模型仍有重复。

### 2.8 测试、基准与 CI

- **测试收集**：`pytest --collect-only -q` 共 **2,119** 个测试：unit 735、integration 1,147、golden 15、security 99、property 48、web 47、performance 28。
- **本轮全量非性能测试**（`tests/unit tests/integration tests/golden tests/security tests/property tests/web`，`QT_QPA_PLATFORM=offscreen`）：**2,088 passed, 2 failed, 1 skipped, 6 warnings in 364.04s**。两个失败均在 `tests/integration/test_benchmark_provenance.py`，原因是当前 worktree 只 fetch 了 `v2.0.0*` 标签，缺少 `v0.9.0`/`v1.0.0`/`v1.1.0`/`v1.2.0`/`v1.2.1`；执行 `git fetch origin --tags` 后单独重跑这两个测试 **2 passed**。1 个 skip 是 `tests/unit/test_version.py:137`（HEAD 不是 release tag）。因此代码本身未发现与本次文档变更相关的失败；完整日志见 `docs/audit/pytest.log`。
- **CI 路径**：`.github/workflows/test.yml:140` 的覆盖率命令只跑 `tests/unit tests/integration tests/golden tests/security tests/property`，**没有 `tests/web`**；`:231`、`:293` 的平台矩阵同样没有。`tools/ci_selfcheck.py:207-211` 的测试目录清单也没有 `tests/web`。Web 分支新增了 47 个测试和约 2.1k 行 Python，但 CI 不会运行它们；`--cov=src/gigaxml --cov-fail-under=95` 还可能因 Web 模块未被测试覆盖而承压。这是 Web 分支合并前必须补的治理项。
- **性能测试**：`tests/performance/` 的 28 个测试标记为 `performance`，CI 明确排除（`README.md:506-507`；`pyproject.toml` marker）。CI 唯一的性能信号是 `performance-baseline` job（`.github/workflows/test.yml:538`），用 `benchmarks/perf_baseline.py`：吞吐至少为记录参考的 **60%**（`perf_baseline.py:103`），峰值 RSS 不超过 **60 MiB**（`:109`），另有 1,000 rec/s 下限（`:114`）。
- **测试基线为何不能破**：现有测试不仅覆盖功能，还编码了关键契约：`tests/performance/test_memory.py` 的反向测试（不清理必须爆内存）、`test_non_record_subtrees_are_released`（tag 过滤泄漏）、`tests/integration/test_gui_no_parsing.py`/`tests/web/test_web_no_parsing.py`（界面不解析）、`tests/integration/test_gui_window.py`（8 页签顺序）、`tests/integration/test_gui_eight_steps.py`（八步全流程）、`tests/integration/test_atomic_output.py`/`test_checkpoint_*`（原子输出与恢复）、`tests/security/*`（XXE/XSD 边界）。任何优化都必须保持这些契约，不能通过删/弱化测试来“通过”。
- **文档/基准声明**：README 的 4.05 GiB / 11,915,264 条 / 33.7 MiB / 5.1 MiB / 1.5x 声明（`README.md:8-12,60-67,281-286,328-334`）本轮未重跑 4 GiB，但 `s400` 的 32.30 MiB peak / 4.89 MiB delta 与“内存平坦”一致；`inspect` 的“不读整个文档”声明（`README.md:115`）与代码/实测矛盾；README 的 1 GB 上 `inspect` 比 `extract` 慢 2.2x 声明（`README.md:431`）本轮未重跑 1 GB；在 `s400`（403 MB）上 inspect 33.145s vs CLI extract 40.449s，inspect 反而更快，说明该比值依赖数据/口径，不能当作固定 2.2x。

---

## 3. 真正的性能极限

### 3.1 下界与上限

| 路径 | 实测/估算 | 吞吐/延迟 | 内存 | 是否满足约束 | 证据等级 |
|---|---|---|---:|---|---|
| 当前有界单进程（完整 6 字段 CSV） | 6.566s 进程内 / 8.391s CLI | 44,351 / 34,704 rec/s | 32.26 MiB peak / 4.91 delta | 是（基线） | 实测 |
| 单核快路径（normalize + reader 原型） | 5.808s | 50,141 rec/s（+13%） | 32.1–32.4 MiB | 是（需测试锁语义） | 实测 |
| 单核有界直接抽取 + CSV（不做通用字段层） | 5.671s | 51,345 rec/s | 29.35 MiB | 是，但只适用于固定 schema | 实测 |
| 乐观 tag-filtered 直接抽取 + CSV | 3.171s | 91,834 rec/s | 120.96 MiB（泄漏，随输入线性） | **否**（违反内存有界） | 实测 |
| 并行 8 进程（`s100`，直接抽取 + CSV） | 1.186s | 245,515 rec/s（7.1x CLI） | 268.8 MiB 树峰值（write） | 仅 opt-in；内存/CPU 增加 | 实测 |
| 并行 16 进程（`s400`，直接抽取 + CSV） | 3.176s | 366,698 rec/s（12.7x CLI） | 558.35 MiB 树峰值（write） | 仅 opt-in；内存/CPU 增加 | 实测 |
| 并行 16 进程（`s400`，extract-only） | 2.280s | 510,981 rec/s（11.2x 抽取阶段） | 556.78 MiB 树峰值 | 仅 opt-in | 实测 |
| 并行 + 当前完整 `extract_record`/校验 | 估算 3.8–4.8s（`s400`） | 估算 240k–310k rec/s（6–8x） | 557–558 MiB+ | 仅 opt-in | 估算 |
| 编译型流式解析/抽取（Rust/C/Go 扩展） | 未测 | 假设可接近/超过 100x | 取决于实现 | **否**（新增依赖/构建链） | 假设 |

**下界论证**：

- 全量抽取必须至少读一遍 100.655 MiB；lxml 无内存约束的全量 end 遍历 2.171s，有界解析 2.4–2.8s，这是单核解析下界附近。即使抽取/写出为零，100x 目标（约 0.07–0.08s）也低于单核解析下界约 30 倍；必须靠多核 + 更快的解析器。
- 16 物理核上，8–16 进程已接近并行甜点；32 进程因启动、内存带宽、调度争用退化。`s400` 16 进程 extract-only 511k rec/s 是实测最好吞吐；100x 目标 3.56M rec/s（按本轮 CLI 为 3.47M）仍需约 7x。
- 串行部分（切块扫描 0.55–0.69s、合并、进程启动、CLI 启动、源哈希）在 `s400` 16 进程 extract-only 总时间 2.28s 中占约 1.1s；Amdahl 上限明显低于线性 16x。
- 内存已经接近下限：CSV 增量约 5 MiB；Parquet 增量约 21 MiB（pyarrow 固定成本）；并行按 worker 数线性增长（约 28 MiB/worker）。100x 吞吐若用 100 个 worker，需要约 2.8 GiB 和 100 个进程，在 32 逻辑核上不可行。

### 3.2 100x 是否可能：分维度回答

| 维度 | 当前 | 可达上限（本轮证据） | 倍数 | 代价/边界 | 结论 |
|---|---:|---:|---:|---|---|
| 原始全量抽取吞吐 | 34.7k rec/s CLI / 44.4k 进程内 | 实测 367k rec/s 直接抽取+CSV 写出（`s400` 16 进程，乐观上限）；估算 240–310k 用完整字段层 | 7–13x（乐观）；6–8x（估算完整层） | 8–16 进程、558 MiB 树峰值、通用切块正确性、串行切块/合并 | **100x 不成立** |
| 单核有界吞吐 | 44.4k rec/s | 50.1k rec/s（原型） | 1.13x | 局部快路径；需测试锁语义 | 不是数量级 |
| 首次预览/首批行延迟 | `inspect` 9.197s（`s100`）/33.145s（`s400`）；`sample` 0.379/0.660s | 4 GiB 上 `sample` 约 0.4–0.7s（估算） vs README inspect 284.67s | **约 400–700x**（估算） | 只读前 N 条；样本有偏；不能替代全量计数 | **100x 成立（感知延迟维度）** |
| 候选发现延迟 | `inspect` 全量 9.197s（`s100`）/33.145s（`s400`） | 扫描前 10 MiB 约 1.05s（`s10` 实测）；4 GiB 全量 inspect 284.67s | **约 240–280x**（估算） | 候选可能漏掉尾部/头部结构；精确计数仍需全量 | **100x 成立（交互发现维度，需标注“初步”）** |
| 重复相同 inspect | 9.197s（`s100`） | 缓存命中约 ms 级（估算） | >1000x | 仅重复同一文件；需 path+size+mtime+sha256 失效；缓存存储/一致性 | 窄场景成立，非通用能力 |
| 极小文件 CLI 启动 | 0.238s（`--version`） | 进程内调用约 ms 级 | 约 100x+ | 仅启动主导的小文件；不是大文件吞吐 | 边缘维度 |
| 内存 | 32 MiB peak / 5 MiB delta | 已接近下限 | — | 并行会提高；无 100x 空间 | 不适用 |
| 可维护性/交付 | 双 UI 约 17k 行；重复校验/扫描 | 共享状态/模块可减少重复；是否保留双 UI 需产品决策 | 非性能倍数 | 重构风险、测试契约 | 不是 100x 性能问题 |

**结论**：

- **原始全量吞吐 100x：不可能**在当前“不新增依赖/硬件”的约束下实现；实测上限约 7–13x（乐观直接抽取；相对 CLI 7.1–12.7x，相对完整流水线 5.5–9.6x）或 6–8x（估算完整字段层）。唯一可能接近原始 100x 的路径是编译型流式解析/抽取（Rust/C/Go 扩展或外部二进制），这属于依赖/构建链变更，必须单独决策，不能混入本轮“无新增依赖”方案。
- **感知延迟 100x：可能**，但只在“先看前 N 行/先发现候选”的维度，且必须明确标注样本偏差与“精确计数仍需全量扫描”。这不是把全量抽取加速 100x，而是改变用户先看到什么。
- **重复扫描消除：约 4x**（桌面 4 次全量 inspect → 1 次），不是 100x；但它是当前最高性价比的交互改进。
- **缓存：窄场景 >1000x**，但只对重复相同 inspect 有效，不能作为通用能力宣传。

### 3.3 不同架构路径对比

| 路径 | 吞吐 | 内存 | 正确性/稳定性风险 | 新增依赖 | 适用场景 |
|---|---|---|---|---|---|
| 当前单进程有界 | 基线 | 32 MiB | 低（现有测试） | 无 | 默认；所有文档 |
| 单核快路径（normalize/reader） | +13–18% | 不变 | 低–中（语义测试） | 无 | 默认；P0/P1 |
| 桌面去重复扫描 | 不改变抽取吞吐；交互 35.2s → 约 8s（估算） | 不变 | 中（配置一致性/无 parser 守卫） | 无 | 桌面端；P0/P1 |
| 采样 inspect / 采样候选 | 候选发现约 1s vs 全量 9–33s | 不变 | 中（偏差/漏检；需标注初步） | 无 | 大文件首次交互；P1 |
| opt-in 并行分块 | 6–13x（乐观/完整层估算） | 8–16 workers 约 269–558 MiB | 高（通用切块、顺序、错误/恢复） | 无（stdlib） | 已知形状大文件；P2 |
| 编译型解析/抽取 | 假设可接近/超过 100x | 取决于实现 | 高（构建/安全/打包） | **有** | 仅作为依赖变更决策；不在本轮 |
| 双 UI 合并/共享模型 | 不直接提升抽取 | 可能降低 GUI 进程内存（若去掉 lxml 传递导入） | 中–高（产品/测试） | 无 | 维护性；P2/产品决策 |

---

## 4. 收益评估与候选方案排序

### 4.1 排序总表

排序原则：先看**收益/成本/风险**，再看是否新增资源；`收益` 尽量量化；`成本` 用 S/M/L；`风险` 指正确性/稳定性/维护性；`新增资源` 指依赖、硬件或显著 CPU/内存。

| # | 方案 | 收益（量化） | 成本 | 风险 | 新增资源 | 对正确性/稳定性/可维护性的影响 | 证据等级 | 阶段 |
|---:|---|---|---|---|---|---|---|---|
| 1 | 快速 `normalize_text` 叶子路径 + 锚定 reader 匹配 | 完整写出 7.071s → 5.808s（**-17.9%**）；输出哈希一致；内存不变 | S | 低–中 | 无 | 局部改动；需锁混合内容/CDATA/空白/命名空间语义；提升可维护性（更少 `itertext`/tuple） | 实测 | P0 |
| 2 | 桌面端消除重复全量扫描（report 共享、候选直接生成配置、总数用 report） | 桌面流程 35.168s → 约 8s（**约 4.4x**，估算）；少 3 次全量 inspect | M | 中 | 无 | 去掉重复工作；需保证配置与 CLI 完全一致、GUI 不加载 parser；提升可维护性 | 实测（35.168s）+ 估算（8s） | P0/P1 |
| 3 | 把 `tests/web` 纳入 CI 与 `ci_selfcheck` | 47 个 Web 测试从“本地才有”变为 CI 门禁；防止 Web 回归/覆盖率漏洞 | S | 低 | 无 | 提升稳定性/可维护性；可能暴露当前覆盖率不足 | 实测（CI 路径缺失） | P0 |
| 4 | 文档纠错（README `inspect` 声明、4.3MB 差异、docs/ 忽略说明） | 消除错误声明；避免用户/审查者误判 | S | 低 | 无 | 提升可信度；不改变代码 | 实测 | P0 |
| 5 | 共享 parser-free 配置/报告模块（校验、candidate→config、report 模型） | 去掉 Web/CLI 两套校验/生成规则（约 80–150 行重复）；桌面可复用；GUI 不再传递加载 lxml | M | 中 | 无 | 减少漂移；需保持 Web AST 守卫、CLI 错误消息、配置顺序/默认值一致 | 代码证据 + 实测传递导入 | P1 |
| 6 | `inspect --infer-types` 有界采样（只采样前 N 条/每 K 条） | `s100` 15.314s → 约 9.4–10.1s（**-34% 到 -39%**，估算）；仍保留 32 值/槽上限 | S–M | 中 | 无 | 类型推断样本更少，需标注/测试；减少全量 `normalize_text` 调用 | 实测（15.314 vs 9.354）+ 估算 | P1 |
| 7 | 可选采样 inspect（`--sample-bytes/--sample-records`）用于候选发现 | 4 GiB 候选发现约 1s vs 284.67s（**约 240–280x**，估算）；`s10` 1.049s 实测 | M | 中 | 无 | 结果标注“初步”；可能漏尾部结构；精确计数仍走全量；不改变默认 inspect | 实测 `s10` + 估算 4 GiB | P1 |
| 8 | Writer/CLI 微优化（JSONL encoder 复用、CSV renderer、`_check_batch`、lazy import） | writer-only 0.6–0.8s 中可省约 0.2–0.4s（**3–6%** 完整流水线，估算）；`--version`/sample 启动可省约 0.1s | S | 低 | 无 | 必须保持输出字节/退出码/CLI surface；低风险 | 实测 writer-only + 估算 | P1 |
| 9 | inspect 报告缓存（path+size+mtime+sha256） | 重复相同 inspect 9.197s → ms 级（**>1000x**，窄场景） | M | 中 | 磁盘缓存 | 失效逻辑/并发/隐私；只对重复 inspect 有效；不能替代全量 | 估算/假设 | P2 |
| 10 | opt-in 并行分块抽取（`--workers N`，默认 1） | `s400` 16 进程直接抽取+CSV 写出 366,698 rec/s（**12.7x CLI**）；`s100` 8 进程 245,515 rec/s（7.1x CLI）；完整字段层估算 6–8x | L | 高 | 无依赖，但 CPU/内存增加（8–16 workers 约 269–558 MiB） | 通用切块正确性、顺序、quarantine index、checkpoint/resume、原子输出；必须 opt-in + 大量测试；维护成本高 | 实测（乐观直接抽取）+ 估算（完整层） | P2 |
| 11 | 双端共享工作台模型 / 是否保留双 UI | 共享状态/校验/报告模型；若退役桌面端可减约 9.8k 行 + PySide6 640 MiB 安装 | L | 高 | 无（若保留双端）；退役桌面端减少依赖 | 产品/UX 决策；8 页签测试/桌面打包/用户习惯；维护性收益大但风险高 | 代码证据 | P2/产品决策 |
| 12 | 编译型流式解析/抽取（Rust/C/Go 扩展） | 假设可接近/超过 100x 原始吞吐 | XL | 高 | **新增依赖/构建链** | 违反本轮“不新增依赖”；安全/打包/跨平台成本高 | 假设 | 不在本轮；单独决策 |

### 4.2 可删减或合并的工作（重点）

| 现有工作 | 位置 | 为什么可以删/并 | 量化影响 | 风险/注意 |
|---|---|---|---|---|
| 桌面 Execution `_probe_total` 全量 inspect | `gui/panels/execution.py:404-432` | 只为进度条分母；Structure 已有 report/candidate count，或进度条可无分母 | 每次选源文件省 7.4s（`s100`）/33.1s（`s400`） | 需把 report 传给 Execution；无 report 时保持 indeterminate；不要猜分母 |
| 桌面 Structure 选中候选即 `inspect --generate-config` | `gui/panels/structure.py:586-626` | 候选对象已含 `attribute_names`/`child_tags`/`namespaces`；配置生成是纯函数 | 每次点候选省约 7.4s（`s100`）；示例值只需 `sample -n 1`（约 0.4s） | 配置生成规则必须与 CLI 完全一致；共享纯函数；保留 sample 子进程 |
| 桌面 Fields “From candidate” 全量 inspect | `gui/panels/fields.py:317-360` | 同上；`--infer-types` 还触发全量值采样 | 省约 7.4–12.2s/次（`s100`） | 类型推断可改为对候选样本做有界推断，或保留 `--infer-types` 但只采样前 N 条 |
| 桌面 Execute 页手动重填 source/config | `gui/main_window.py:439-476` | Document/Fields 已有状态；Web 已共享 | 省用户操作；减少错配 | 需保证用户显式覆盖仍生效；测试需更新/新增 |
| Web `normalize_config` 与 CLI `config.py` 重复 | `web/workspace.py:169-250` vs `config.py` | 规则重复；Web 因不能导入 parser 才复制 | 约 80 行重复；漂移风险 | 拆出 parser-free `config_shape`；Web AST 守卫仍须通过；错误消息/顺序一致 |
| Web `config_from_candidate` 与 CLI `generate_config` 重复 | `web/workspace.py:279-332` vs `inspection/config_generator.py:64-213` | 同一 candidate→config 规则；桌面也在调用 CLI 重扫 | 约 55 行重复 + 桌面全量扫描 | 共享纯函数；保留 CLI 注释/警告/字段命名规则 |
| `inspect --infer-types` 全量值采样 | `inspection/scanner.py:400-405` | 只需有界样本；当前对每个叶子/属性 `normalize_text`，且 JSON 不输出 `value_samples` | `s100` +5.96s（+64%）；`s400` 更大 | 采样偏差；需在生成配置注释中说明；保持 `decimal` 不推断 |
| `inspect --generate-config` 在已有 report 时重扫 | `cli_pkg/inspect_cmd.py:16-44` | 库调用者可传 report；CLI 可加 `--from-report` 或接受 JSON report | 省一次全量扫描 | 新 CLI 选项需测试/文档；默认行为不变 |
| 桌面 GUI 通过 `config.py` 传递加载 lxml | `gui/field_rows.py:34` → `config.py:48` | 只为配置校验/路径解析；可拆 parser-free 模块 | 降低 GUI 进程内存/启动；让“无 parser”守卫真正成立 | 需保持 `parse_config` 行为；Web 已证明可拆 |
| 8 页签合并 | `gui/main_window.py:172-182` | 可减少导航，但测试精确断言 8 页签 | 不直接提升性能 | **不建议**在没有产品决策时改；优先共享状态/去重扫描 |
| 双 UI 完全合并/退役桌面端 | `src/gigaxml/gui/` + `web/static/src/` | 约 17k 行双实现；PySide6 640 MiB 安装 | 维护性大；性能不直接提升 | 产品/打包/用户习惯风险；P2 决策 |
| `checkpoint --resume` 快速跳过 | `cli_pkg/extract_cmd.py:218-222` | 不能简单删：XML 不能随机 seek；当前 `s100` 从 100k 恢复 8.189s，与全量 8.1–8.4s 接近 | 34% 进度时几乎不省时间；接近末尾才明显 | 保留；若要优化需索引/字节偏移，风险高；并行分块可天然按块恢复（P2） |
| Batch 并行化 | `gui/panels/batch.py:192-229` | 当前顺序一文件一进程，内存有界 | 并行会乘以内存/CPU；收益不确定 | 不建议默认并行；保持顺序 |

### 4.3 重点方案展开

#### A. 快速 `normalize_text` + 锚定 reader 匹配（P0）

- **做法**：`normalize_text` 对 `len(elem)==0` 走 `elem.text` 快路径；有子元素回退原 `itertext`。reader 对 `anchored=True` 用深度计数 + mismatch-depth，避免每 start 调用 `_matches`/构造 tuple；`any-ancestor` 保持栈比较。
- **收益**：实测完整写出 -17.9%（7.071→5.808s），输出哈希一致；parse-only -6.3%。
- **风险**：混合内容/CDATA/注释/空白/嵌套字段语义；`any-ancestor` 与命名空间路径；需保留 `RecordPathError` 零匹配行为。
- **验证**：`tests/unit/test_fields.py`、`tests/integration/test_extraction.py`、`test_streaming.py`、`test_namespace.py`、`test_record_path_chain.py`、`test_element_lifecycle.py`、`tests/property/*`；新增混合内容/CDATA 对照测试；输出 sha256 与基线一致；`tests/performance/test_memory.py` 不退化。

#### B. 桌面端去重复扫描（P0/P1）

- **做法**：把 `StructurePanel.report()` 作为共享状态传给 `FieldConfigPanel` 和 `ExecutionPanel`；候选→config 用纯函数（与 CLI/Web 同一规则）；示例值只启动 `sample -n 1`；Execution 的总数直接用 report candidate count，无 report 时进度条 indeterminate；`MainWindow` 把 document/config 同步到 Execution（用户显式修改优先）。
- **收益**：`s100` 35.168s → 约 8s（估算；一次 inspect + 一次 sample + 配置生成）；少 3 次全量扫描；`s400` 预计省约 3×33s。
- **风险**：配置一致性；GUI 不加载 parser；8 页签/八步测试；用户手动覆盖语义。
- **验证**：`tests/integration/test_gui_eight_steps.py`、`test_gui_structure.py`、`test_gui_fields.py`、`test_gui_no_parsing.py`、`test_gui_responsive*.py`；新增“点击候选/切换 Fields 不再启动 inspect 子进程”的计数断言；配置 YAML 与 CLI `inspect --generate-config` 字节/语义一致；`measure_desktop.py` 复测。

#### C. 共享 parser-free 配置/报告模块（P1）

- **做法**：拆出 `config_shape`（纯 mapping 校验/规范化）与 `candidate_config`（candidate→config）；`config.py` 保留路径解析（依赖 parser），Web/GUI 只导入 parser-free 部分；报告模型/序列化共享（或至少共享 candidate→config）。
- **收益**：去掉约 80–150 行重复；Web/CLI/桌面配置一致；GUI 不再传递加载 lxml；Web AST 守卫仍通过。
- **风险**：错误消息/字段顺序/默认值/`version`/`schema` 行为；Web `normalize_config` 当前与 CLI 的差异（如 `version` 处理）需逐项对齐。
- **验证**：`tests/web/test_web_no_parsing.py`、`test_web_workspace.py`、`test_web_server.py`、`tests/unit/test_config.py`、`tests/integration/test_cli_architecture.py`、`test_gui_no_parsing.py`；新增 CLI/Web/桌面三端配置生成对照测试。

#### D. `inspect --infer-types` 有界采样 + 可选采样 inspect（P1）

- **做法**：`collect_values` 只对前 N 条记录（或每 K 条）采样，保留每槽 32 值/4096 槽上限；新增 `--sample-bytes`/`--sample-records` 模式，输出明确 `preliminary: true` 与采样范围；精确计数仍走默认全量。
- **收益**：`--infer-types` 从 15.314s 降到约 9.4–10.1s（估算）；4 GiB 候选发现约 1s vs 284.67s（估算 240–280x）。
- **风险**：样本偏差/尾部结构漏检；类型推断可能变化；用户可能把初步候选当精确结果。
- **验证**：`tests/unit/test_inspect.py`、`test_inspection_fact_inference.py`、`tests/integration/test_inspect_cli.py`、`test_inspect_namespaces.py`、`test_inspect_perf.py`；新增头/尾结构不同的 fixture，验证初步模式标注与召回；精确模式结果不变。

#### E. Writer/CLI 微优化（P1）

- **做法**：JSONL 复用 `json.JSONEncoder`（保持 `ensure_ascii=False`/默认分隔符/Decimal/date 行为）；CSV 按字段类型预计算 renderer 或减少 `_render` 分支；`_check_batch` 用 `row.keys()` 比较或内部可信路径跳过重复校验（需保留公共 API 校验）；CLI 延迟导入 `generate`/`inspect`/`sample` 等非当前命令模块。
- **收益**：writer-only 0.6–0.8s 中省约 0.2–0.4s（估算 3–6%）；启动省约 0.1s。
- **风险**：输出字节/JSON 空格/Decimal/日期/错误消息；CLI `--version`/help/exit code。
- **验证**：`tests/integration/test_writers.py`、`tests/property/test_properties_writer_roundtrip.py`、`test_writers_perf.py`、`tests/unit/test_cli_surface.py`、`test_version.py`；输出 sha256 对照。

#### F. opt-in 并行分块（P2）

- **做法**：仅对可切块输入（本地文件、已知记录边界、无 DTD/实体、命名空间可注入）启用 `--workers N`；默认 1；父进程切块/调度/按序合并；每 worker 有界流式读取；错误/quarantine/checkpoint 语义需重新设计或限制。
- **收益**：实测 `s400` 16 进程直接抽取+CSV 写出 366,698 rec/s（12.7x CLI）；`s100` 8 进程 245,515 rec/s（7.1x CLI）；完整字段层估算 6–8x。
- **风险**：高。通用 XML 切块正确性、命名空间/DTD/编码/嵌套同名/混合内容、顺序、quarantine index、checkpoint/resume、原子输出、Windows spawn 启动、内存预算（8–16 workers 269–558 MiB）。
- **验证**：新增 chunk 正确性测试矩阵（命名空间、DTD/实体、CDATA、注释/PI、XML declaration、gzip、嵌套同名、混合内容、错误记录）；输出 sha256 与顺序直接抽取一致，完整字段层需与完整流水线一致；内存每 worker 上限；`--workers 1` 与默认路径字节一致；性能基准 `docs/audit/measure_limits.py parallel`；不进入 CI 硬门禁，仅记录。

#### G. 双 UI / 8 页签（P2/产品决策）

- **做法**：保留双端但共享 Qt-free 工作台模型（state/report/config/job）；或退役桌面端、Web 作为唯一 UI（减少 PySide6 依赖/9.8k 行）。
- **收益**：维护性；若退役桌面端，安装体积/依赖减少；不直接提升抽取吞吐。
- **风险**：产品/UX/打包/用户习惯；8 页签测试；桌面离线/本地文件体验。
- **验证**：`tests/integration/test_gui_*`、`tests/web/*`、打包 smoke；先做共享模型，不先改页签。

---

## 5. 验证方法

### 5.1 通用基准协议

- 每个测量在全新子进程；`peak_wset` 自读；`baseline` 在 import 后；CLI 用进程树 RSS；重复 2–3 次取中位数；记录机器/版本/数据 sha256；输出 sha256 对照。
- 复现命令（使用项目 Python 3.11+ 与 `PYTHONPATH=src`；本机 venv 路径见 `docs/audit/README.md`）：

```bash
PYTHONPATH=src python docs/audit/measure_pipeline.py baseline --data-dir <data> --repeat 3
PYTHONPATH=src python docs/audit/measure_pipeline.py formats  --data-dir <data> --repeat 2 --writer-rows 291200
PYTHONPATH=src python docs/audit/measure_pipeline.py inspect  --data-dir <data> --repeat 2 --sources s10.xml s100.xml
PYTHONPATH=src python docs/audit/measure_pipeline.py inspect  --data-dir <data> --repeat 1 --sources s400.xml
PYTHONPATH=src python docs/audit/measure_infer_types.py --data-dir <data> --source s100.xml --repeat 2
PYTHONPATH=src python docs/audit/measure_pipeline.py profile  --data-dir <data>
PYTHONPATH=src python docs/audit/measure_limits.py lxml     --data-dir <data>
PYTHONPATH=src python docs/audit/measure_limits.py lxml     --data-dir <data> --source s400.xml
PYTHONPATH=src python docs/audit/measure_limits.py parallel --data-dir <data> --workers 1 2 4 8 16 32 --modes extract write
PYTHONPATH=src python docs/audit/measure_optimized.py --data-dir <data> --output-dir <tmp> --modes baseline both --stages parse write
PYTHONPATH=src python docs/audit/measure_ui.py       --data-dir <data> --repeat 2
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python docs/audit/measure_desktop.py --data-dir <data>
PYTHONPATH=src python docs/audit/measure_checkpoint.py --data-dir <data>
```

### 5.2 每个候选方案的验证矩阵

| 方案 | 基准命令/指标 | 正确性回归 | 内存/延迟阈值 | 停止条件 |
|---|---|---|---|---|
| 快速 normalize/reader | `measure_optimized.py`；完整写出中位数、parse-only、输出 sha256 | `test_fields.py`、`test_extraction.py`、`test_streaming.py`、`test_namespace.py`、`test_record_path_chain.py`、`test_element_lifecycle.py`、property；新增混合内容/CDATA | 峰值不高于基线 +1 MiB；输出 sha256 完全一致 | 任一语义测试失败或输出字节变化 → 回退 |
| 桌面去重复扫描 | `measure_desktop.py`；35.168s → 目标 ≤10s（`s100`）；子进程计数 | `test_gui_eight_steps.py`、`test_gui_structure.py`、`test_gui_fields.py`、`test_gui_no_parsing.py`、`test_gui_responsive*.py`；新增“无 inspect 子进程”断言 | 不增加全量扫描；配置与 CLI 一致；GUI 不加载 parser | 配置不一致/八步测试失败/无 parser 守卫失败 → 回退 |
| 共享 parser-free 模块 | 三端配置生成对照；`test_web_no_parsing.py` AST | `test_config.py`、`test_web_workspace.py`、`test_web_server.py`、`test_gui_no_parsing.py`、`test_cli_architecture.py` | 错误消息/字段顺序/默认值一致；Web AST 守卫通过 | 任一守卫失败或配置差异 → 回退 |
| `--infer-types` 有界采样 | `inspect --infer-types` 时间；`s100` 15.3s → 目标 ≤10.5s；候选/类型对照 | `test_inspect.py`、`test_inspection_fact_inference.py`、`test_inspect_cli.py`、`test_inspect_namespaces.py`、`test_inspect_perf.py` | 采样上限不变；类型推断结果在 fixture 上一致；明确标注样本 | 候选/类型回归或用户可见误导 → 回退/加标注 |
| 采样 inspect | `inspect --sample-bytes` 时间；`s10` 1.05s；4 GiB 估算 | 新增头/尾结构 fixture；`test_inspect.py`、`test_inspect_cli.py` | 输出 `preliminary`；精确模式不变；不改变默认 | 候选召回明显下降或默认行为变化 → 仅保留 opt-in |
| Writer/CLI 微优化 | `formats` writer-only；`--version`/sample 启动 | `test_writers.py`、`test_properties_writer_roundtrip.py`、`test_writers_perf.py`、`test_cli_surface.py`、`test_version.py` | 输出字节一致；启动不退化；峰值不变 | 输出字节/退出码/CLI surface 变化 → 回退 |
| 并行分块 | `measure_limits.py parallel`；`s400` 16 进程直接抽取+CSV ≥300k rec/s；完整字段层目标 ≥240k rec/s；内存/worker | 新增 chunk 正确性矩阵；输出 sha256 与顺序直接抽取一致，完整字段层需与完整流水线一致；`test_memory.py`、`test_checkpoint_*`、`test_writers.py` | 默认单进程不变；opt-in；每 worker ≤35 MiB；总内存预算明确；`--workers 1` 字节一致 | 任一正确性边界失败/内存超预算/默认路径变化 → 不合并 |
| 双 UI/8 页签 | 代码量/测试/打包 smoke | `test_gui_*`、`tests/web/*`、打包 smoke | 不破坏 8 页签/八步/无 parser；产品签字 | 产品未决策或测试失败 → 仅做共享模型，不改 UI |

### 5.3 为什么不能破坏现有测试基线

- 现有 2,119 个测试中，非性能测试 2,091 个；CI 覆盖率门槛 95%（`.github/workflows/test.yml:140`）。这些测试不是“可选的回归网”，而是产品承诺的可执行定义：
  - 内存有界：`tests/performance/test_memory.py` 的反向测试要求“不清理必须爆内存”，并检查非记录子树释放；任何把 `tag=` 过滤带回默认路径的优化都会破坏它。
  - 界面不解析：`test_gui_no_parsing.py` / `test_web_no_parsing.py`；共享模块必须保持 parser-free。
  - 8 页签/八步：`test_gui_window.py:110-125`、`test_gui_eight_steps.py`；页签合并/状态共享不能破坏流程。
  - 原子输出/恢复/安全：`test_atomic_output.py`、`test_checkpoint_*`、`tests/security/*`；并行/缓存/配置重构必须保持。
- 性能测试本身不在 CI 硬门禁（`README.md:506-507`），但 `performance-baseline` 的 60% 吞吐/60 MiB 峰值门槛（`benchmarks/perf_baseline.py:103,109`）是回归底线；新增优化应先用 `docs/audit/` 基准证明，再决定是否调整参考值，不能直接放宽门槛。
- 本轮未修改产品代码；全量非性能测试结果见 2.8。后续任何产品代码改动都应重跑同一命令，并补跑 `tests/performance` 中与改动相关的子集（至少 `test_memory.py`、`test_writers_perf.py`、`test_inspect_perf.py`、`test_resume_perf.py`）。

---

## 6. 分阶段路线图

### P0（先做，低风险/高确定性）

| 项 | 内容 | 预期收益 | 停止条件 | 证明状态 |
|---|---|---|---|---|
| P0-1 | 文档纠错：README `inspect` 声明、`inspect.py` docstring、4.3MB 差异说明、`docs/` 忽略说明 | 消除错误声明；审查可信度 | 文档与实测一致 | 已证明（实测/代码） |
| P0-2 | 快速 `normalize_text` 叶子路径 + 锚定 reader 匹配 | 完整写出 -17.9%（实测）；内存不变；输出哈希一致 | 语义/输出/内存测试任一失败即回退 | 已证明（原型实测） |
| P0-3 | 桌面端去重复扫描：report 共享、候选直接生成配置、Execution 用 report 总数、同步 source/config | 35.168s → 约 8s（估算，约 4.4x）；少 3 次全量 inspect | 配置不一致/八步/无 parser 测试失败即回退 | 35.168s 实测；8s 为估算，待验证 |
| P0-4 | 把 `tests/web` 加入 CI 与 `ci_selfcheck` 测试目录清单 | 47 个 Web 测试进入门禁；暴露覆盖率缺口 | CI 覆盖率/测试失败先修复再合并 | 已证明（CI 路径缺失） |

### P1（结构优化，中等风险）

| 项 | 内容 | 预期收益 | 停止条件 | 证明状态 |
|---|---|---|---|---|
| P1-1 | 共享 parser-free 配置/报告模块（校验、candidate→config、report 模型） | 去重约 80–150 行；三端一致；GUI 不再传递加载 lxml | Web AST 守卫/配置对照/错误消息测试失败即回退 | 代码证据 + 传递导入实测 |
| P1-2 | `inspect --infer-types` 有界采样 | `s100` 15.3s → 约 9.4–10.1s（估算，-34% 到 -39%） | 类型/候选回归或样本误导即回退/加标注 | 15.3 vs 9.4 实测；优化后为估算 |
| P1-3 | 可选采样 inspect（`--sample-bytes/--sample-records`） | 4 GiB 候选发现约 1s vs 284.67s（估算 240–280x） | 默认 inspect 不变；候选召回测试失败则仅保留 opt-in | `s10` 1.049s 实测；4 GiB 为估算 |
| P1-4 | Writer/CLI 微优化（JSONL encoder、CSV renderer、`_check_batch`、lazy import） | 完整流水线约 3–6%（估算）；启动约 0.1s | 输出字节/CLI surface/退出码变化即回退 | writer-only 实测；完整收益为估算 |
| P1-5 | inspect 报告缓存（可选，先评估） | 重复相同 inspect >1000x（窄场景，估算） | 失效/并发/隐私测试失败则不启用 | 假设/估算 |

### P2（高成本/高收益或产品决策）

| 项 | 内容 | 预期收益 | 停止条件 | 证明状态 |
|---|---|---|---|---|
| P2-1 | opt-in 并行分块抽取（`--workers N`，默认 1） | `s400` 16 进程直接抽取+CSV 366,698 rec/s（12.7x CLI）；完整字段层估算 6–8x | 通用切块正确性/顺序/quarantine/checkpoint/内存预算任一失败 → 不合并 | 乐观直接抽取实测；完整层为估算 |
| P2-2 | 双端共享工作台模型；是否退役桌面端/合并页签 | 维护性；退役桌面端可减约 9.8k 行 + PySide6 640 MiB | 产品未决策/8 页签/打包测试失败 → 仅做共享模型 | 代码证据；收益为估算 |
| P2-3 | 编译型流式解析/抽取（Rust/C/Go 扩展） | 假设可接近/超过 100x 原始吞吐 | 依赖/构建/安全/打包决策未通过 → 不做 | 假设；违反本轮约束 |

**路线图停止条件总则**：任何阶段若导致输出字节/行数/错误语义变化、内存增量超过基线 +1 MiB（CSV）或 Parquet 90 MiB 上限、现有测试失败、或 Web/GUI 无 parser 守卫失败，立即停止并回退；性能收益必须用 `docs/audit/` 脚本复测，不得用单次/未记录环境的数字替代。

---

## 7. 争议点与需要主会话重点复核的事项

1. **上一会话基线与本轮差异**：`inspect s100 --json` 4.3 MB vs 本轮约 10 KB（LF 归一化 9.6 KB）；`inspect` 8.149s vs 9.197s；tag-filtered 3.575s/195 MB vs 1.242s/120.91 MB；并行 8 进程 374k vs 本轮 284k（`s100` extract-only）/245k（直接抽取+CSV write）；“写出约 1.9s” vs 本轮完整-抽取约 0.64s；峰值 33.3 vs 32.26 MiB；`s400` lxml 复测 16.150s/72,126（保存 JSON）vs 早期单次 14.802s/78,693（未保存）。请确认上一会话的数据集/测量口径/lxml 版本，以及报告应引用哪一组数字。本报告同时列出两组并标注差异。
2. **`inspect` 的 4.3 MB 输出**：本数据集只有 18 条路径、5 个候选，JSON 约 10 KB（LF 归一化 9.6 KB）；若上一会话确实在 `s100.xml` 上得到 4.3 MB，需检查是否用了不同 fixture、`--infer-types` 的旧输出、或把其他内容计入了大小。
3. **`docs/` 被 `.gitignore:60` 忽略**：本报告与脚本需要 `git add -f`；是否修改 `.gitignore` 或把报告放到根目录，请主会话决定。`BENCHMARK-METHODOLOGY.md:7` 明确说 docs/ 是“克隆后看不到”的目录，这与本次交付要求冲突。
4. **并行分块的正确性边界**：本轮切块器是 fixture-specific 的（行首 `<product`、无命名空间/DTD/实体）；通用 XML 需要命名空间注入、边界扫描、错误/恢复语义。并行实验的直接抽取 CSV 与完整流水线 CSV 字节不同（`s100` 18,957,180 vs 18,928,233；`s400` 76,331,907 vs 76,215,553），因此 12.7x 是乐观上限；完整字段层估算 6–8x。请确认是否接受“仅 opt-in、已知形状、直接抽取上限”的定位，还是要求通用切块（成本/风险显著更高）。
5. **100x 的定义**：本报告区分“原始全量吞吐 100x（不成立）”与“感知延迟/首次反馈 100x（成立，样本偏差）”。请确认产品叙事要的是哪一个；不要把 sample/inspect 的 100x 写成全量抽取 100x。
6. **桌面端去重复扫描与无 parser 守卫**：候选→config 是纯函数，但当前 GUI 通过 `gigaxml.config` 传递加载 lxml；共享 parser-free 模块可同时解决。请确认是否允许在 GUI 进程中保留 `gigaxml.config` 导入（现状），还是要求严格无 parser（推荐后者）。
7. **Web 测试未进 CI**：`tests/web` 47 个测试不在 `.github/workflows/test.yml` 的 pytest 路径，也不在 `tools/ci_selfcheck.py` 的测试目录清单；合并 Web 分支前必须补。请确认 CI 覆盖率门槛是否会因 Web 模块未覆盖而失败。
8. **README 声明**：`README.md:115` “inspect does not read the whole document” 与代码/实测矛盾；`README.md:431` 的 1 GB 上“inspect 比 extract 慢 2.2x”本轮未重跑 1 GB；在 `s400` 上 inspect 反而更快。请确认是否在本轮一并修正文档（本轮未改产品代码/README）。
9. **`inspect --infer-types` 的 `value_samples` 不进入 JSON**：`models.py:183-226` 未序列化 `value_samples`，但 CLI 仍花 5.96s 采样；请确认这是有意（只服务 `--generate-config`）还是遗漏。
10. **测试环境**：本轮全量非性能测试 2,088 passed + 2 failed（缺 release tags）+ 1 skipped；`git fetch origin --tags` 后两个失败测试通过。请确认 CI/主会话环境是否已 fetch 全部 tags；否则 `test_benchmark_provenance.py` 会因浅标签失败。

---

## 附录 A：本轮新增文件

- `docs/first-principles-audit.md`（本报告）
- `docs/audit/README.md`（复现说明）
- `docs/audit/configs/six_fields.yaml`、`one_field.yaml`
- `docs/audit/measure_pipeline.py`（baseline/formats/inspect/profile）
- `docs/audit/measure_infer_types.py`（inspect 普通 vs `--infer-types` 对照）
- `docs/audit/measure_limits.py`（lxml 上限 + 并行分块）
- `docs/audit/measure_optimized.py`（单核原型）
- `docs/audit/measure_ui.py`（Web API/Job 延迟）
- `docs/audit/measure_desktop.py`（桌面面板延迟）
- `docs/audit/measure_checkpoint.py`（checkpoint/resume）
- `docs/audit/*.json`（原始测量结果）、`docs/audit/pytest.log`（全量非性能测试日志）

## 附录 B：原始证据索引

| 文件 | 内容 |
|---|---|
| `docs/audit/baseline.json` | `s100` parse/extract/write/CLI，3 次 |
| `docs/audit/baseline_s400.json` | `s400` parse/extract/write/CLI，1 次 |
| `docs/audit/formats.json` | CSV/JSONL/Parquet 完整流水线 + writer-only |
| `docs/audit/inspect.json` | `s10`/`s100` inspect/sample/version |
| `docs/audit/inspect_s400.json` | `s400` inspect/sample/version |
| `docs/audit/inspect_bytes.json` | `s10`/`s100`/`s400` inspect 原始 CRLF 与 LF 字节数 |
| `docs/audit/inspect_infer_types.json` | `s100` inspect 普通 vs `--infer-types` 时间/输出哈希 |
| `docs/audit/lxml_limits.json` | `s100` lxml 上限实验 |
| `docs/audit/lxml_limits_s400.json` | `s400` lxml 上限实验 |
| `docs/audit/data_manifest.json` | `s10`/`s100`/`s400` 大小、记录数、sha256 |
| `docs/audit/parallel.json` | `s100` 并行 1/2/4/8/16/32 |
| `docs/audit/parallel_s400.json` | `s400` 并行 4/8/16 |
| `docs/audit/optimized.json` | 单核原型重复测量 |
| `docs/audit/ui.json` | Web API/Job 延迟 |
| `docs/audit/desktop.json` | 桌面面板延迟（4 次全量扫描） |
| `docs/audit/checkpoint.json` | checkpoint 中断 + resume |
| `docs/audit/profile.json` | cProfile 热点 |
| `docs/audit/pytest.log` | 全量非性能测试日志（含 2 个标签环境失败及说明） |
