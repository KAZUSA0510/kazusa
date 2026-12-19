# 调用规格与证据说明

## 最小示例

在含 `SKILL.md` 的目录中执行。仅示范，输入、输出均为合成示例。

```sh
python scripts/fig.py scan examples/example.csv
python scripts/fig.py draw examples/panel.json demo
python scripts/fig.py verify demo
python demo/code/fig.py draw demo/recipe.json rerun
```

`examples/example.csv` 中 `sample` 是观测编号，`material` 是类别，`reading` 为厚度（mm），NA 表示缺测。第 6 条不参与本图。预期图件 `demo/figure.pdf`、`figure.svg` 和 `figure.png`，图注 `caption.md`。两个点为 Glass（n=3，5 mm）和 Resin（n=2，7 mm），上下各一倍样本标准差 1、约 1.414 mm。`marks.json` 中第二个点回指记录 4、5。复跑目标使用新的空目录。示例不代表任一正式案例。

## 运行条件

使用 Python 3.10+，建议在可写虚拟环境中从 PyPI 安装 `python -m pip install "numpy>=1.23" "matplotlib>=3.6" "Pillow>=9.1"`。仅 `ci95` 另需 `scipy>=1.9`。扫描与只读 SQL 依赖标准库。无图形界面也可运行，缓存不可写时令 `MPLCONFIGDIR` 指向工作目录下的可写子目录。评测环境优先使用已有包，无法安装时保留表格与代码，使用可用工具绘图或说明缺口。默认字体为 Matplotlib 自带的 DejaVu Sans。中文用本机已安装且覆盖所需字符的字体，例如 Noto Sans CJK SC，按字体授权使用。资源不含二进制字体或外部数据。

## 面板参数

每幅图一份 UTF-8 JSON，路径相对规格文件。沿用 [示例](../examples/panel.json) 的格式。最小散点规格如下，字段名、单位、来源和说明均为示意。

```json
{
  "file": "measurements.csv",
  "check": {"file":"measurements.sqlite","table":"observations"},
  "kind": "scatter", "x": "time", "y": "value", "group": "batch",
  "units": {"time":"s","value":"mV"},
  "labels": {"time":"Time","value":"Signal","batch":"Batch"},
  "title": "Signal by sampling time",
  "purpose": "Compare batches without assuming a continuous trajectory.",
  "source": "Example instrument log and dictionary, table observations"
}
```

| 参数 | 含义 |
|---|---|
| `file` | CSV、TSV、平面 JSON 数组、JSONL 或 SQLite（.sqlite、.sqlite3、.db、.db3）。表格默认 UTF-8 含可选 BOM，可用 `encoding`、`sep`；无表头时才给 `header` 数组。禁止用宽松解码吞掉字符。 |
| `table` 或 `sql` | 数据库二选一。前者取整个表，后者为一个只读 SELECT / WITH。查询要指定稳定排序并保留主键，关联明确一对多关系。快照记录号按当前读取次序，从 1 开始，不等同物理行号。 |
| `check` | 第二源，语法同上。默认比主表所有列，可用 `map` 指定主字段到第二源字段的一对一映射。绘图量按十进制数比较。`check.numeric` 数组可显式列出映射中的其他测量列名（主表名），空数组关闭额外推断。省略时对一侧有数值类型且可完整解析的列做保守推断。保护指定主键、组别和有前导零的文本代码。核查 `inferred_numeric`，`exact_text_equal` 与 `equal` 分开记录文本与规范化结果。结果只适用于映射列。 |
| `title`、`purpose`、`source` | 必填的简短标题、图要回答的问题和来源定位。`panel` 可标 A/B 等。`lang` 为 en 或 zh，控制图注模板。`labels` 为展示名，`units` 必须来自字典。无单位和未说明单位要分清。 |
| `id`、`missing`、`ranges` | 可选主键、缺失码数组、字段到 [下限,上限] 的映射（null 为单侧不限）。空白和 null 缺失，数值解析失败或非有限数逐条记录。本图字段完整才纳入，分组标签两端的空白被去除并留痕。范围仅警告，IQR 异常仅标记。需要不同的排除或插补规则时先单独预处理。 |
| `group`、`order` | 分组列和指定的全组顺序（按字符串）。默认按首次出现，颜色结合形状或线型。类别过多时分面并保持映射一致，勿静默截取前几类。 |
| `width_mm`、`height_mm`、`dpi`、`font` | 默认 178 × 110 mm，矩阵默认高 133 mm，360 dpi。按目标刊物调整，单栏可先试 89 × 76 mm。字体写已安装的 family。 |

