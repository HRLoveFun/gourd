---
name: stock-cycle
description: 输入 6 位 A 股代码（指数加 `--index`，如 000985 中证全指），生成一张「周期复盘」信息图 PNG：自动抓取行情/财报/股本或中证指数官方行情与 PE，让 AI Agent 联网检索各阶段重大事件并总结 ★ 核心观点，输出 3200×1800 的图——左轴前复权股价/指数点位（季度 K 线，黑色空心涨/实心跌）、右1轴动态市盈率、右2轴近四季平均每股归母净利润/指数每点盈利柱，三轴线性等差刻度且 0 轴对齐，带阶段色带、极值数字标注、底部结论条与脚注。当用户说「用 stock-cycle 画 600519」「用 stock-cycle 画中证全A」「给 000858 做个周期复盘图」「画个股估值与盈利复盘长图」时使用。不适用于港股/美股/ETF/可转债，也不适用于只要行情数字、纯技术分析或短线择时。
metadata:
  version: "1.11.0"
---

# stock-cycle

> A 股个股与中证指数周期复盘信息图生成器。本文件是唯一规范；脚本可独立运行，AI 联网撰写 ★ 观点是可选增强（`--notes` 注入）。

## 用途

**接口摘要**：接受 6 位 A 股代码或中证指数代码（加 `--index`，可选 AI 总结的 `notes.json`），产出 3200×1800 的 PNG 周期复盘信息图与元数据 JSON。

把一只 A 股从 2000-01-01 至今的「股价、估值、盈利」三条线画在同一张图上，并用阶段色带、极值标注与每阶段 ★ 核心观点说明一轮周期里到底赚了业绩还是亏了估值：

- 数据侧：前复权季度 K 线 + 年末/季末动态市盈率 + 近四季平均每股归母净利润柱（单季滚动 4 季均值）
- 研究侧：按四阶段（或自动分段）联网检索重大事件、政策、业绩拐点，写成 ★ 核心观点框；候选素材不足时回退自动数据文案
- 版式侧：阶段色带与标签、极值纯数字标注、★ 框透明无框且落在对应阶段空白区（零重叠）、底部核心启示条与两行脚注

## 文件结构

```
stock-cycle/
├── SKILL.md                  本文件：流程、口径、版式约束、注意事项
├── references/SOURCES.md     MLA 引用、数据源、healthcheck 与使用事件
└── scripts/stock_cycle.py    唯一脚本：抓数 → 计算 → 排版 → HTML → 无头 Chrome 导出 PNG
```

运行时产物（不入库，均在 `scripts/../.cache/` 下）：

```
.cache/
├── echarts.min.js            首次运行自动从 CDN 下载（约 1MB）
├── <code>/raw.json           行情/财报/股本缓存（可 --refresh 重抓）
├── <code>/notes.json         AI 总结的 ★ 文案（比赛自定义位置，手动传给 --notes）
└── IDX<code>/{raw,notes}.json  指数模式缓存与 AI 文案
```

## 输入

| 项目 | 说明 | 是否必需 |
| --- | --- | --- |
| 6 位代码 | 个股如 `600519`、`000858`、`300750`（自动补 sh/sz/bj 前缀）；中证指数如 `000985` 须配合 `--index` | 是 |
| `--index` | 中证指数模式：改用中证指数官方行情 + 滚动市盈率（如 `000985 --index` 画中证全A/中证全指） | 否 |
| `--notes notes.json` | AI 联网总结的每阶段副标题与 ★ 观点文案 | 否（不给则用自动数据文案） |
| `--out DIR` | 输出目录，默认当前目录 | 否 |
| `--name 名称` | 覆盖股票简称（默认取东财简称） | 否 |
| `--refresh` | 忽略缓存重抓行情与财报 | 否 |
| `--prepare` | 只抓数并输出阶段事实 JSON，不渲染 | 否 |
| `--keep-html` | 保留中间 HTML，供调试 | 否 |

`notes.json` 结构（`**加粗**` 会转 `<em>`，其余 HTML 转义）：

```json
{
  "stages": [
    {"from": 2002, "sub": "阶段副标题（≤12 字）", "lines": ["第 1 行", "第 2 行", "第 3 行", "第 4 行", "→ 结论"]}
  ],
  "sources": [{"title": "…", "url": "https://…", "date": "YYYY-MM"}]
}
```

