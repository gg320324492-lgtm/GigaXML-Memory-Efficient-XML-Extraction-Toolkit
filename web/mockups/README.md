# GigaXML Web Workbench — 版型探索

三个纯静态 HTML 版型（不接后端、不接 CLI），用同一套假数据覆盖同一套页面骨架：
步骤条 + 打开文档 + 分析结构 + 字段配置 + 预览 + 导出 + 运行（含内存曲线）+ 历史记录。

| 文件 | 方向 | 特征 |
|---|---|---|
| `a-lab-instrument.html` | A · 深色「实验室仪表」 | 近黑底、等宽字体为主、青绿色强调、发光曲线与状态点、工程感强 |
| `b-editor-light.html` | B · 浅色「编辑器」 | 白底、左侧步骤导航、青绿色只在关键处出现，pgAdmin / DBeaver 气质 |
| `c-product-narrative.html` | C · 深色「产品叙事」 | 更大留白、大标题衬线感、青绿色渐变曲线、现代产品界面 |

## 查看

直接用浏览器打开任一文件，或：

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory web/mockups
# http://127.0.0.1:8765/a-lab-instrument.html
```

页面支持 hash 直达：`#open` `#structure` `#fields` `#preview` `#export` `#run` `#history`。
加 `?static=1` 可关闭动画（用于截图）。

## 同一份假数据

- 文档：`catalog-2026.xml`，`D:\exports\catalog-2026.xml`，4.05 GiB（4,142.72 MiB），11,915,264 条记录
- 记录路径：`/catalog/products/product`
- 字段：`id`(`@id`)、`type`(`@type`)、`name`、`category`、`price`、`manufacturer`(`manufacturer/name`)
- 运行：8,102,379 / 11,915,264（68.0%），41,856 rec/s，峰值 33.7 MiB，相对基线 +5.06 MiB
- 内存曲线数据点（MiB）：33.2, 33.4, 33.5, 33.6, 33.7, 33.6, 33.7, 33.7, 33.6, 33.7, 33.7, 33.7
- 历史：catalog-2026（ok）、orders-2026（ok）、pubmed-2026（ok，12 rejected）、wikipedia-2026（interrupted，可续跑）
