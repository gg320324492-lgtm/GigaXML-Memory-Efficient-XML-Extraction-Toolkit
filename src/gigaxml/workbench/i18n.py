"""Interface text in the user's language.

**The mechanism, and why it is this and not Qt's.** Every panel in ``gigaxml.gui`` builds
its widgets by hand in Python -- there are no ``.ui`` files -- so Qt's ``retranslateUi``
machinery has nothing to hook onto, and a runtime switch would mean hand-writing a
retranslate pass over every widget anyway, with every missed widget silently showing two
languages at once. Instead each string is wrapped in :func:`tr` at the moment it is put on
a widget, and the language is read once, when the window is built. **Changing the language
rebuilds the window** in the new language (``MainWindow._switch_language``), because only
strings built after the change would follow.

**The keys are the English strings themselves.** That is what makes the fallback rule work
without any bookkeeping: a string with no entry in the current language's table, or a
language with no table at all, comes back exactly as it went in -- which is the English
text. There is no way to get a blank label or a symbolic key out of this module, which is
the property the project's rule "untranslated falls back to English" actually needs.

**Nothing here imports PySide6**, for the same reason ``settings.py`` does not: the table
and the lookup are testable without a display, and a test that needs a window is a test
that does not get run.

**Values are never translated.** Text that reaches a config file, a CLI argument or a
stored setting -- ``abort``, ``quarantine``, ``csv``, record paths, type names -- is data,
and this module has nothing to say about it. Where a combo box shows a translatable label
for such a value, the label goes through :func:`tr` and the value rides in the item's
``data``, read back with ``currentData``/``findData``; that separation lives in the panels,
not here.
"""

from __future__ import annotations

__all__ = ["current_language", "set_language", "tr"]

#: The language this module falls back to, and the table-less identity: English strings
#: displayed as themselves. The settings module owns the user-facing default; this is only
#: what an unknown stored value lands on.
FALLBACK_LANGUAGE = "en"