- `from` 与 `--prepare` 输出的阶段起始年一致；匹配不到时按 `index`（1 起）或数组顺序；缺 `lines` 的阶段自动回落自动文案
- `lines` 2–6 行（脚本取前 6 行），建议 4–5 行、每行 ≤18 全角字宽；行越高越难找到空白区
- 所有数字必须取自 `--prepare` 的 `stage_facts`；定性事件须有可靠来源；禁止买卖建议、目标价、收益承诺

## 输出

| 产出 | 位置 | 说明 |
| --- | --- | --- |
| PNG | `<out>/{名称}_周期复盘_三序列单图_{起}-{止}.png` | 白底 1600×900 CSS px ×2 = 3200×1800，约 250–650 KB |
| 元数据 JSON | stdout | `title/start/end/span_years/pe_now/pe_med/pe_last_valid/eps_ttm_now/bars/zero_y/axis_map/stars_in_blank/ext_labels_no_overlap/ext_labels/ai_notes/stage_facts/png` |
| 阶段事实 | `--prepare` 的 stdout | `stages[]`：`from,to,pe_min,pe_max,pe_start,pe_end,price_start,price_end,price_change_pct,eps_avg_start,eps_avg_end,eps_avg_change_pct,verdict,auto_sub,auto_lines` |

退出码：0 成功 / 非 0 报错并打印原因（参数错误、无行情、无 Chrome、notes 文件缺失等）。

## 依赖

- 运行时：Python 3.10+（仅标准库）、`curl`
- 浏览器：本机 `Google Chrome` / `Chromium` / `Microsoft Edge`（无头截图）；可用环境变量 `CHROME_PATH` 指定
- 网络：腾讯财经日线、东方财富数据中心、ECharts CDN（首次下载 `echarts.min.js` 后走本地缓存）
- 可选：`ECHARTS_JS` 指向本地 `echarts.min.js`（离线/内网）
- AI 联网检索需宿主 Agent 的 `WebSearch` 或研究子 Agent 可用；不可用时用自动文案兜底并在交付中说明
- 无第三方 Python 包；不需要任何密钥

## 使用方法

从仓库根目录执行（把 `<code>` 换成 6 位代码）：

```bash
# 1) 取数 + 输出阶段事实（不渲染，缓存命中 <1s）
python3 skills/stock-cycle/scripts/stock_cycle.py 600519 --prepare > /tmp/facts.json

# 2) 让 AI Agent 按 facts.json 检索并写 notes.json，例如 .cache/<code>/notes.json
#    然后把 notes 注入渲染（缓存命中约 10s 出图）
python3 skills/stock-cycle/scripts/stock_cycle.py 600519 --out "$PWD" \
  --notes skills/stock-cycle/.cache/600519/notes.json

# 只用数据自动文案（不联网写观点）
python3 skills/stock-cycle/scripts/stock_cycle.py 600519 --out "$PWD"

# 忽略缓存重抓（接口限流时隔 1–2 分钟重试）
python3 skills/stock-cycle/scripts/stock_cycle.py 600519 --out "$PWD" --refresh

# 中证指数模式：中证全A/中证全指（000985），notes 放在 .cache/IDX000985/
python3 skills/stock-cycle/scripts/stock_cycle.py 000985 --index --prepare
python3 skills/stock-cycle/scripts/stock_cycle.py 000985 --index --out "$PWD" \
  --notes skills/stock-cycle/.cache/IDX000985/notes.json
```

Agent 加载本技能后按四步走，不要跳步：

1. **取数**：运行 `--prepare`，拿到 `stages[]`。
2. **研究**：按阶段用 `WebSearch`（`mode: "deep"` 一句话意图即可）检索宏观/行业周期、公司事件、政策监管、业绩拐点；产出 `notes.json`（副标题 + 4–5 行观点 + 末行 `→ 结论` + `sources`）。
3. **渲染**：`--notes` 注入出图；核对返回 JSON 的 `ai_notes.stages_from_ai` 是否等于 notes 覆盖段数、`stars_in_blank` 与 `ext_labels_no_overlap` 是否均为 `true`。
4. **交付**：附上 PNG、关键数字、每阶段一句观点依据 + 来源（标题/媒体或机构/日期/链接）。