| `kind` | 参数和统计含义 |
|---|---|
| scatter | `x,y` 连续量，可加 `group`。原位保留重叠点，核对相同坐标频数。 |
| line | `x,y`，组内按 x 升序。仅连续或有序且每点唯一的序列，缺口断线。`xscale` 可为 date（YYYY-MM-DD，计算按 1970 起天数）；本类和散点支持 `xscale` 或 `yscale` 为 log（底 10，严格正）。 |
| box | `group,y`。线性插值四分位数，须到 1.5 IQR 界内最远值，显示界外点。组数多于 14 时分面。 |
| interval | `group,y,error`。`sd` 为样本标准差，`sem` 为 SD/√n，`ci95` 用双侧 t 区间，`none` 仅均值，`iqr` 为中位数与 Q1、Q3。单观测不画方差型区间。先确认独立性、抽样分布和分析单位，重复测量另行计算。 |
| hist | `x`，可选 `bins` 为箱数或覆盖全范围的等宽边界。默认 NumPy auto，区间左闭右开，末箱包含右端点，频数轴从零开始。 |
| corr | `columns` 为 2–18 个数值列。使用共同完整观测的 Pearson r，固定色标 −1 至 +1，格内注数值。排除编码类别、ID 和常量。若要求秩相关或成对删除，按要求另算。 |

## 需要额外处理时

若要求核对数据库的组计数、均值或极值，先确认表名与列类型。下面是可替换的查询示例，需按字典显式处理缺失码与过滤条件。SQLite 对非数字文本取 AVG 可能改变分母，混合类型先看 `typeof` 分布。保存原始 SQL、执行结果和对应脚本。

```sql
SELECT batch, COUNT(*) AS n_rows, COUNT(value) AS n_measured,
       MIN(value) AS lo, AVG(value) AS mean_value, MAX(value) AS hi
FROM observations GROUP BY batch ORDER BY batch;
```

宽表重塑须保留主键、源记录号、源列名、原始值及对应单位。仅多个同量纲测量列才可共用 y。若同一人或样本有多次测量，独立样本数按实体核算。日期时间超过“日”的精度时，先统一时区，派生带单位的相对时间，保留原始时刻。不能把不规则采样改画成等间隔。

若存在多个输入版本，先将来源说明中的版本标识与快照指纹、观测键和实际值一起核对。判定“同一张表”的依据应覆盖可比完整字段和重复次数。无法判断时保留两方，列明差异对统计和图的影响。逐行定位优先用主键，不能把两边读取次序当作同一 ID。

## 扩展与核查

- `snapshot.jsonl` 保留源字段，`source.json` 记原始文件指纹、字段概况和规则。`clean.json` 中 row 指向快照，v 是本图数值。`issues.csv` 每行一个事件，不能用事件数替代剔除行数。`statistics.csv` 为每组每字段统计，`marks.json` 中 x/y 是数据坐标或从零开始的组/矩阵位置，rows 是贡献记录号。`comparison.json` 标明核对字段和双方差额。保留原始文件引用，预处理需另交脚本、SQL、原始快照或授权定位、行号映射与变更记录。
- `audit.json` 给出实际范围、渲染检查、版本、文件指纹和需复核项。`verify` 用本次快照重建图元，以第二种实现复算统计量，检查清洗行号与图元的对应关系，再从 SVG 读取图元坐标或热图像素并核对文件指纹。它无法单独判断选错了变量或单位。`recipe.json` 和 `code/` 复绘此图，不自动重跑上游查询。自定义计算也要保存随机种子、依赖、执行入口和日志。
- 另制复合图时固定面板顺序和系列字典，同量纲可共轴，异量纲用独立分面；频数或柱长从零开始。指定显著性先报告比较对象、单位、检验、假设、效应量、区间、精确 p 值和多重校正，再画标记。显微图比例尺必须有像素标定。保留轴、图例和标注的映射表，用 Matplotlib 实际 artist 读回点、误差棒、条高或色限。重做检查，不能拿旧图的凭据证明新图。
- 字体缺失时用已安装字体或经核对的译名并保留映射。预览仔细检查角标、负号、汉字、刻度和图例。密集图分面、缩短标签或增加尺寸，别无限缩小字号。`gray.png` 只用于校样。文件写入失败先检查新目录和权限，查询失败留错误文本，缺列时返回字典核查项。软件无法运行要明示，避免写出虚假完成状态。
