# 资料来源（MLA 格式）

本技能参考过的资料与数据源，只记**引用与链接**，不放原文。

## 本技能用到的资料

- Apache Software Foundation. *Apache ECharts*. Version 5.5.1, 2024, echarts.apache.org, github.com/apache/echarts。访问日期 2026年12月26日。

  > Apache-2.0。脚本不随仓库保存 1MB 的 `echarts.min.js`，首次运行时从 jsDelivr / unpkg / cdnjs 下载到 `.cache/echarts.min.js` 并内联进 HTML。

- 东方财富. "数据中心数据接口（RPT_LICO_FN_CPD 业绩报表、RPT_F10_EH_EQUITY 股本变动、RPT_VALUEANALYSIS_DET 估值快照）." *东方财富网*, 2026, datacenter.eastmoney.com/securities/api/data/v1/get。访问日期 2026年12月26日。

  > 只取公开接口字段语义：`REPORTDATE / PARENT_NETPROFIT / BASIC_EPS / NOTICE_DATE`、`END_DATE / TOTAL_SHARES / CHANGE_REASON`。2009 年及以前的公告日期存在整年偏移，技能按法定披露截止日兜底，属技能自拟口径。

- 海螺水泥. "2026 年半年度报告摘要." *安徽海螺水泥股份有限公司*, 26 Aug. 2026, www.conch.cn/tzzgx/yjbg/hg/202609/P020260917665029962087.pdf。访问日期 2026年12月26日。

  > 仅用于核对 AI 撰写 ★ 观点时的归母净利润与营收口径（2026H1 营收 369.27 亿元、归母净利 25.27 亿元）。

- 中证指数有限公司. "指数表现接口（index-perf）与中证全指指数（000985）估值指标文件." *中证指数有限公司*, 2026, www.csindex.com.cn/csindex-home/perf/index-perf 与 oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/indicator/000985indicator.xls。访问日期 2026年12月28日。

  > 指数模式 `--index` 的日度 OHLC 与滚动市盈率（`peg` 字段，经沪深300 与中证全指估值页交叉核验为 PE TTM）来源；官方 PE 自 2011-06-28 起披露。

- HRLoveFun. *gourd*. 2026, github.com/HRLoveFun/gourd。访问日期 2026年12月26日。

  > 本仓库的模板目录结构、九节骨架、`references/SOURCES.md` healthcheck 约定与 lint 规则来源。

- 腾讯财经. "AppStock 日线行情接口（fqkline / newfqkline，day / hfqday / qfqday）." *腾讯财经*, 2026, proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get（备用 web.ifzq.gtimg.cn/appstock/app/fqkline/get）。访问日期 2026年12月26日。

  > 只取日线 OHLC 与成交量字段。腾讯「前复权」为减法口径，高分红长周期股会为负，技能改用后复权 × k 自行换算等比前复权；这是技能自拟口径。

## 与材料的偏离

- 数据接口未提供现成的「动态市盈率」「近四季平均每股收益」「等比前复权」序列：均由脚本按「总市值 ÷ 最新报告期归母净利年化」「单季每股收益 4 季滚动均值」「后复权 × 缩放因子」自行计算，口径写在 SKILL.md。
- ECharts 原生 `candlestick` 与普通 `bar` 在单隐藏 value 轴 + 自绘刻度方案下不能满足「0 轴对齐 + 极端负值 + 像素级避让」，改用 custom series 手绘 K 线与柱。
- ★ 核心观点文案不来自接口，而由宿主 Agent 联网检索后经 `notes.json` 注入；这是流程设计而非数据源。
- 指数模式右2轴「每点归母净利润（TTM）」＝收盘点位 ÷ 官方 PE TTM，季度柱为当季日度均值：指数无「每股」概念，此为自拟派生口径，不来自中证指数官方字段；窗口起于首个有效 PE 日（2011-06-28）以保证三序列全区间有数据。

## 修订记录

