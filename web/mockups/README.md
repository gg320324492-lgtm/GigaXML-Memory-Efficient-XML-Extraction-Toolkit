# GigaXML Web Workbench — 版型探索

纯静态 HTML 版型（不接后端、不接 CLI），用同一套假数据覆盖同一套页面骨架：
步骤条 + 打开文档 + 分析结构 + 字段配置 + 预览 + 导出 + 运行（含内存曲线）+ 历史记录。

## 第一轮（已淘汰）

| 文件 | 方向 | 特征 |
|---|---|---|
| `a-lab-instrument.html` | A · 深色「实验室仪表」 | 近黑底、等宽字体为主、青绿色强调、发光曲线与状态点 |
| `b-editor-light.html` | B · 浅色「编辑器」 | 白底、左侧步骤导航、青绿色只在关键处出现，pgAdmin / DBeaver 气质 |
| `c-product-narrative.html` | C · 深色「产品叙事」 | 大留白、大标题衬线感、青绿色渐变曲线、现代产品界面 |

用户选定 **B（浅色编辑器）** 方向，A / C 淘汰，保留作参考。

## 第二轮：B 方向的 4 个变体

| 文件 | 方向 | 特征 |
|---|---|---|
| `b1-classic-desktop.html` | B1 · 经典桌面工具 | 标题栏 + 菜单栏 + 图标工具栏 + 左侧步骤导航 + 右侧属性检查器 + 底部状态栏，三栏紧凑布局，pgAdmin / DBeaver / Access 气质 |
| `b2-modern-light.html` | B2 · 现代浅色 SaaS | 无桌面外壳：顶部品牌栏 + 横向步骤标签 + 圆角卡片 + 柔和阴影，留白更多，Linear / Vercel 浅色气质 |
| `b3-vscode.html` | B3 · 编辑器工作区 | VS Code 风：左侧活动栏图标 + 侧栏步骤树 + 顶部标签页 + 面包屑 + 底部停靠输出面板 + 青绿色状态栏 |
| `b4-spreadsheet.html` | B4 · 表格工作台 | Excel / WPS 风：Ribbon 工具栏 + 名称框 / 公式栏 + 带列标行号的网格 + 底部工作表标签，数据工具感最强 |

## 第三轮：C 方向的亮色变体

用户选定 **C（产品叙事）的样式，但改成亮色**。四个变体共用 C 的版式（大衬线标题、大留白、胶囊步骤条、圆角卡片、渐变曲线），只换配色与质感：

| 文件 | 方向 | 特征 |
|---|---|---|
| `c1-light-narrative.html` | C1 · 亮色产品叙事 | 白底 + 青绿→蓝渐变、圆角白卡片、柔和阴影，C 的直接亮色版 |
| `c2-warm-paper.html` | C2 · 暖白纸感 | 米白纸底 + 墨色文字、墨色胶囊/按钮、细线边框，杂志/年报气质 |
| `c3-soft-glass.html` | C3 · 浅色玻璃拟态 | 柔和青/蓝/紫渐变光背景 + 半透明毛玻璃卡片 + 渐变描边，最梦幻 |
| `c4-editorial-gallery.html` | C4 · 极简画廊 | 近白底、超大衬线标题、极细边框、几乎无阴影，最克制高级 |

## 查看

直接用浏览器打开任一文件，或：

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory web/mockups
# http://127.0.0.1:8765/b1-classic-desktop.html
```

页面支持 hash 直达：`#open` `#structure` `#fields` `#preview` `#export` `#run` `#history`。
加 `?static=1` 可关闭动画（用于截图）。

C1–C4 四个亮色变体支持：
- **中英文切换**：右上角 `EN / 中` 按钮，或 `?lang=en`；选择记在 localStorage。
- **亮暗色切换**：右上角 `☾ / ☀` 按钮，或 `?theme=dark`；选择记在 localStorage。
- 标题里的艺术字（斜体渐变）用 `display:inline-block` + 内边距与相邻文字隔开，避免遮挡/错位。

## 同一份假数据

- 文档：`catalog-2026.xml`，`D:\exports\catalog-2026.xml`，4.05 GiB（4,142.72 MiB），11,915,264 条记录
- 记录路径：`/catalog/products/product`
- 字段：`id`(`@id`)、`type`(`@type`)、`name`、`category`、`price`、`manufacturer`(`manufacturer/name`)
- 运行：8,102,379 / 11,915,264（68.0%），41,856 rec/s，峰值 33.7 MiB，相对基线 +5.06 MiB
- 内存曲线数据点（MiB）：33.2, 33.4, 33.5, 33.6, 33.7, 33.6, 33.7, 33.7, 33.6, 33.7, 33.7, 33.7
- 历史：catalog-2026（ok）、orders-2026（ok）、pubmed-2026（ok，12 rejected）、wikipedia-2026（interrupted，可续跑）