### 定稿版式与口径（改脚本前必读）

- **时间窗口**：固定 `2000-01-01` 至最新交易日（2000 年后上市的自上市首日起算，如 300750 自 2018-06）。`build_model` 先截断 `dates` 再算所有指标；送转计数只算 2000 年后；柱子只画落在窗口内的季度。
- **阶段划分**：按窗口年数：≥12 年 4 段、≥6 年 3 段、≥3 年 2 段、否则 1 段；宽度 `ceil(年数/段数)`，边界对齐 1 月 1 日（2000–2026 共 27 年 → 4×7：2000–2006 / 2007–2013 / 2014–2020 / 2021–2026）。
- **固定轴映射（不得互换）**：**左轴＝前复权股价**（黑色刻度，季度 K 线：涨＝白底黑框空心、跌＝黑色实心，影线与最高价标注同黑）；**右1轴＝动态市盈率**（蓝色刻度、蓝折线与中位虚线）；**右2轴＝近四季平均每股归母净利润**（钢蓝刻度与钢蓝柱）。
- **三轴线性等差刻度 + 0 轴对齐**：步长 `nice_step(span/5)` ∈ `1/2/2.5/5×10^k`，正轴 `0..ceil(max/step)*step`；三轴 0 轴共用 `ZERO_Y = GT+TOP_PAD+H_POS`（无负值 `H_NEG=0` 时 `=PLOT_B`；有负 EPS 时按正/负步数比分配上下带并画贯穿图面的 0 轴）。代码 `assert` 校验三轴刻度均含 `(0, ZERO_Y)`，`meta.zero_y` 记录。轴刻度用 HTML 绝对定位叠加：左轴标签在主图外侧（`GL-9-58` 右对齐），右1/右2 依次在 `GL+PLOT_W+9` / `+73`。刻度显示绝对数值，不写「双对数」。
- **等比前复权**：腾讯后复权 OHLC × k（k 使最后一日前复权价＝不复权价）。腾讯/东财「前复权」是减法口径，高分红长周期股（茅台）早期变负，禁用。
- **动态市盈率**：总市值（不复权收盘 × 当期总股本）÷（最新已披露报告期归母净利润 × 4 ÷ 已过季度数）；归母净利润 ≤0 → `pe=None` 断线。2009 年及以前东财 `NOTICE_DATE` 有整年偏移：用报告期后 5–135 天判断有效性，否则按法定披露截止日对齐。
- **近四季平均每股归母净利润（柱）**：单季归母净利（本期累计 − 上期累计）÷ 期末总股本，连续 4 个季度取算术平均（≈TTM÷4），每季度一根；严格连续 4 季才生成柱（茅台首柱 2002Q4）。柱用 `renderBar` 自绘，从 0 基线画到柱端。
- **★ 核心观点框**：透明底、无边框（`background:transparent;border:none`），仅文字；4px 栅格占用图把 PE 折线、K 线、EPS 柱、文字标签、PE 中位线、0 轴、阶段分界线全部栅格化，在所属阶段带内按多档字号（11.0→9.2px）搜索**占用总和为 0** 的矩形，零重叠放置；`TOP_PAD=150` 预留顶部空白带。极端密集才退化为最小占用并把 `stars_in_blank` 置 `false`。
- **极值标注（v1.11 零重叠避让）**：PE 最高/最低、股价最高（盘中最高价）**只写纯数字**（如 `106.21`、`9.97`），不带文字与日期；**高点标签在上方、低点标签在下方**。ECharts 圆点不挂 label，数字由 Python 生成 `.xlabel` HTML 绝对定位元素；4px 占用图先栅格化墨迹，再按「股价高点 → PE 高点 → PE 低点」顺序，在所属上/下方搜索与已放极值标签及 PE 中位标签**零重叠**、尽量避开曲线、不越出主图的候选位置（横向错开或纵向叠放）。最终矩形写回障碍框供 ★ 框避让，`meta.ext_labels_no_overlap=true` 为交付校验项。
- **图例与脚注**：图例三行写明「前复权股价（季度 K 线，元，左轴·绝对坐标）｜动态市盈率（倍，右1轴·绝对坐标）｜近四季平均每股归母净利润（元，右2轴·绝对坐标）」；脚注写明三轴线性等差、0 轴对齐、x 轴自然年等距且年份逆时针 90°、PE/柱口径、柱数与区间、数据来源与免责声明。
- **底部核心启示条**：PE 与 EPS 用 TTM/年化口径做长期分解（不把单季柱和 TTM 混在一起）；亏损股 PE 写「亏损断线（末值 x× @ YYYY-MM）」，EPS 转亏写「由盈转亏」。
- **指数模式（`--index`，v1.10）**：数据源换为中证指数官方 `csindex.com.cn/csindex-home/perf/index-perf`（日度 OHLC + 字段 `peg`＝官方 PE TTM），全历史一次取回、缓存 `.cache/IDX<code>/raw.json`。三轴映射自动切换为「左轴＝指数点位（不复权季度 K 线）／右1轴＝指数滚动市盈率（TTM）／右2轴＝指数每点归母净利润（TTM）＝点位÷PE，季度柱取当季日度均值」；官方 PE 自 2011-06-28 起披露，故窗口自首个有效 PE 日起算，保证三序列全区间有数据（中证全指 000985 即 2011-06-28 起）。图例、脚注、轴标签与极值标注随模式切换文案；★ 零重叠避让与线性共零轴算法不变。不加 `--index` 时 `000985` 会被当成深市个股「大庆华科」。

