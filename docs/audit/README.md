# GigaXML 第一性原理审查：测量脚本与原始结果

本目录是 [`docs/first-principles-audit.md`](../first-principles-audit.md) 的可复现证据。所有脚本只读取产品代码/数据，不修改 `src/`、`web/static/src/` 或 `tests/`。

> `docs/` 自决策 D6（2026-12-27）起已脱离 `.gitignore` 正式跟踪（`.gitignore:54-56` 注释说明 docs/ 是刻意跟踪的目录）；本目录与报告随分支正常提交，不再需要 `git add -f`。历史记录中曾提到 `.gitignore:60` 忽略 `docs/`，那是 D6 之前的旧状态，已过时；本文件与 `docs/audit/` 的测量数据未因此改动。

## 1. 环境

- 机器：Windows 11（`Windows-11-10.0.26300-SP0`），16 物理核 / 32 逻辑核，125.64 GB RAM。
- Python：3.12.10（项目要求 `>=3.11,<3.14`）。
- 关键依赖：lxml 6.2.1、pyarrow 27.0.0、psutil 7.2.2；PySide6 / pytest-qt 可用。
- 本机解释器：`E:/Openoutland.com/_env/gigaxml-revamp/.venv-revamp/Scripts/python.exe`。
- 运行方式：`PYTHONPATH=src`（或 editable install），工作目录为仓库根目录。每个测量在全新子进程中运行，避免峰值内存串扰。

## 2. 数据

数据位于 `E:/Openoutland.com/_env/gigaxml-revamp/data/`，由项目 `generate --seed 42` 生成；未提交到仓库。大小、记录数与 sha256 见 [`data_manifest.json`](data_manifest.json)：

| 文件 | 大小 | 记录数 | sha256 |
|---|---:|---:|---|
| `s10.xml` | 10,513,833 B（10.027 MiB） | 29,120 | `0ccfb9b0da15c5b6ca4ed35b7bd66a837e82b2edfda25e26f599a82e0b252ccd` |
| `s100.xml` | 105,544,518 B（100.655 MiB） | 291,200 | `c2ca01aa9da30724ec30da95f0045e0139b10b6eed90be73855db78596f8d6b4` |
| `s400.xml` | 423,048,772 B（403.451 MiB） | 1,164,800 | `5ee15f56a94eca2ba37ca5a501fbc7adbcb916ce1afc0bd91f27305f3b253837` |

配置：

- [`configs/six_fields.yaml`](configs/six_fields.yaml)：`id`、`type`、`name`、`category`、`price: float`、`manufacturer/name`。
- [`configs/one_field.yaml`](configs/one_field.yaml)：仅 `id`。

## 3. 复现命令

以下命令在仓库根目录执行；`<data>` 替换为数据目录，`<tmp>` 替换为临时输出目录。