#: The translations. Keys are the English source strings, character for character -- the
#: same strings the panels pass to :func:`tr`, including ellipses and em dashes. A key that
#: is missing here displays as English rather than as anything broken, which is why adding
#: a new string to a panel does not require touching this file to stay correct.
ZH: dict[str, str] = {
    # -- main window -------------------------------------------------------
    "Document": "文档",
    "Structure": "结构",
    "Fields": "字段",
    "Preview": "预览",
    "Execute": "执行",
    "Batch": "批量",
    "Settings": "设置",
    "&File": "文件(&F)",
    "&View": "视图(&V)",
    "&Open document…": "打开文档(&O)…",
    "&Save config…": "保存配置(&S)…",
    "&Quit": "退出(&Q)",
    "Close GigaXML": "关闭 GigaXML",
    "Minimize to the taskbar, or close GigaXML?": "最小化到任务栏，还是直接关闭 GigaXML？",
    "Minimize": "最小化",
    "Maximize": "最大化",
    "Restore": "还原",
    "Close window": "关闭窗口",
    "Close": "关闭",
    "&Help": "帮助(&H)",
    "&About": "关于(&A)",
    "ready": "就绪",
    "opened {}": "已打开 {}",
    "copied {}": "已复制 {}",
    "on_error set to quarantine": "on_error 已设为 quarantine",
    "press Analyse on this tab to see what the document declares": (
        "此文档尚未分析：请在本页按「分析」查看它声明了什么"
    ),
    "the document's namespaces are listed here": "文档使用的命名空间列在此处",
    "the config is in the Fields tab": "配置在「字段」页",
    "GigaXML {} — the CLI does the work": "GigaXML {} — 实际工作由 CLI 完成",
    "About GigaXML": "关于 GigaXML",
    "{}: not built yet": "{}：尚未实现",
    # -- execution panel ----------------------------------------------------
    "Source": "源",
    "an .xml or .xml.gz file": ".xml 或 .xml.gz 文件",
    "Browse…": "浏览…",
    "Input file": "输入文件",
    "a YAML or JSON config": "YAML 或 JSON 配置",
    "Config": "配置",
    "Record path (for the total)": "记录路径（用于总数）",
    "Used only to find the total for the progress bar, from the analysis report. "
    "The extraction itself takes the record path from the config.": (
        "仅用于从分析报告读取记录总数以驱动进度条；提取本身使用的记录路径来自配置文件。"
    ),
    "Output": "输出",
    "where to write the rows": "行数据的写出位置",
    "Format": "格式",
    "abort": "中止",
    "quarantine": "隔离",
    "What to do when one record cannot be extracted. Opening a config sets this to "
    "what that config says; changing it afterwards overrides the config, and the "
    "line underneath says so.": (
        "一条记录无法提取时的处理方式。打开配置时会设为该配置声明的值；"
        "之后再改动会覆盖配置，下方一行会说明这一点。"
    ),
    "On error": "出错时",
    "off": "关闭",
    "Commit the output in parts of this many records, so an interrupted run can "
    "be continued. Off writes a single file.": (
        "把输出按每这么多条记录一份分批落盘，中断后可续跑。关闭则写单个文件。"
    ),
    "Checkpoint every": "检查点间隔",
    "Resume the run already in that directory": "续跑该目录中已有的运行",
    "Continue the run a checkpoint was made from. The tool refuses if the source "
    "or the config has changed since, and says exactly what differs. Never turned "
    "on for you: resuming is a decision, not a default.": (
        "从检查点继续之前的运行。若源文件或配置此后有变动，工具会拒绝并准确说明差异。"
        "绝不会替你勾选：续跑是一个决定，不是默认。"
    ),
    "Progress": "进度",
    "not started": "未开始",
    "Start": "运行",
    "Cancel": "取消",
    "choose an input and an output first": "请先选择输入与输出",
    "config error: {}": "配置错误：{}",
    "starting…": "正在启动…",
    "cancelling…": "正在取消…",
    "cancelled": "已取消",
    # ★ M9, criterion E. Beside "cancelled" rather than near the other interrupted wording
    # on purpose: this is the pair the milestone exists to separate, and they are two lines
    # apart so that anyone adding one of them sees the other. "cancelled" is a decision the
    # user made; this is a decision something else made.
    "interrupted — a signal ended this run": "已中断 —— 信号结束了这次运行",
    "inspect was interrupted": "inspect 已被中断",
    "sample was interrupted": "采样已被中断",
    "this run was interrupted by a signal": "这次运行被信号中断",
    "finished — {} rows": "已完成 — {} 行",
    "finished": "已完成",
    "failed with exit code {}": "失败，退出码 {}",
    "part": "个部分",
    "parts": "个部分",
    "There is an unfinished run in this directory: {} {}, {} rows, {} records "
    "consumed. Tick Resume to continue it, or choose another directory.": (
        "此目录中有一个未完成的运行：{}{}，{} 行，已消费 {} 条记录。"
        "勾选「续跑」以继续，或另选目录。"
    ),
    "the run will use {}, overriding the config's {}": "本次运行将使用 {}，覆盖配置中的 {}",
    "this config sets on_error to {}, replacing your choice of {}": (
        "此配置将 on_error 设为 {}，替换了你此前选择的 {}"
    ),
    "the run will use {}, not your earlier choice of {}": "本次运行将使用 {}，而非你此前选择的 {}",
    "Choose a document": "选择文档",
    "XML documents (*.xml *.xml.gz);;All files (*)": "XML 文档 (*.xml *.xml.gz);;所有文件 (*)",
    "Choose a config": "选择配置",
    "Configs (*.yaml *.yml *.json);;All files (*)": "配置 (*.yaml *.yml *.json);;所有文件 (*)",
    "Where to write": "写出位置",
    "{} records": "{} 条记录",
    " of {}": "（共 {}）",
    "{} rows": "{} 行",
    "{} rejected": "{} 条已隔离",
    "part {}": "第 {} 部分",
    # -- settings panel -----------------------------------------------------
    "Default batch size": "默认批大小",
    "How many records the CLI holds before writing. Larger is faster and uses more "
    "memory; the tool warns above the point where that matters.": (
        "CLI 在写出前暂存的记录数。越大越快，内存占用也越大；超过有影响的阈值时工具会给出警告。"
    ),
    "Default output format": "默认输出格式",
    "Default on error": "默认出错策略",
    "Theme": "主题",
    "Follow the system": "跟随系统",
    "Light": "浅色",
    "Dark": "深色",
    "Language": "语言",
    "Switching language rebuilds the window": "切换语言会重新加载窗口",
    "Switch language": "切换语言",
    "A task is still running. Switching language will stop it and reload the window.": (
        "有任务仍在运行。切换语言会停止它并重新加载窗口。"
    ),
    "Switch anyway": "仍然切换",
    "Kept in {}": "保存在 {}",
    # -- batch panel --------------------------------------------------------
    "config file": "配置文件",
    "Add documents…": "添加文档…",
    "output directory": "输出目录",
    "State": "状态",
    "Detail": "详情",
    "No documents queued.": "尚未排队任何文档。",
    "Add one or more XML documents to run them one at a time, each in its own process.": (
        "添加一个或多个 XML 文档，逐个运行，每个文档使用独立进程。"
    ),
    "Each document gets its own output directory.": "每个文档都有自己的输出目录。",
    "Add documents": "添加文档",
    "Remove selected": "移除所选",
    "Retry failed": "重试失败项",
    "Clear finished": "清除已完成",
    "Reset all": "全部重置",
    "Add at least one document to the queue before starting.": (
        "请先向队列添加至少一个文档再开始。"
    ),
    "No jobs are waiting. Use Retry failed or Reset all to run them again.": (
        "没有等待中的任务。可用「重试失败项」或「全部重置」重新运行。"
    ),
    "Choose a config file before starting.": "开始前请先选择配置文件。",
    "Config file not found: {}": "找不到配置文件：{}",
    "Choose an output directory before starting.": "开始前请先选择输出目录。",
    "The output path is a file, not a directory: {}": "输出路径是一个文件而不是目录：{}",
    "source not found: {}": "找不到源文件：{}",
    "None of the queued documents exist on disk.": "队列中的文档都不存在于磁盘上。",
    "cannot create output directory: {}": "无法创建输出目录：{}",
    "{} done, {} failed, {} skipped, {} to go": "完成 {}，失败 {}，已跳过 {}，待运行 {}",
    "exit {}": "退出码 {}",
    "no result": "无结果",
    "waiting": "等待",
    "running": "运行中",
    "done": "完成",
    "failed": "失败",
    "skipped": "已跳过",
    # -- document panel -----------------------------------------------------
    "Open document…": "打开文档…",
    "Recent documents": "最近文档",
    "Remove from list": "从列表移除",
    "Clear list": "清空列表",
    "or drag an .xml or .xml.gz file onto this window": "或将 .xml / .xml.gz 文件拖入本窗口",
    "Open a document": "打开文档",
    "or": "或",
    "not a document: {} (expected an existing {} file)": "不是文档：{}（应为确实存在的 {} 文件）",
    "no document open": "未打开文档",
    "that drop carried no file": "拖入的内容不包含文件",
    "{}  (missing)": "{} （缺失）",
    "{} of these files are not there at the moment. They are kept so you can see "
    "what you had; opening one will say so rather than fail silently.": (
        "其中 {} 个文件目前不在原处。保留它们是为了让你能看到曾打开过什么；"
        "打开时会如实说明，而不是静默失败。"
    ),
    "modified {}": "修改于 {}",
    "unknown": "未知",
    # -- document info ------------------------------------------------------
    "analysis reads the whole document: expect roughly {} min ({} MiB at about {} MiB/s)": (
        "分析会读取整个文档：预计约 {} 分钟（{} MiB，约 {} MiB/s）"
    ),
    "analysis reads the whole document: expect roughly {} s ({} MiB at about {} MiB/s)": (
        "分析会读取整个文档：预计约 {} 秒（{} MiB，约 {} MiB/s）"
    ),
    # -- structure panel ----------------------------------------------------
    "Analyse": "分析",
    "max paths": "路径上限",
    "default": "默认",
    "Stop tracking distinct paths after this many. Off uses inspect's own default. "
    "Hitting the cap is reported in the warnings, never silently.": (
        "到这个数量后不再跟踪新路径。关闭时使用 inspect 自身的默认值。"
        "触顶会在警告中说明，绝不静默。"
    ),
    "no document analysed": "尚未分析文档",
    "filter rows by path…": "按路径筛选行…",
    "Record candidates": "记录候选",
    "Selected candidate": "选中的候选",
    "Namespaces": "命名空间",
    "All paths": "全部路径",
    "Export paths as CSV…": "导出路径为 CSV…",
    "ready to analyse {}": "待分析 {}",
    "no document": "无文档",
    "open a document first": "请先打开文档",
    "analysing…": "正在分析…",
    "inspect failed with exit code {}": "inspect 失败，退出码 {}",
    "{} elements · {} candidates · {} paths": "{} 个元素 · {} 个候选 · {} 条路径",
    "yes": "是",
    "no": "否",
    "[inside {}]": "[位于 {} 内]",
    "no candidate records were found, so there are no namespaces to show": (
        "未发现候选记录，因此没有可显示的命名空间"
    ),
    "the records found use no namespace prefixes": "找到的记录未使用命名空间前缀",
    "rebound prefixes (they mean more than one thing):": "被重定义的前缀（它们代表不止一种含义）：",
    "namespaces used with no prefix:": "未加前缀使用的命名空间：",
    "namespaces used with no prefix": "未加前缀使用的命名空间",
    "see {}": "见 {}",
    "path": "路径",
    "score": "得分",
    "count": "数量",
    "shape consistency": "形状一致性",
    "nested inside": "嵌套于",
    "depth": "深度",
    "children": "子元素数",
    "distinct shapes": "不同形状数",
    "Export paths": "导出路径",
    "child elements": "子元素",
    "attributes": "属性",
    "namespaces": "命名空间",
    "(none)": "（无）",
    "(top level)": "（顶层）",
    "why it was proposed": "入选原因",
    "example values": "示例值",
    "sampling…": "正在采样…",
    "could not be sampled: {}": "无法采样：{}",
    "the sample held no records, so there is nothing to show": "样本中没有记录，无内容可显示",
    "example values (first {} of a sample)": "示例值（样本前 {} 条）",
    "({} record(s) were rejected)": "（{} 条记录被隔离）",
    "occurrences": "出现次数",
    "repeat score": "重复得分",
    "sampling was cancelled": "采样已取消",
    "sampling was interrupted": "采样已中断",
    "sampling failed with exit code {}": "采样失败，退出码 {}",
    # -- fields panel -------------------------------------------------------
    "Record": "记录",
    "record path": "记录路径",
    "From candidate": "来自候选",
    "Fill the record path and the field list from the candidate selected in the "
    "structure panel: its direct children and its attributes.": (
        "用结构面板中选中的候选填充记录路径与字段列表：其直接子元素与属性。"
    ),
    "Add": "添加",
    "Delete": "删除",
    "Move up": "上移",
    "Move down": "下移",
    "Save config…": "保存配置…",
    "field name": "字段名",
    "type": "类型",
    "required": "必填",
    "select a candidate in the structure panel first": "请先在结构面板中选择一个候选",
    "inferring types from a sample…": "正在从样本推断类型…",
    "the sample for type inference failed; every type is string": (
        "类型推断采样失败；所有类型保持 string"
    ),
    "the sample for type inference wrote no rows; every type is string": (
        "类型推断采样没有写出任何行；所有类型保持 string"
    ),
    "types inferred from {} sampled records": "类型由 {} 条采样记录推断",
    "no records were sampled; every type is string": "未采样到记录；所有类型保持 string",
    "no analysis report is available": "没有可用的分析报告",
    "this is a config the CLI accepts — {} fields": "这是 CLI 可接受的配置 — {} 个字段",
    "Pick a candidate in the structure panel and press From candidate, or add a field below.": (
        "请在结构页选择一个候选并点击「来自候选」，或在下方手动添加字段。"
    ),
    "container field(s) {} concatenate descendant text without a separator; "
    "use a leaf path instead": ("容器字段 {} 会把所有子孙文本无分隔符拼接；请改用叶子路径。"),
    "Save config": "保存配置",
    "config saved: {}": "配置已保存：{}",
    # -- preview panel ------------------------------------------------------
    "rows": "行数",
    "How many records to sample, passed to `sample -n`.": "采样多少条记录，传给 sample -n。",
    "nothing sampled yet": "尚未采样",
    "Nothing sampled yet.": "尚未采样。",
    "Press Preview to sample the first rows with the current config. "
    "Nothing is written to your output.": ("点击「预览」用当前配置采样前几行。不会写入你的输出。"),
    "The row limit and the config decide what is sampled.": "采样行数与配置决定采样的内容。",
    "waiting for {} and {}": "等待 {} 与 {}",
    "waiting for {}": "等待 {}",
    "a document": "文档",
    "a config the CLI accepts": "CLI 可接受的配置",
    "ready to preview": "可以预览",
    "{} row(s) shown": "显示 {} 行",
    "the CLI wrote {}": "CLI 写出了 {}",
    "the document ran out before the limit": "文档在达到条数限制前结束",
    "sample failed with exit code {}": "sample 失败，退出码 {}",
    "Sample": "样本",
    "Rejected ({})": "已隔离 ({})",
    "No records were rejected in this sample. Rejections are only collected when "
    "the config sets on_error: quarantine, and only if some record fails to "
    "extract.": (
        "本次样本中没有记录被隔离。只有配置设置 on_error: quarantine 且确有记录提取失败时，"
        "才会收集隔离记录。"
    ),
    # -- results panel ------------------------------------------------------
    "finished — {}": "已完成 — {}",
    "the tool wrote no summary for this run": "本次运行没有写出摘要",
    "this run did not finish": "本次运行未完成",
    "It was stopped before it wrote anything, so there is no output to look at.": (
        "它在写出任何内容之前就被停止，因此没有输出可查看。"
    ),
    "Copy the output path": "复制输出路径",
    "Copy the path of the parts directory": "复制分片目录的路径",
    "Copy the path of the partial output": "复制部分输出的路径",
    "rejected: {}": "已隔离：{}",
    "rejected: {} — see {}": "已隔离：{} — 见 {}",
    "nothing was rejected": "没有记录被隔离",
    "took {}": "用时 {}",
    "written as {}": "写出为 {}",
    "{} row": "{} 行",
    "{} record": "{} 条记录",
    "{} part": "{} 个部分",
    "{} parts": "{} 个部分",
    ", {} rows in them": "，其中 {} 行",
    "The parts it finished are in this directory. It is not the whole run: the "
    "manifest does not say the source was consumed.": (
        "已完成的部分在此目录中。这不是完整的运行：清单并未表明源文件已被完整消费。"
    ),
    "The {} it finished are in this directory{}. It is not the whole run: the "
    "manifest says the source was not fully consumed, so what is here is where it "
    "got to.": (
        "已完成的{}在此目录中{}。这不是完整的运行：清单表明源文件尚未被完整消费，"
        "当前内容即它进行到的位置。"
    ),
    "The output file was started, but the run was stopped before anything was "
    "written to it. The target still holds whatever it held before.": (
        "输出文件已创建，但运行在写入任何内容之前就被停止。目标路径仍保留着之前的内容。"
    ),
    "Part of the output is on disk, {} of it. It is not the finished file: the run "
    "never got to the point of putting it in place, so the target still holds "
    "whatever it held before. Nothing else on the disk was changed.": (
        "磁盘上有一部分输出，共 {}。这不是完成的文件：运行尚未到把它就位的步骤，"
        "目标路径仍保留之前的内容。磁盘上没有其他改动。"
    ),
    "{} bytes": "{} 字节",
    # -- error panel and advice ---------------------------------------------
    "Show the raw output": "显示技术详情",
    "Hide the raw output": "隐藏技术详情",
    "the tool did not say what kind of failure this was": "工具未说明这是哪类失败",
    "the tool called this: {}": "工具将其归类为：{}",
    "Set on_error to quarantine": "将 on_error 设为 quarantine",
    "Copy the path of the complete output": "复制完整输出的路径",
    "Go to the namespace panel": "前往命名空间面板",
    "Go to the field panel": "前往字段面板",
    "Copy the path of the checkpoint": "复制检查点的路径",
    "Show the details": "显示详情",
    "A record did not match the field types you gave": "有记录与你给定的字段类型不符",
    "Setting on_error to quarantine skips the records that fail and keeps the "
    "rest. The run will finish, and the skipped records go to the rejection "
    "log — so the output is complete for every record that matched, and the "
    "ones that did not are accounted for rather than dropped silently.": (
        "将 on_error 设为 quarantine 可跳过失败的记录并保留其余记录。运行会正常结束，"
        "被跳过的记录进入隔离日志 — 因此输出对每条匹配的记录都是完整的，"
        "不匹配的记录也有据可查，而不是被悄悄丢弃。"
    ),
    "The finished file could not be put in place": "完成的文件无法就位",
    "On Windows this usually means the target is open in another program. "
    "Close it and run again. Nothing is lost: the complete output is in the "
    ".tmp file beside the target, and it can be renamed by hand.": (
        "在 Windows 上这通常意味着目标文件正被其他程序打开。关闭它后重新运行。"
        "没有丢失任何内容：完整输出位于目标旁边的 .tmp 文件中，可以手动改名。"
    ),
    "Resuming was refused": "续跑被拒绝",
    "The message below is the answer, and it is not summarised here. The tool "
    "names every component that differs with both values -- the size and "
    "sha256 it recorded beside the ones it found, or the two config hashes -- "
    "and putting that in different words would only lose the numbers. A "
    "checkpoint continues the run it recorded: if the source or the config has "
    "changed since, the parts already written belong to a different run, and "
    "continuing would mix two of them. The other refusal is that there is no "
    "checkpoint in that directory to resume from at all. Either way nothing was "
    "written, so nothing is lost by stopping to look.": (
        "下方消息就是答案，此处不作转述。工具会逐一列出有差异的组成部分及两侧数值 — "
        "它记录的大小与 sha256 对照实际读到的，或两份配置的哈希 — 换一种措辞只会丢掉数字。"
        "检查点只延续它记录的那次运行：若源文件或配置此后有变，已写出的部分属于另一次运行，"
        "继续会把两次混在一起。另一种拒绝是该目录中根本没有可续跑的检查点。"
        "无论哪种情况都没有写入任何内容，停下来查看不会有任何损失。"
    ),
    "A field path uses a namespace prefix the config does not declare": (
        "某个字段路径使用了配置未声明的前缀"
    ),
    "The namespace panel lists the prefixes in scope for the records the "
    "document has, which is what the paths are resolved against — so it is "
    "where the difference is visible: a prefix that is not there is one the "
    "records do not use, and either the path has a typo or the config was "
    "written for a different document. It only has that list once the document "
    "has been analysed; if it looks empty, analyse first.": (
        "命名空间面板列出文档中记录实际使用范围内的前缀，路径正是针对它们解析的 — "
        "差异就在那里可见：列表中没有的前缀就是这些记录不使用的，要么路径写错，"
        "要么配置是为另一个文档写的。该列表只有在分析文档之后才有内容；"
        "若它看起来是空的，请先分析。"
    ),
    "The run stopped before it read any records": "运行在读取任何记录之前就停止了",
    "This is usually the config rather than the document — a path that does not "
    "match, or a namespace prefix the config never declared. The field panel "
    "checks both as you edit, so a config that fails here is one that was changed "
    "after the fact.": (
        "这通常是配置而非文档的问题 — 路径不匹配，或配置从未声明某个命名空间前缀。"
        "字段面板会在编辑时即时检查这两者，所以在这里失败的配置往往是事后被改动过的。"
    ),
    # -- ⑫ job history ------------------------------------------------------
    "History": "历史",
    "When": "时间",
    "Records": "记录数",
    "Time": "耗时",
    "Peak": "峰值",
    "Status": "状态",
    "not recorded": "未记录",
    "report unreadable": "报告不可读",
    "stopped \u2014 no report": "已中断 \u2014 无报告",
    "unknown \u2014 the report could not be read": "未知 \u2014 报告无法读取",
    "unknown \u2014 the run wrote no report": "未知 \u2014 这次运行没写报告",
    "the reason was not recorded": "没有记录原因",
    "no runs recorded yet": "还没有任何运行记录",
    "Runs started from this window or from the command line appear here once they write a "
    "report.": "从此窗口或命令行启动的运行在写出报告后会出现在这里。",
    "Reports on disk are read again, including ones written since.": (
        "重新读取磁盘上的报告，包括之后新写出的报告。"
    ),
    "Resume this job": "续跑这次作业",
    "Forget this directory": "不再记录此目录",
    "Refresh": "刷新",
    "Fill the execution panel with this run so it can be continued. Nothing is "
    "extracted until you press Start there.": (
        "把这次运行填进执行面板，以便继续。在那里按「开始」之前不会提取任何东西。"
    ),
    "Stop listing this directory. The reports on disk are left alone.": (
        "不再列出这个目录。磁盘上的报告不会被删除。"
    ),
    "Read the reports again, including ones written since.": ("重新读取报告，包括此后新写入的。"),
    "This report could not be read, so nothing about the run can be shown: {}": (
        "这份报告无法读取，因此无法显示这次运行的任何信息：{}"
    ),
    "This run was stopped and wrote no report, so nothing is known: {}": (
        "这次运行被中断，没有写下报告，因此无从得知：{}"
    ),
    "This run was stopped, so it wrote no report: there is no count, no time and no "
    "peak to show. Its parts are in {}. Its checkpoint says the source was fully "
    "consumed, so there is nothing to continue.": (
        "这次运行被中断，没有写下报告：没有记录数、没有耗时、没有峰值可显示。"
        "它的分片在 {}。它的 checkpoint 说源文件已全部读完，所以没有可续跑的东西。"
    ),
    "This run was stopped and wrote no report, so there is no count, no time and no "
    "peak to show. Its checkpoint says it did not finish, so it can be continued — the "
    "tool will check that the source and the config still match before it writes "
    "anything.": (
        "这次运行被中断，没有写下报告，因此没有记录数、没有耗时、没有峰值可显示。"
        "它的 checkpoint 说源文件没有读完，所以可以续跑 —— "
        "工具会在写入任何东西之前先核对源文件和配置是否还对得上。"
    ),
    "(read from the checkpoint — this run wrote no report)": (
        "（读自 checkpoint —— 这次运行没有写报告）"
    ),
    "Nothing says whether the source was fully consumed.": (
        "没有任何地方说明源文件是否已全部读完。"
    ),
    "The run was stopped": "这次运行被中断",
    "interrupted": "已中断",
    "A stop is not a failure and nothing is wrong with the document, the config "
    "or the output — the report says so rather than claiming the run failed, "
    "and it records how far it had got. The parts it committed are on disk, and "
    "if it was writing in parts it can be continued from where it left off; if "
    "it was writing a single file, the half-written one is in the .tmp beside "
    "the target and the target still holds whatever it held before. Nothing is "
    "lost either way, which is why this is worth telling apart from the cases "
    "above.": (
        "中断不是失败，文档、配置、输出都没有问题 —— 报告这样说，而不是声称运行失败，"
        "它记录了运行到了哪里。它已提交的分片就在磁盘上；"
        "如果它是按分片写的，可以从停下的地方续下去；"
        "如果它是单文件写的，半写的那个在目标旁边的 .tmp 里，"
        "而目标仍然存着它原来存的内容。两种情况都没有丢失，"
        "这也正是它值得与上面那些情形区分开来说的原因。"
    ),
    "this run is listed here; Resume fills the panel, Start does the work": (
        "这次运行列在这里：「续跑」只是填好面板，真正干活的是「开始」。"
    ),
    "This run did not finish. Continuing it re-reads the source from the beginning.": (
        "这次运行没有完成。续跑会从头重新读取源文件。"
    ),
    "Directory: {}": "目录：{}",
    "Output: {}": "输出：{}",
    "Format: {}": "格式：{}",
    "Record path: {}": "记录路径：{}",
    "Rejected: {}": "已拒绝：{}",
    "Failed with: {}": "失败类型：{}",
    "Parts directory: {}": "分片目录：{}",
    "Records consumed: {}": "已消费记录数：{}",
    "Part size: {}": "每片记录数：{}",
    "The whole source was consumed: {}": "源文件已全部消费：{}",
    "Config fingerprint: {}": "配置指纹：{}",
    "Report: {}": "报告：{}",
    "That run did not stop partway, so there is nothing to continue.": (
        "那次运行并不是半途停止的，所以没有可续跑的东西。"
    ),
    "The config that run used is not remembered, and the report records a "
    "fingerprint rather than a path. Choose a config here to continue it.": (
        "没有记住那次运行用的配置文件，而报告记录的是配置指纹而不是路径。"
        "请在这里选择一个配置来续跑。"
    ),
    "The config that run used, {}, is no longer there.": ("那次运行用的配置文件 {} 已经不在了。"),
    "That report does not say which document it read.": "那份报告没有说明它读的是哪个文档。",
    "That report does not say where its parts are.": "那份报告没有说明它的分片在哪里。",
    "Press Start to continue the run. Nothing has been extracted yet.": (
        "按「开始」以续跑这次运行。目前还没有提取任何东西。"
    ),
    # -- type inference -----------------------------------------------------
    "Infer types from the document": "从文档推断类型",
    "Look at the values in the document and type each field as narrowly as it "
    "can be \u2014 a column of numbers becomes a number rather than text. Untick "
    "it and every field arrives as text, which is lossless and never wrong but "
    "leaves the types for you to set.": (
        "查看文档中的取值，把每个字段尽可能窄地定型 —— 一列数字会变成数字而不是文本。"
        "取消勾选则所有字段都以文本到达：无损且不会出错，但类型要你自己设。"
    ),
    # -- UI-P1 components and navigation ------------------------------------
    "Dismiss": "关闭",
    "Flow": "流程",
    "Scale": "规模化",
    "Assets": "资产",
    "STEP 01 · OPEN DOCUMENT": "步骤 01 · 打开文档",
    "Start with a large document.": "从一份大文档开始。",
    "large document": "大文档",
    "Open an XML file or drop it here. GigaXML streams it in bounded memory.": (
        "打开 XML 文件或将其拖到这里。GigaXML 以有界内存流式处理。"
    ),
    "Drop an XML document here": "将 XML 文档拖到这里",
    "or choose a file from disk — GigaXML streams it without loading it into memory.": (
        "或从磁盘选择文件 —— GigaXML 流式读取，不会把整个文档载入内存。"
    ),
    "Current document": "当前文档",
    "STEP 02 · INSPECT": "步骤 02 · 分析",
    "See what the document is made of.": "看清文档由什么组成。",
    "made of": "组成",
    "Run inspect once and share its report with the rest of the workbench.": (
        "运行一次 inspect，并把报告共享给整个工作台。"
    ),
    "Analysis settings": "分析设置",
    "STEP 03 · FIELDS": "步骤 03 · 字段",
    "Choose what to extract.": "选择要提取的字段。",
    "what to extract": "提取的字段",
    "Pick a candidate, adjust the fields, and save a config the CLI accepts.": (
        "选择候选、调整字段，并保存 CLI 可接受的配置。"
    ),
    "STEP 04 · PREVIEW": "步骤 04 · 预览",
    "See the first rows before you run.": "运行之前先看前几行。",
    "before you run": "运行之前",
    "Sample a few records with the current config. Nothing is written to your output.": (
        "用当前配置采样少量记录；不会写入你的输出文件。"
    ),
    "Sample settings": "采样设置",
    "Sample output": "采样结果",
    "STEP 05 · EXECUTE": "步骤 05 · 执行",
    "Run the extraction.": "运行提取。",
    "extraction": "提取",
    "Start the CLI in the background and watch progress without blocking the window.": (
        "在后台启动 CLI 并观察进度，窗口保持响应。"
    ),
    "SCALE · BATCH": "规模化 · 批量",
    "Run the same job over many documents.": "对多个文档运行同一任务。",
    "many documents": "多个文档",
    "Each document gets its own process and output directory, one after another.": (
        "每个文档使用独立进程与输出目录，依次运行。"
    ),
    "Queue": "队列",
    "ASSETS · HISTORY": "资产 · 历史",
    "Every run leaves a report.": "每次运行都会留下报告。",
    "report": "报告",
    "Read past runs from their reports and continue one that stopped partway.": (
        "从报告读取历史运行，并继续中途停止的运行。"
    ),
    "Runs": "运行记录",
    "SETTINGS": "设置",
    "Make the workbench yours.": "让工作台适合你。",
    "yours": "适合你",
    "Preferences are saved as you change them and take effect immediately.": (
        "偏好设置会随改随存并立即生效。"
    ),
    "Preferences": "偏好设置",
    "Result": "结果",
    "What went wrong": "出了什么问题",
    "Keyboard shortcuts": "键盘快捷键",
    "Ctrl+1…8 switch pages\nCtrl+O open a document\nCtrl+S save the config\nCtrl+Q quit": (
        "Ctrl+1…8 切换页面\nCtrl+O 打开文档\nCtrl+S 保存配置\nCtrl+Q 退出"
    ),
    "background tasks: {}": "后台任务：{}",
    # -- UI-P2 page depth ---------------------------------------------------
    "Recent configs": "最近配置",
    "No recent documents yet": "还没有最近文档",
    "Open a document and it will be listed here for next time.": (
        "打开一个文档后，它会列在这里，方便下次使用。"
    ),
    "No saved configs yet": "还没有保存的配置",
    "Save a config from the Fields tab and it will appear here.": (
        "在「字段」页保存配置后，它会出现在这里。"
    ),
    "config loaded: {}": "已载入配置：{}",
    "Done": "完成",
    "Failed": "失败",
    "Skipped": "已跳过",
    "Waiting": "等待",
    "completed": "已完成",
    "with errors": "有错误",
    "stopped": "已停止",
    "in queue": "排队中",
    "Rows": "行数",
    "Rejected": "已隔离",
    "Elapsed": "用时",
    "read": "已读取",
    "written": "已写出",
    "quarantined": "已隔离",
    "elapsed": "已用时",
    "of {}": "共 {}",
    "Finished": "已完成",
    "Resumable": "可续跑",
    "recorded": "已记录",
    "successful": "成功",
    "can continue": "可继续",
    "Copy report path": "复制报告路径",
    "Actions": "操作",
    "Appearance": "外观",
    "Defaults": "默认导出",
    "Saved": "已保存",
    "Progress log": "进度日志",
    "opened {} (parse check passed)": "已打开 {}（解析校验通过）",
    (
        "Analyse needs a document. Open one on the Document page, then come back "
        "to see its record candidates and namespaces."
    ): ("分析需要先打开文档。请在「文档」页打开一份，再回到这里查看候选记录路径与命名空间。"),
    "Analyse structure": "分析结构",
    "Analysis failed": "分析失败",
    "CLI does the work": "实际工作由 CLI 完成",
    "Changes apply immediately. If a task is still running, you will be asked to confirm first.": (
        "更改立即生效；如有任务正在运行，会先请你确认。"
    ),
    "Choose an input file first.": "请先选择输入文件。",
    "Choose an output directory first.": "请先选择输出目录。",
    "Close a dialog": "关闭对话框",
    "Confirm the focused button": "确认当前焦点按钮",
    "Copied": "已复制",
    "Copy directory path": "复制目录路径",
    "Copy error": "复制错误",
    "Copy link": "复制链接",
    "Copy path": "复制路径",
    "Copy technical details": "复制技术详情",
    "Desktop workbench": "桌面工作台",
    "Dialogs": "对话框",
    "Display language": "显示语言",
    "Document loaded — drop another file or choose one.": "文档已加载 — 可拖入或选择另一份文档。",
    "Files": "文件",
    "Go to Fields": "前往字段",
    "Interface language": "界面语言",
    "Metadata read — run Analyse to verify well-formedness.": (
        "已读取元数据 — 请运行「分析」校验其格式是否正确。"
    ),
    "License": "许可",
    "Next page": "下一页",
    "Not checked yet": "未校验",
    (
        "Open a document on the Document page, or type a source path below. "
        "The extraction runs in the CLI child process."
    ): ("请在「文档」页打开文档，或在下方手动填写源路径。提取在 CLI 子进程中运行。"),
    "Open a document to analyse": "先打开一份文档再分析",
    "Open a document to run the extractor": "打开文档以运行提取",
    "Output directory": "输出目录",
    "Pages": "页面",
    "Parse check failed": "解析校验失败",
    "Parse check passed": "解析通过",
    "Preview failed": "预览失败",
    "Python": "Python",
    "Quit": "退出",
    "Retry": "重试",
    "Row actions": "行操作",
    "Row {}: {}": "第 {} 行：{}",
    "Save the config": "保存配置",
    "Scroll inside this table to see every candidate; click a row to inspect it.": (
        "可在表格内滚动查看所有候选；点击一行查看详情。"
    ),
    "Switch pages": "切换页面",
    "The analysis runs in the CLI child process, never in this window.": (
        "分析在 CLI 子进程中运行，绝不在本窗口内解析文档。"
    ),
    "This failure is classified as: {}. Expand the technical details for the original error.": (
        "该失败被归类为：{}。展开「技术详情」可查看原始错误。"
    ),
    "Version": "版本",
    "You can also fill in the source and output paths by hand.": "也可以手动填写源路径与输出路径。",
    "analysis failed": "分析失败",
    (
        "duplicate field name(s): {}; a config stores fields by name, so a later "
        "field would replace an earlier one"
    ): ("字段名重复：{}；配置以字段名为键，后面的字段会覆盖前面的字段。"),
    "field name cannot be empty": "字段名不能为空",
    (
        "field name “{}” is duplicated; rename this row or the other one"
    ): "字段名“{}”重复；请重命名本行或另一行",
    "field name “{}” is already used by row {}": "字段名“{}”已被第 {} 行使用",
    "field path cannot be empty": "字段路径不能为空",
    "field path is not valid; check for a leading slash, an empty segment or unsupported XPath": (
        "字段路径无效：请检查是否以斜杠开头、包含空段或使用了不支持的 XPath。"
    ),
    "metadata read: {} — run Analyse to verify": "已读取元数据：{} — 请运行「分析」校验",
    "no fields yet: add at least one field": "还没有字段：请至少添加一个字段",
    "parse check failed: {} — metadata read, see Structure for details": (
        "解析校验失败：{} — 已读取元数据，详情见「结构」页"
    ),
    "row {}: {}": "第 {} 行：{}",
    "sample failed": "采样失败",
    "the field table is not valid yet: {}": "字段表尚未通过校验：{}",
    "the record path is required": "请填写记录路径",
    "this row is not valid": "这一行无效",
    "type “{}” is not supported": "类型“{}”不受支持",
    "configuration file could not be read": "配置文件读取失败",
    "field path error": "字段路径错误",
    "record path error": "记录路径错误",
    "field type mismatch": "字段类型不匹配",
    "a required field is missing": "缺少必填字段",
    "output could not be written": "输出写入失败",
    "checkpoint error": "检查点错误",
    "the run was interrupted": "运行被中断",
    "input could not be read": "输入读取失败",
    "a security policy refused this": "安全策略拒绝",
    "schema error": "Schema 错误",
    "analysis error": "分析错误",
    "system file access error": "系统文件访问错误",
    "permission denied": "权限不足",
    "file not found": "找不到文件",
}

_TABLES: dict[str, dict[str, str]] = {"zh": ZH}

#: The language in effect. Module state rather than a parameter, because every call site
#: is "put this text on a widget while building the window", and threading a language
#: through every construction signature would make each panel's test wear the mechanism
#: instead of the panel. The window sets it once, from the stored settings, before it
#: builds anything.
_current: str = FALLBACK_LANGUAGE


def set_language(language: str) -> None:
    """Select the language the :func:`tr` table is read from.

    An unknown value falls back to English rather than raising: a settings file written by
    a newer build, or by hand, must not be able to stop the window opening -- the same
    reasoning that makes every stored setting coerce to its default.
    """
    global _current
    _current = language if language in _TABLES else FALLBACK_LANGUAGE


def current_language() -> str:
    """The language :func:`tr` is currently translating into."""
    return _current


def tr(text: str) -> str:
    """The display text for ``text`` in the current language.

    The fallback is the identity: no table for the language, or no entry for the string,
    and the English text comes back unchanged. That is deliberate -- an untranslated
    string is a reading inconvenience, while a blank label or a symbolic key is a broken
    interface, and the identity rule makes only the first possible.
    """
    return _TABLES.get(_current, {}).get(text, text)