**1.11.0（2026-12-28）**：极值数字标签改由 Python 生成 `.xlabel` HTML 元素并加入 4px 占用图避让算法，解决股价高点与 PE 高点在泡沫顶部重合压字（如中证全指 2015 年 `8018.94` 与 `31.64` 仅差 0.7px）；保持高点在上、低点在下，输出 `ext_labels_no_overlap` 与 `ext_labels` 供校验。

**1.10.0（2026-12-28）**：新增 `--index` 中证指数模式（中证指数官方行情＋PE TTM，派生「每点归母净利润」），文案/图例/脚注随模式切换；修复 `stage_meta` 误取 `bars_out[2]`（0 基线 T 值）导致 `eps_avg_*` 与自动文案恒为 0 的回归；画布定稿为 1600×900 → 3200×1800。

**1.9.0（2026-12-26）**：移植自 `~/.workbuddy/skills/stock-cycle/`，整理成 gourd 约定目录：`SKILL.md`（九节骨架 + 定稿版式/口径）+ `scripts/stock_cycle.py` + `references/SOURCES.md`。相比本地版：去掉随包 `assets/echarts.min.js`（1MB）改按需下载到 `.cache/`；把原 `format-spec.md` 的有效规范并回 SKILL.md；脚本加入 `ensure_echarts()` 兜底。

**本地版本历史**：1.0 初版（三序列同图）；1.1 AI 联网总结 ★ 文案注入（`--prepare` / `--notes`）；1.2 时间范围固定 2000-01-01 至今；1.3 ★ 框零重叠空白区 + 三轴 0 点对齐；1.4 黑色 K 线、固定轴映射、图例去「双对数」；1.4.1 左轴刻度外置、★ 框透明、修复 K 线墨迹双重变换；1.5 左轴股价 / 右1轴市盈率 / 右2轴每股净利润、★ 框去边框；1.6 解除刻度尾数/步长/间距强制对齐；1.6.1 极值只标纯数字；1.6.2 高点标签在上、低点标签在下；1.7 解除纵轴从 0 开始限制与共用 0 基线；1.8 三轴线性等差刻度、柱从 0 基线绘制；1.9 三轴 0 轴对齐同一水平线。

## 使用事件

只记三类异常（漏触发 / 误触发 / 卡壳），一行一次。同类累计 3 次触发 L3 重构。

| 日期 | 类型 | 说明 |
| --- | --- | --- |
| （暂无） | - | 新建，尚无真实使用事件 |

## healthcheck

`skills/skill-forge/scripts/staleness.sh` 读这个块。`anchor_path` 相对**仓库根目录**；日期一律 `YYYY-MM-DD`。

```yaml
review_every_days: 30
last_reviewed: 2026-12-28
version: 1.11.0

# 仓库约定与脚本自身（改约定或脚本后需重核 SKILL.md 是否一致）
anchor_path: template/SKILL.md
anchor_path: skills/skill-forge/scripts/lint-skill.sh
anchor_path: skills/stock-cycle/scripts/stock_cycle.py

# 运行依赖（CI 上应可用）
anchor_cmd: python3 --version
anchor_cmd: command -v curl

probe: 腾讯 fqkline / newfqkline 是否仍返回 day/hfqday 数组，proxy.finance.qq.com 与 web.ifzq.gtimg.cn 是否仍可用
probe: 东财 RPT_LICO_FN_CPD（SECURITY_CODE 过滤、REPORTDATE 排序）与 RPT_F10_EH_EQUITY（SECUCODE 过滤、END_DATE 排序）接口字段是否仍为 PARENT_NETPROFIT / TOTAL_SHARES
probe: ECharts 5.5.1 的 jsDelivr / unpkg / cdnjs 地址是否仍可下载到 >400KB 的 echarts.min.js
probe: 中证指数 index-perf?indexCode=000985 是否仍返回 OHLC 与 peg（PE TTM）字段
probe: 版式约束是否仍定稿：个股 2000-01-01 起、左轴股价/右1轴PE/右2轴EPS、三轴线性等差刻度且0轴对齐、涨黑空心/跌黑实心、★框透明无框、极值纯数字且高点上/低点下/互不重叠；指数模式 --index 自 2011-06-28 起、左轴点位/右1轴PE TTM/右2轴每点盈利
```