```bash
# 基线：parse / extract / write / CLI 端到端
PYTHONPATH=src python docs/audit/measure_pipeline.py baseline --data-dir <data> --repeat 3
PYTHONPATH=src python docs/audit/measure_pipeline.py baseline --data-dir <data> --source s400.xml --repeat 1

# 格式：CSV / JSONL / Parquet 完整流水线 + writer-only
PYTHONPATH=src python docs/audit/measure_pipeline.py formats --data-dir <data> --repeat 2 --writer-rows 291200

# inspect / sample / --version
PYTHONPATH=src python docs/audit/measure_pipeline.py inspect --data-dir <data> --repeat 2 --sources s10.xml s100.xml
PYTHONPATH=src python docs/audit/measure_pipeline.py inspect --data-dir <data> --repeat 1 --sources s400.xml

# inspect 普通 vs --infer-types（时间、stdout 大小与 sha256）
PYTHONPATH=src python docs/audit/measure_infer_types.py --data-dir <data> --source s100.xml --repeat 2

# cProfile 热点
PYTHONPATH=src python docs/audit/measure_pipeline.py profile --data-dir <data>

# lxml 上限实验（s100 与 s400）
PYTHONPATH=src python docs/audit/measure_limits.py lxml --data-dir <data>
PYTHONPATH=src python docs/audit/measure_limits.py lxml --data-dir <data> --source s400.xml

# 并行分块（fixture-specific 切块；直接抽取 + CSV）
PYTHONPATH=src python docs/audit/measure_limits.py parallel --data-dir <data> --workers 1 2 4 8 16 32 --modes extract write
PYTHONPATH=src python docs/audit/measure_limits.py parallel --data-dir <data> --source s400.xml --workers 4 8 16 --modes extract write

# 单核原型（baseline / reader / normalize / both）
PYTHONPATH=src python docs/audit/measure_optimized.py --data-dir <data> --output-dir <tmp> --modes baseline reader normalize both --stages parse write

# Web API / Job 延迟
PYTHONPATH=src python docs/audit/measure_ui.py --data-dir <data> --repeat 2

# 桌面真实窗口共享 report 流程（Qt offscreen；打开文档→Structure 分析→候选示例值→Fields 重生成→Execution 取共享 report）
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python docs/audit/measure_desktop.py --data-dir <data> --source s100.xml

# checkpoint / resume
PYTHONPATH=src python docs/audit/measure_checkpoint.py --data-dir <data>
```

## 4. 结果文件索引