## 注意事项

- **改脚本/版式前先读本文件「定稿版式与口径」**，不要把已经定稿的约束改回去：三轴 0 轴对齐、线性等差刻度、左轴外侧标签、黑色 K 线、★ 框无边框透明、极值纯数字 + 高点上/低点下 + 极值标签互不重叠。
- **数据坑**：腾讯不复权偶缺单日（如 2007-09-04）/ 仅最新一日不复权：日期取两者并集，缺行用最近复权因子补齐；腾讯前复权减法口径不可用；`web.ifzq.gtimg.cn` 高频会被 WAF 限流，主用 `proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get` 每页 640 向前翻页，备用域名兜底；东财 `RPT_F10_EH_EQUITY` 排序字段是 `END_DATE`；东财 `RPT_LICO_FN_CPD` 2009 年前公告日偏移。
- **实现坑**：ECharts 原生 `candlestick` 在 value x 轴下 `encode` 不稳，K 线与柱都必须 custom series（`renderItem`），且 `yAxisIndex` 指向隐藏 value 轴；数据存 T 值，像素还原必须 `PLOT_B - T`（误用 `ZERO_Y - T` 会在负 EPS 时整体下移 `H_NEG` 并把 ★ 框压到图形）；PE 中位标签文字必须用原始 PE 值 `D.medVal`，不是 T 值。
- **阶段年份变化后 notes 要重写**：`--notes` 按 `from` 年匹配阶段，窗口截断或阶段重划会改变起始年，旧 notes 失配会回落自动文案。
- **接口偶发限流**：接口返回 HTML/空时内置重试；仍失败隔 1–2 分钟加 `--refresh` 重跑。
- **支持范围**：个股仅 A 股（沪/深/北）；指数仅中证指数公司发布且 `index-perf` 返回 `peg` 的品种（如 000985 中证全指、000300 沪深300），须加 `--index`；港股、美股、ETF、可转债不支持，遇到直接说明。
- **不代做投资决策**：所有输出仅供数据展示，交付必须附免责声明；不要写目标价、买卖建议或收益承诺。
- **缓存不提交**：`.cache/` 只放本地产物，禁止把缓存、`echarts.min.js`、密钥或个人路径写进仓库。

## 来源与许可证

- 参考过的资料与数据源：按 MLA 格式记在 [references/SOURCES.md](references/SOURCES.md)，本文件不重复。
- 免责：个股行情来自腾讯财经、财务与股本来自东方财富；指数行情与估值来自中证指数有限公司公开接口；仅作数据展示，不构成投资建议。
- 原创技能，未改编他人代码；许可证：与仓库一致（MIT）。