| 文件 | 内容 | 关键结果 |
|---|---|---|
| `baseline.json` | `s100` parse/extract/write/CLI，3 次 | parse 2.837s；extract 5.922s；write 6.566s（44,351 rec/s，peak 32.26 MiB / delta 4.91）；CLI 8.391s（34,704 rec/s，树峰值 39.18 MiB） |
| `baseline_s400.json` | `s400` parse/extract/write/CLI，1 次 | parse 11.004s；extract 25.457s；write 30.463s（38,236 rec/s，peak 32.30 / delta 4.89）；CLI 40.449s（28,797 rec/s，树峰值 38.48 MiB） |
| `formats.json` | CSV/JSONL/Parquet 完整流水线 + writer-only | 完整：CSV 7.023s / JSONL 6.889s / Parquet 6.367s；writer-only：CSV 0.608s / JSONL 0.769s / Parquet 0.583s；Parquet peak 48.08 / delta 20.80 MiB |
| `inspect.json` | `s10`/`s100` inspect/sample/version | inspect 1.049s / 9.197s；sample 0.351s / 0.379s；version 0.238s；stdout 为 LF 归一化字节 |
| `inspect_s400.json` | `s400` inspect/sample/version | inspect 33.145s；sample 0.660s；version 0.262s |
| `inspect_bytes.json` | `s10`/`s100`/`s400` inspect 原始 CRLF 与 LF 字节数 | 原始 9,999 / 10,035 / 10,072 B；LF 9,616 / 9,652 / 9,689 B；均 383 行 |
| `inspect_infer_types.json` | `s100` inspect 普通 vs `--infer-types` | 普通 9.354s；`--infer-types` 15.314s（+5.96s，+64%）；stdout sha256 相同；原始 10,035 B |
| `lxml_limits.json` | `s100` lxml 上限实验 | full_end 2.171s / 1291.64 MiB；tag_filtered_clear 1.242s / 120.91 MiB；tag_filtered_direct_csv 3.171s / 91,834 rec/s / 120.96 MiB；current_reader_direct_csv 5.671s / 51,345 rec/s / 29.35 MiB |
| `lxml_limits_s400.json` | `s400` lxml 上限实验（单次） | full_end 13.055s / 5084.59 MiB；tag_filtered_clear 6.231s / 401.62 MiB；tag_filtered_direct_csv 16.150s / 72,126 rec/s / 401.56 MiB；current_reader_direct_csv 23.084s / 50,460 rec/s / 29.54 MiB |
| `parallel.json` | `s100` 并行 1/2/4/8/16/32（extract/write） | 8 workers write 1.186s / 245,515 rec/s；extract 1.025s / 284,208 rec/s；write 树峰值 268.80 MiB；32 workers 退化 |
| `parallel_s400.json` | `s400` 并行 4/8/16（extract/write） | 16 workers write 3.176s / 366,698 rec/s；extract 2.280s / 510,981 rec/s；write 树峰值 558.35 MiB |
| `optimized*.json` | 单核原型重复测量 | baseline 7.071s → both 5.808s（-17.9%）；输出 sha256 均为 `7a7e080d...`；reader 6.601s；normalize 5.819s |
| `ui.json` | Web API/Job 延迟（`s100`） | state 0.018s；open 0.0027s；inspect 7.41s；sample 0.322s；configs/generate 0.0018s；extract 7.226s；poll 1.7–1.8ms |
| `desktop.json` | 改造前基线：桌面面板隔离驱动（`s100`，Qt offscreen） | execution_probe 7.513s；structure_analyze 7.416s；structure_example_chain 8.028s；fields_regenerate_infer_types 12.211s；合计 35.168s（4 次全量 inspect）；旧脚本已重写，复测见 `ws2-quiet-*.json` / plan §15.1 |
| `ws2-quiet-1.json` / `-2` / `-3` | WS2 桌面安静窗口复测（`s100`，3 次） | 流程合计 8.465 / 9.045 / 8.478s（中位 8.478s）；每次 1 次全量 inspect、2 次 sample、3 个 CLI 子进程；详见 `ws2-quiet-window.json` 与 plan §15.1 |
| `ws2-quiet-window.json` | WS2 安静窗口编排与汇总 | 中位 8.478s（相对 `desktop.json` 35.168s 为 4.15x）；GROMACS 暂停 69.2s（17:50:58–17:52:07），residual load `quiet_environment=false` |
| `ws2-repro-s10.json` / `ws2-repro-s100.json` | 重写后 `measure_desktop.py` 脚本化复现（GROMACS 未暂停，非安静口径） | s10：流程 3.249s；s100：流程 14.885s；均 1 inspect / 2 sample / 3 CLI，无 120s 超时，Fields `ok=true` |
| `checkpoint.json` | checkpoint 中断 + resume（`s100`） | 100k 处中断 2.912s；resume 8.189s；最终 3 parts / 291,200 行 |
| `profile.json` | cProfile 热点 | 14.543s（含剖析开销）；`streaming.__iter__` 4.417s、`_matches_for` 1.812s、`extract_record` 1.290s、`normalize_text` 1.019s、`_render` 0.606s |
| `data_manifest.json` | 数据大小/记录数/sha256 | 见上表 |
| `pytest.log` | 全量非性能测试日志 | 2,088 passed + 2 failed（缺 release tags）+ 1 skipped；`git fetch origin --tags` 后两个失败测试通过 |

## 5. 口径与注意事项

1. **峰值内存**：进程内测量用 `psutil.Process().memory_info().peak_wset`（Windows `PeakWorkingSetSize`）；`baseline_mb` 在 import 之后读取，`delta_mb = peak - baseline`。CLI 端到端用 10ms 轮询进程树 RSS（包含 venv launcher 与真实解释器），因此 CLI 树峰值高于进程内 `peak_wset`，两者不混用。
2. **时间**：`time.perf_counter()`；重复 2–3 次取中位数；文件在 OS 页缓存中（warm cache）；未做 CPU 绑核。cProfile 运行有剖析开销，只用于相对热点排序。
3. **inspect 输出字节**：`measure_pipeline.py` 通过文本读取 stdout，`inspect.json` 的 `stdout_bytes` 是 LF 归一化后的字节数；`inspect_bytes.json` 记录 Windows 原始 CRLF 字节数（每份输出 383 行，差 383 bytes）。`inspect_infer_types.json` 直接捕获原始字节，因此是 10,035 B。
4. **直接抽取 vs 完整流水线**：`measure_limits.py` 的 `tag_filtered_direct*`、`current_reader_direct*` 和 `parallel` 使用 `_direct_values`，保留原始文本（例如 `price` 的 `5877.70`），不做 `normalize_text`/`coerce_value`。因此：
   - 顺序直接抽取 CSV 与完整流水线 CSV 字节不同：`s100` 18,957,180 vs 18,928,233 B；`s400` 76,331,907 vs 76,215,553 B。
   - `parallel` 的 sha256 只证明“并行直接抽取 == 顺序直接抽取”，不证明与完整流水线等价；7.1x/12.7x 是乐观上限，完整字段层估算 6–8x。
   - `tag_filtered_*` 仍泄漏非记录兄弟子树（`s100` 约 94 MiB，`s400` 约 374 MiB），不能作为默认路径。
5. **并行切块**：`measure_limits.py` 的切块器是 fixture-specific 的（按行首 `    <product ` / `    </product>\n` 切分，无命名空间/DTD/实体）；`ChunkReader` 外包 `<root>...</root>`，worker 用 `iterparse(events=("end",), tag="product")`。通用 XML 需要命名空间注入、边界扫描、错误/恢复语义；并行仅作为 opt-in 候选，默认仍单进程。
6. **桌面结果**：`desktop.json` 是 WS2 之前的改造前基线（面板隔离驱动；35.168s 是四个面板步骤的串行和，包含 4 次全量 inspect，不是单次 CLI 时间）。旧脚本在 WS2 后会等待 120s 超时；`measure_desktop.py` 已重写为驱动真实 `MainWindow` 共享 report 流程：打开文档 → Structure 分析（唯一一次全量 inspect）→ 选中候选（`sample -n 1`）→ Fields 从候选重生成（`--infer-types`，200 条有界 `sample`）→ Execution 从共享 report 取总数，并包裹 `CliProcess.start` 统计所有 CLI 子进程。WS2 安静窗口复测结果见 `ws2-quiet-1.json`、`ws2-quiet-2.json`、`ws2-quiet-3.json`、`ws2-quiet-window.json` 与 `docs/gigaxml-improvement-plan.md` §15.1；本次脚本化复现（GROMACS 未暂停，非安静口径）见 `ws2-repro-s10.json` / `ws2-repro-s100.json`，均无 120s 超时且为 1 inspect / 2 sample / 3 CLI。脚本在 Windows 重定向时显式将 stdout 设为 UTF-8，避免 GBK 编码。
7. **测试日志**：`pytest.log` 记录的是首次全量非性能测试运行，其中 `tests/integration/test_benchmark_provenance.py` 的 2 个失败由当前 worktree 缺少 `v0.9.0`/`v1.0.0`/`v1.1.0`/`v1.2.0`/`v1.2.1` 标签导致；执行 `git fetch origin --tags` 后单独重跑 2 passed。1 个 skip 是 `tests/unit/test_version.py:137`（HEAD 不是 release tag）。
8. **docs/ 跟踪（D6）**：`.gitignore` 已不再忽略 `docs/`（`.gitignore:54-56` 注明 docs/ 正式跟踪，决策 D6，2026-12-27）；本目录的脚本与原始 JSON 随分支正常提交，不再需要 `git add -f`。本地 `data/`、`.venv*/` 等目录仍被忽略（`.gitignore` 的 `.venv*/` 规则覆盖 `.venv/` 与 `.venv-revamp/` 等）；若后续调整 `.gitignore`，请确认不会把本地目录带入版本库。

## 6. 未修改产品代码

本轮只新增 `docs/first-principles-audit.md` 与 `docs/audit/` 下的脚本/结果；`src/`、`web/static/src/`、`tests/` 的现有代码未改动。所有优化建议均为方案，未落地到产品代码。
