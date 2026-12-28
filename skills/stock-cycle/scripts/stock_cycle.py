#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stock-cycle · A股个股「周期复盘」信息图生成器（PNG）

用法:
    python3 stock_cycle.py 600519 [--out DIR] [--name 自定义标题] [--refresh] [--keep-html]

输入 6 位 A 股代码，输出一张 3200×1800 的 PNG：
  时间范围：固定 2000-01-01 至最新交易日（晚上市公司自上市首日起）
左轴：等比前复权股价（季度 K 线，线性等差刻度）
    右1轴：动态市盈率（线性等差刻度）
    右2轴：近四季平均每股归母净利润（滚动 4 个季度的单季每股收益均值，柱状，线性等差刻度）
  x 轴：自然年等距、年份逆时针旋转 90°
数据源：腾讯财经日线（后复权/不复权）、东方财富业绩报表与股本变动记录。
仅依赖 Python3 标准库 + curl + 本机 Chrome/Chromium（无头截图）+ echarts.min.js（首次运行自动下载缓存）。
"""
import argparse, json, math, os, re, statistics as st, subprocess, sys, time
from datetime import date, timedelta
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = SKILL_DIR / '.cache'
RANGE_START = '2000-01-01'   # 固定起始日：2000-01-01 至最新交易日（晚上市公司自上市首日起）
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'

# ---------------- HTTP ----------------
def curl_text(url, timeout=30, retries=3):
    last = ''
    for k in range(retries):
        try:
            r = subprocess.run(['curl', '-s', '-m', str(timeout), '-A', UA, url],
                               capture_output=True, text=True, timeout=timeout + 8)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout
            last = r.stderr or r.stdout or f'rc={r.returncode}'
        except Exception as e:  # noqa
            last = str(e)
        time.sleep(0.8 * (k + 1))
    raise RuntimeError(f'请求失败: {url[:120]} ... {last[:120]}')

def curl_json(url, timeout=30, retries=3):
    txt = curl_text(url, timeout, retries)
    return json.loads(txt)

# ---------------- 市场/代码 ----------------
def normalize_code(raw):
    m = re.search(r'(\d{6})', str(raw))
    if not m:
        raise SystemExit(f'无法识别股票代码: {raw}（需 6 位 A 股代码，如 600519 / 000858）')
    code = m.group(1)
    if code[0] in '69':
        return code, 'sh', 'SH'
    if code[0] in '032':
        return code, 'sz', 'SZ'
    return code, 'bj', 'BJ'

# ---------------- 抓取 ----------------
def fetch_tencent_window(tcode, fq, end, count=640):
    """腾讯日线窗口：end 为截止日（含），count 上限 640；返回 [date,open,close,high,low,vol,...]"""
    param = f'{tcode},day,1990-01-01,{end},{count},{fq}'
    urls = [f'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={param}',
            f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={param}']
    for url in urls:
        for k in range(2):
            try:
                d = curl_json(url, timeout=25, retries=1)
                node = d['data'][tcode]
                for key in ('day', 'hfqday', 'qfqday'):
                    if key in node and isinstance(node[key], list):
                        return node[key]
            except Exception:
                time.sleep(0.4)
    return []

def fetch_kline(code, prefix):
    """向后翻页抓全历史；返回 (hfq_rows dict, raw_rows dict)"""
    tcode = prefix + code
    out = {'hfq': {}, '': {}}
    for fq in ('hfq', ''):
        end = date.today().isoformat()
        store = out[fq]
        guard = 0
        while guard < 40:
            guard += 1
            rows = fetch_tencent_window(tcode, fq, end)
            rows = [r for r in rows if len(r) >= 6 and isinstance(r[0], str) and len(r[0]) == 10]
            if not rows:
                break
            before = len(store)
            for r in rows:
                store[r[0]] = r
            first = min(r[0] for r in rows)
            if first <= '1990-01-02':
                break
            try:
                nxt = (date.fromisoformat(first) - timedelta(days=1)).isoformat()
            except Exception:
                break
            if nxt >= end:
                break
            end = nxt
            if len(store) == before:
                break
            time.sleep(0.05)
    return out['hfq'], out['']

def em_datacenter(report, flt, extra=''):
    rows, page = [], 1
    while True:
        url = ('https://datacenter.eastmoney.com/securities/api/data/v1/get?reportName=' + report +
               '&columns=ALL&filter=' + flt + f'&pageSize=500&pageNumber={page}&sortColumns=REPORTDATE&sortTypes=1' + extra)
        try:
            d = curl_json(url, timeout=30)
        except Exception:
            break
        res = d.get('result') or {}
        data = res.get('data') or []
        rows += data
        if page >= (res.get('pages') or 1) or not data:
            break
        page += 1
    return rows

def fetch_lico(code):
    flt = f'(SECURITY_CODE%3D%22{code}%22)'
    return em_datacenter('RPT_LICO_FN_CPD', flt)

def fetch_equity(secucode):
    flt = '(SECUCODE%3D%22' + secucode + '%22)'
    rows, page = [], 1
    while True:
        url = ('https://datacenter.eastmoney.com/securities/api/data/v1/get?reportName=RPT_F10_EH_EQUITY'
               f'&columns=ALL&filter={flt}&pageSize=100&pageNumber={page}&sortColumns=END_DATE&sortTypes=1')
        try:
            d = curl_json(url, timeout=30)
        except Exception:
            break
        res = d.get('result') or {}
        data = res.get('data') or []
        rows += data
        if page >= (res.get('pages') or 1) or not data:
            break
        page += 1
    out = []
    for r in rows:
        ed = (r.get('END_DATE') or '')[:10]
        sh = r.get('TOTAL_SHARES')
        if ed and sh:
            out.append({'END_DATE': ed, 'TOTAL_SHARES': float(sh), 'CHANGE_REASON': r.get('CHANGE_REASON') or ''})
    if not out:
        # 兜底：从实时估值快照拿最新总股本
        try:
            url = ('https://datacenter.eastmoney.com/securities/api/data/v1/get?reportName=RPT_VALUEANALYSIS_DET'
                   '&columns=ALL&filter=(SECURITY_CODE%3D%22' + secucode[:6] + '%22)&pageSize=1&sortColumns=TRADE_DATE&sortTypes=-1')
            d = curl_json(url)
            r = (d['result']['data'] or [])[0]
            out = [{'END_DATE': '1900-01-01', 'TOTAL_SHARES': float(r['TOTAL_SHARES']), 'CHANGE_REASON': '最新快照（股本历史缺失）'}]
        except Exception:
            pass
    return out

def get_data(code, prefix, suffix, refresh=False):
    cdir = CACHE_DIR / code
    cdir.mkdir(parents=True, exist_ok=True)
    fcache = cdir / 'raw.json'
    if fcache.exists() and not refresh:
        try:
            return json.load(open(fcache))
        except Exception:
            pass
    lico = fetch_lico(code)
    years = [int(r['REPORTDATE'][:4]) for r in lico if r.get('REPORTDATE')]
    start_year = max(1990, (min(years) - 1) if years else 2000)
    hfq, raw = fetch_kline(code, prefix)
    if not raw:
        raise SystemExit(f'未取到 {code} 的行情数据，请确认代码是否为 A 股上市股票')
    equity = fetch_equity(f'{code}.{suffix}')
    name = ''
    for r in lico:
        if r.get('SECURITY_NAME_ABBR'):
            name = r['SECURITY_NAME_ABBR']; break
    data = {'code': code, 'prefix': prefix, 'suffix': suffix, 'name': name,
            'hfq': sorted(hfq.values()), 'raw': sorted(raw.values()), 'lico': lico, 'equity': equity}
    json.dump(data, open(fcache, 'w'), ensure_ascii=False)
    return data

# ---------------- 计算 ----------------
def build_model(data):
    hfq = {r[0]: r for r in data['hfq']}
    raw = {r[0]: r for r in data['raw']}
    dates = sorted(set(raw.keys()) | set(hfq.keys()))
    if not dates:
        raise SystemExit('行情为空')
    # 时间范围固定：2000-01-01 至今（晚上市公司自上市首日起）
    dates = [d for d in dates if d >= RANGE_START]
    if not dates:
        raise SystemExit(f'{RANGE_START} 以来无行情数据')
    END = dates[-1]

    # 后复权 ↔ 不复权 的逐日换算因子（除权日变化；缺行日用相邻因子补）
    common = [d for d in dates if d in hfq and d in raw and float(raw[d][2])]
    if not hfq or not common:
        raise SystemExit('行情数据不完整，无法计算复权价')
    fac = {}
    last_f = None
    for d in dates:
        if d in hfq and d in raw and float(raw[d][2]):
            last_f = float(hfq[d][2]) / float(raw[d][2])
        fac[d] = last_f
    # 若序列最前面出现在只有 hfq 的日期，用首个已知因子回填
    first_known = next((fac[d] for d in dates if fac.get(d)), 1.0)
    for d in dates:
        if fac.get(d) is None: fac[d] = first_known

    def raw_ohlc(d):
        if d in raw:
            return tuple(map(float, raw[d][1:5]))
        r = hfq[d]
        o, c, h, l = map(float, r[1:5])
        f = fac[d] or first_known
        return (o / f, c / f, h / f, l / f)

    def hfq_ohlc(d):
        if d in hfq:
            return tuple(map(float, hfq[d][1:5]))
        o, c, h, l = raw_ohlc(d)
        f = fac[d] or first_known
        return (o * f, c * f, h * f, l * f)

    raw_ext = {d: raw_ohlc(d) for d in dates}
    hfq_ext = {d: hfq_ohlc(d) for d in dates}
    k = raw_ext[END][1] / hfq_ext[END][1]          # 等比前复权：以后复权 × k（最后一日前复权价 = 不复权价）
    OHLC = {}
    for d in dates:
        o, c, h, l = hfq_ext[d]
        OHLC[d] = (o * k, c * k, h * k, l * k)
    close_qfq = [OHLC[d][1] for d in dates]
    close_raw = [raw_ext[d][1] for d in dates]

    # 股本
    equity = sorted(data['equity'], key=lambda x: x['END_DATE'])
    shares_tbl = [(e['END_DATE'], e['TOTAL_SHARES']) for e in equity]
    def shares_on(d):
        s = None
        for ed, sh in shares_tbl:
            if ed <= d: s = sh
            else: break
        if s is None and shares_tbl:
            s = shares_tbl[0][1]
        return s
    n_split = sum(1 for e in equity if e['END_DATE'] >= RANGE_START and ('转增' in e.get('CHANGE_REASON', '') or '送股' in e.get('CHANGE_REASON', '')))

    # 财报：年化归母净利润 / TTM / 单季
    lico = {}
    for r in data['lico']:
        rd = (r.get('REPORTDATE') or '')[:10]
        npf = r.get('PARENT_NETPROFIT')
        if not rd or npf is None or rd > END:
            continue
        lico[rd] = r
    reports = {}
    for rd, r in lico.items():
        q = int(rd[5:7]) // 3
        nd = (r.get('NOTICE_DATE') or '')[:10]
        gap = None
        if nd:
            try:
                gap = (date.fromisoformat(nd) - date.fromisoformat(rd)).days
            except Exception:
                gap = None
        y = int(rd[:4]); m = rd[5:7]
        deadline = {'03': f'{y}-04-30', '06': f'{y}-08-31', '09': f'{y}-10-31', '12': f'{y + 1}-04-30'}[m]
        avail = nd if (gap is not None and 5 <= gap <= 135) else deadline
        reports[rd] = {'rd': rd, 'q': q, 'np': float(r['PARENT_NETPROFIT']), 'avail': avail}
    rep_sorted = sorted(reports.values(), key=lambda x: x['avail'])
    for r in rep_sorted:
        r['np_ann'] = r['np'] * 4.0 / r['q']
        if r['q'] == 4:
            r['np_ttm'] = r['np']
        else:
            y = int(r['rd'][:4]); m = r['rd'][5:7]
            pf = reports.get(f'{y - 1}-12-31')
            ps = reports.get(f'{y - 1}-{m}-{r["rd"][8:]}')
            r['np_ttm'] = (pf['np'] + r['np'] - ps['np']) if (pf and ps) else None
    avail_list = [r['avail'] for r in rep_sorted]
    import bisect
    pe, eps_ttm = [], []
    for i, d in enumerate(dates):
        idx = bisect.bisect_right(avail_list, d) - 1
        r = rep_sorted[idx] if idx >= 0 else None
        sh = shares_on(d)
        if r is None or not sh or r['np_ann'] <= 0:
            pe.append(None)
        else:
            pe.append(round(close_raw[i] * sh / r['np_ann'], 2))
        if r is not None and sh and r.get('np_ttm') is not None:
            eps_ttm.append(round(r['np_ttm'] / sh, 3))
        else:
            eps_ttm.append(None)

    # 季度 K 线 + 季度单季每股收益
    quarters = []
    cur = None
    for d in dates:
        dd = date.fromisoformat(d)
        key = (dd.year, (dd.month - 1) // 3 + 1)
        o, c, h, l = OHLC[d]
        if cur is None or cur['key'] != key:
            if cur: quarters.append(cur)
            cur = {'key': key, 'o': o, 'c': c, 'h': h, 'l': l, 'first': d, 'last': d}
        else:
            cur['c'] = c; cur['h'] = max(cur['h'], h); cur['l'] = min(cur['l'], l); cur['last'] = d
    if cur: quarters.append(cur)

    sq = []  # (y, q, single-quarter per-share profit)
    for y in range(min(2000, int(dates[0][:4])), int(END[:4]) + 1):
        for q, mm in ((1, '03-31'), (2, '06-30'), (3, '09-30'), (4, '12-31')):
            kdate = f'{y}-{mm}'
            if kdate not in lico: continue
            r = lico[kdate]
            cnp = float(r['PARENT_NETPROFIT'])
            if q == 1:
                sq_np = cnp
            else:
                pm = {2: '03-31', 3: '06-30', 4: '09-30'}[q]
                pk = f'{y}-{pm}'
                if pk not in lico: continue
                sq_np = cnp - float(lico[pk]['PARENT_NETPROFIT'])
            sh = shares_on(kdate)
            if not sh: continue
            sq.append((y, q, sq_np / sh))

    bars = []       # {'x':..,'v':..,'label':..}
    bar_labels = []
    for i in range(3, len(sq)):
        seq = [(sq[j][0], sq[j][1]) for j in range(i - 3, i + 1)]
        consec = all((seq[t + 1][0] - seq[t][0]) * 4 + (seq[t + 1][1] - seq[t][1]) == 1 for t in range(3))
        if not consec: continue
        avg = sum(sq[j][2] for j in range(i - 3, i + 1)) / 4.0
        y, q = sq[i][0], sq[i][1]
        bars.append({'y': y, 'q': q, 'v': avg})
        bar_labels.append(f'{y}Q{q}')
    return {'dates': dates, 'END': END, 'OHLC': OHLC, 'quarters': quarters,
            'close_qfq': close_qfq, 'close_raw': close_raw, 'pe': pe, 'eps_ttm': eps_ttm,
            'bars': bars, 'bar_labels': bar_labels, 'n_split': n_split,
            'shares_tbl': shares_tbl, 'name': data.get('name', '')}

# ---------------- 指数模式（中证指数有限公司官方数据） ----------------
def get_index_data(code, refresh=False):
    """中证指数官方接口：日度开高低收 + 滚动市盈率（字段 peg，自 2011-06-28 起）。"""
    cdir = CACHE_DIR / ('IDX' + code)
    cdir.mkdir(parents=True, exist_ok=True)
    fcache = cdir / 'raw.json'
    if fcache.exists() and not refresh:
        try:
            return json.load(open(fcache, encoding='utf-8'))
        except Exception:
            pass
    url = ('https://www.csindex.com.cn/csindex-home/perf/index-perf'
           f'?indexCode={code}&startDate=20041231&endDate={date.today().strftime("%Y%m%d")}')
    d = curl_json(url, timeout=45, retries=3)
    rows = d.get('data') or []
    if not rows:
        raise SystemExit(f'中证指数接口未返回 {code} 的数据')
    out = {'code': code, 'name': rows[-1].get('indexNameCn') or '',
           'rows': [{'d': f"{r['tradeDate'][:4]}-{r['tradeDate'][4:6]}-{r['tradeDate'][6:8]}",
                     'o': r.get('open'), 'c': r.get('close'), 'h': r.get('high'),
                     'l': r.get('low'), 'pe': r.get('peg')} for r in rows]}
    json.dump(out, open(fcache, 'w', encoding='utf-8'), ensure_ascii=False)
    return out

def build_index_model(data):
    """三序列全区间对齐：指数 PE 官方始于 2011-06-28，故窗口自首个有效 PE 日起算。"""
    rows = [r for r in data['rows']
            if r.get('pe') and float(r['pe']) > 0
            and all(r.get(k) is not None for k in ('o', 'c', 'h', 'l'))]
    rows.sort(key=lambda r: r['d'])
    if not rows:
        raise SystemExit('指数行情或市盈率数据为空')
    dates = [r['d'] for r in rows]
    END = dates[-1]
    OHLC = {r['d']: (float(r['o']), float(r['c']), float(r['h']), float(r['l'])) for r in rows}
    pe = [round(float(r['pe']), 2) for r in rows]
    # 指数无「每股」概念：由 PE = 点位 ÷ 每点归母净利润(TTM) 派生右2轴序列
    eps_ttm = [round(float(r['c']) / float(r['pe']), 3) for r in rows]
    quarters, by_q, cur = [], {}, None
    for r in rows:
        dd = date.fromisoformat(r['d'])
        key = (dd.year, (dd.month - 1) // 3 + 1)
        o, c, h, l = OHLC[r['d']]
        if cur is None or cur['key'] != key:
            if cur:
                quarters.append(cur)
            cur = {'key': key, 'o': o, 'c': c, 'h': h, 'l': l, 'first': r['d'], 'last': r['d']}
        else:
            cur['c'] = c; cur['h'] = max(cur['h'], h); cur['l'] = min(cur['l'], l); cur['last'] = r['d']
        by_q.setdefault(key, []).append(float(r['c']) / float(r['pe']))
    if cur:
        quarters.append(cur)
    bars, bar_labels = [], []
    for y, q in sorted(by_q):
        vv = by_q[(y, q)]
        bars.append({'y': y, 'q': q, 'v': round(sum(vv) / len(vv), 3)})
        bar_labels.append(f'{y}Q{q}')
    return {'dates': dates, 'END': END, 'OHLC': OHLC, 'quarters': quarters,
            'close_qfq': [OHLC[d][1] for d in dates], 'close_raw': [OHLC[d][1] for d in dates],
            'pe': pe, 'eps_ttm': eps_ttm, 'bars': bars, 'bar_labels': bar_labels,
            'n_split': 0, 'shares_tbl': [], 'name': data.get('name', ''), 'index_mode': True}

# ---------------- 版面与标注算法 ----------------
def nice_bounds_log(lo, hi, plot_h):
    ratio = hi / max(lo, 1e-9)
    need = 22.0 / plot_h
    if ratio <= 64:
        base = 2
        L = 2 ** math.floor(math.log2(lo * 0.97))
        if L <= 0: L = 0.5
        U = 2 ** math.ceil(math.log2(hi * 1.03))
        while math.log(U / hi) / math.log(U / L) < need:
            U *= 2
    else:
        base = 10
        ladder = [1, 2, 3, 5, 10]
        def n_down(x):
            e = math.floor(math.log10(x)); m = x / 10 ** e
            c = 1
            for cand in ladder:
                if cand <= m + 1e-9: c = cand
            return c * 10 ** e
        def n_up(x):
            e = math.floor(math.log10(x)); m = x / 10 ** e
            for cand in ladder:
                if cand >= m - 1e-9: return cand * 10 ** e
            return 10 ** (e + 1)
        L = n_down(lo * 0.95); U = n_up(hi * 1.05)
        while math.log(U / hi) / math.log(U / L) < need:
            U = n_up(U * 1.1)
    return base, L, U

def nice_ceil(x):
    if x <= 0: return 1
    e = math.floor(math.log10(x)); m = x / 10 ** e
    for cand in (1, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if cand >= m - 1e-9: return cand * 10 ** e
    return 10 ** (e + 1)

def nice_linear_bounds(lo, hi):
    """线性轴（历史辅助函数）：返回 (下界, 上界, 刻度间隔)。"""
    if hi is None or lo is None:
        return 0, 1, 1
    if hi <= 0 and lo >= 0:
        return 0, 1, 1
    top = hi * 1.22 if hi > 0 else 0.0
    bottom = lo * 1.18 if lo < 0 else 0.0
    if top == 0 and bottom == 0:
        return 0, 1, 1
    span = top - bottom
    raw = span / 5.0
    e = math.floor(math.log10(raw)) if raw > 0 else 0
    m = raw / (10 ** e) if raw > 0 else 1
    step = 10 ** e
    for cand in (1, 2, 2.5, 5, 10):
        if cand >= m - 1e-9:
            step = cand * 10 ** e
            break
    L = math.floor(bottom / step + 1e-9) * step
    U = math.ceil(top / step - 1e-9) * step
    return round(L, 10), round(U, 10), round(step, 10)

def text_px(s, fs=11.0):
    s = re.sub(r'<[^>]+>', '', s)
    return sum(fs if ord(ch) > 127 else fs * 0.585 for ch in s)

def fmt_num(v, dec=2):
    if v is None: return '—'
    return f'{v:.{dec}f}'

def mult_text(a, b):
    if a is None or b is None or a == 0: return ''
    m = b / a
    if m >= 2: return f'{m:.1f} 倍'
    return f'{m - 1:+.0%}'

def verdict_text(dq, dpe, deps):
    if dq >= 0.05 and dpe >= 0.15: return '戴维斯双击，业绩估值共振'
    if dq >= 0.05 and dpe < 0: return '盈利驱动，估值消化'
    if dq <= -0.05 and dpe >= 0.15: return '估值扩张，盈利承压'
    if dq <= -0.05 and dpe < 0:
        return '估值出清，盈利仍增' if (deps is not None and deps >= 0) else '业绩估值双杀'
    return '震荡消化，等待催化'

def pill_sub(dq, dpe, deps):
    if dq >= 0.05 and dpe >= 0.15: return '戴维斯双击 · 估值业绩共振'
    if dq >= 0.05 and dpe < 0: return '盈利驱动 · 估值消化'
    if dq <= -0.05 and dpe >= 0.15: return '估值扩张 · 盈利承压'
    if dq <= -0.05 and dpe < 0:
        return '估值出清 · 盈利仍增' if (deps is not None and deps >= 0) else '估值业绩双杀'
    return '震荡整理 · 结构分化'

def load_notes(path):
    if not path:
        return {}
    pth = Path(path)
    if not pth.exists():
        raise SystemExit(f'notes 文件不存在: {path}')
    try:
        return json.load(open(pth, encoding='utf-8'))
    except Exception as e:
        raise SystemExit(f'notes JSON 解析失败: {e}')

def star_line_html(txt):
    t = str(txt).strip().replace('<', '&lt;').replace('>', '&gt;')
    t = re.sub(r'\*\*(.+?)\*\*', r'<em>\1</em>', t)
    return t

ECHARTS_URLS = (
    'https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js',
    'https://unpkg.com/echarts@5.5.1/dist/echarts.min.js',
    'https://cdnjs.cloudflare.com/ajax/libs/echarts/5.5.1/echarts.min.js',
)

def ensure_echarts():
    """读取或下载 ECharts（约 1MB，不入库）：环境变量 → assets/ → .cache/ → CDN。"""
    cands = []
    if os.environ.get('ECHARTS_JS'):
        cands.append(Path(os.environ['ECHARTS_JS']))
    cands += [SKILL_DIR / 'assets' / 'echarts.min.js', CACHE_DIR / 'echarts.min.js']
    for p in cands:
        try:
            if p.exists() and p.stat().st_size > 400_000:
                return p.read_text(encoding='utf-8')
        except Exception:
            pass
    for url in ECHARTS_URLS:
        try:
            txt = curl_text(url, timeout=90, retries=2)
            if len(txt) > 400_000 and 'echarts' in txt.lower():
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                (CACHE_DIR / 'echarts.min.js').write_text(txt, encoding='utf-8')
                return txt
        except Exception:
            continue
    raise SystemExit('无法获取 echarts.min.js：请联网重试，或设置环境变量 ECHARTS_JS 指向本地文件')

def build_poster(m, code, suffix, custom_name=None, notes=None):
    dates = m['dates']; END = m['END']; pe = m['pe']; eps_ttm = m['eps_ttm']
    close_qfq = m['close_qfq']; OHLC = m['OHLC']; quarters = m['quarters']; bars = m['bars']
    IDX = bool(m.get('index_mode'))
    L = {
        'price': '指数点位' if IDX else '前复权股价',
        'price_unit': '点' if IDX else '元',
        'pe': '指数滚动市盈率（TTM）' if IDX else '动态市盈率',
        'bar': '指数每点归母净利润（TTM）' if IDX else '近四季平均每股归母净利润',
        'bar_unit': '点' if IDX else '元',
        'eps_short': '每点归母净利润 TTM' if IDX else '每股收益 TTM',
        'bar_short': '每点盈利' if IDX else '四季均值 EPS',
        'auto_q': '点位' if IDX else '股价',
        'data_src': '中证指数有限公司（csindex.com.cn）指数表现与估值数据' if IDX
                    else '腾讯财经日线、东方财富业绩报表与股本变动',
    }
    Y0 = int(dates[0][:4]); YE = int(END[:4])
    yrs_total = YE - Y0 + 1
    span_years = (date.fromisoformat(END) - date.fromisoformat(dates[0])).days / 365.25

    # 版面常量
    CW = 1548
    GL, GR, GT = 70, 138, 96
    PLOT_W = CW - GL - GR
    PLOT_H = 520
    PLOT_B = GT + PLOT_H            # 616
    XLAB_H = 84
    CH = PLOT_B + XLAB_H            # 700
    PAGE_H = 900
    AXIS_MAX = float(yrs_total)

    def xcoord(ds):
        d = date.fromisoformat(ds)
        a, b = date(d.year, 1, 1), date(d.year + 1, 1, 1)
        return (d.year - Y0) + (d - a).days / (b - a).days
    XC = {d: round(xcoord(d), 5) for d in dates}
    def xpx(xv):
        return GL + xv / AXIS_MAX * PLOT_W

    # ---- 三轴共用 0 轴（对齐同一水平线）+ 线性等差刻度（等步长） ----
    pe_vals = [p for p in pe if p is not None and p > 0]
    has_pe = len(pe_vals) > 0
    if not has_pe:
        pe_vals = [1.0]
    highs = [OHLC[d][2] for d in dates]; lows = [OHLC[d][3] for d in dates]
    bar_vals = [b['v'] for b in bars] or [0.0, 1.0]
    has_neg = min(bar_vals) < 0
    TOP_PAD = 150   # 顶部预留空白带，保证 ★ 核心观点框与极值标签有足够空间
    AVAIL = PLOT_B - (GT + TOP_PAD)     # 数据区总高（含 0 轴上下两侧）

    def nice_step(span, target=5):
        if span <= 0:
            return 1.0
        raw = span / float(target)
        e = math.floor(math.log10(raw))
        m = raw / (10 ** e)
        for mant in (1, 2, 2.5, 5, 10):
            if mant >= m - 1e-9:
                return mant * (10 ** e)
        return 10 ** (e + 1)

    # 0 轴高度分配：有负值（EPS 柱转负）时按正负量程比例切分上下带，其余全走正带
    if has_neg:
        bmin, bmax = min(bar_vals), max(bar_vals)
        step_b = nice_step(bmax - bmin)
        neg_steps = max(1, int(math.ceil(abs(bmin) / step_b - 1e-9)))
        pos_steps = max(int(math.ceil(max(bmax, 0.0) / step_b - 1e-9)), 1,
                        int(math.ceil(0.8 * neg_steps)))
        frac = pos_steps / float(pos_steps + neg_steps)
        H_POS = AVAIL * frac
        H_NEG = AVAIL - H_POS
    else:
        step_b = None; neg_steps = 0; pos_steps = 0
        H_POS = AVAIL; H_NEG = 0.0
    ZERO_Y = GT + TOP_PAD + H_POS      # 三轴共用的 0 轴水平线

    def make_scale(vals, is_bar=False):
        vv = [float(v) for v in vals if v is not None]
        if not vv:
            vv = [0.0, 1.0]
        lo_d, hi_d = min(vv), max(vv)
        if is_bar and has_neg:
            step = step_b; a_hi = pos_steps * step; a_lo = -neg_steps * step
        else:
            step = nice_step(max(hi_d, 0.0))          # 从 0 起算的等差步长
            a_lo = 0.0
            a_hi = math.ceil(hi_d / step - 1e-9) * step if hi_d > 0 else step
            if lo_d < 0:                                # 极少数全负轴
                a_lo = math.floor(lo_d / step + 1e-9) * step
        def y(v):
            if v is None or v == 0:
                return ZERO_Y
            if v > 0:
                return ZERO_Y - (v / a_hi) * H_POS if a_hi > 0 else ZERO_Y
            return ZERO_Y + (abs(v) / abs(a_lo)) * H_NEG if a_lo < 0 and H_NEG > 0 else ZERO_Y
        def T(v):
            return PLOT_B - y(v)          # 隐藏 ECharts value 轴 [0,PLOT_H] 的取值（像素 y = PLOT_B - T）
        ks = []
        if a_lo < 0:
            k = int(round(a_lo / step))
            while k <= 0:
                ks.append(round(k * step, 10)); k += 1
        k = 0
        while k * step <= a_hi + step * 1e-6:
            ks.append(round(k * step, 10)); k += 1
        ticks = sorted(set(ks))
        return {'y': y, 'T': T, 'step': step, 'lo': a_lo, 'hi': a_hi, 'ticks': ticks}

    scale_price = make_scale(highs + lows)
    scale_pe = make_scale(pe_vals)
    scale_bar = make_scale(bar_vals, is_bar=True)
    y_price = scale_price['y']; y_pe = scale_pe['y']; y_bar = scale_bar['y']
    T_price = scale_price['T']; T_pe = scale_pe['T']; T_bar = scale_bar['T']

    def fmt_tick(v):
        return f'{v:g}' if abs(v) > 1e-9 else '0'

    def axis_ticks(scale, seed=0):
        return [(v, scale['y'](v), fmt_tick(v)) for v in scale['ticks']]

    ticks_price = axis_ticks(scale_price, seed=0)
    ticks_pe = axis_ticks(scale_pe, seed=3)
    ticks_bar = axis_ticks(scale_bar, seed=5)
    # 三轴 0 点必须严格同线
    for t in (ticks_price, ticks_pe, ticks_bar):
        assert any(abs(v) < 1e-9 and abs(yy - ZERO_Y) < 1e-6 for v, yy, _ in t), '三轴 0 轴未对齐'

    # ---- 阶段划分 ----
    n_stages = 4 if yrs_total >= 12 else (3 if yrs_total >= 6 else (2 if yrs_total >= 3 else 1))
    width = int(math.ceil(yrs_total / n_stages))
    bnds = [width * k for k in range(1, n_stages)]
    areas = []
    for k in range(n_stages):
        a = 0.0 if k == 0 else float(width * k)
        b = round(XC[END], 4) if k == n_stages - 1 else float(width * (k + 1))
        areas.append([a, b])

    quarters_x = [(qd['key'][0] - Y0) + (qd['key'][1] - 0.5) / 4.0 for qd in quarters]
    candles = []
    for qd, qx in zip(quarters, quarters_x):
        o, c, l, h = qd['o'], qd['c'], qd['l'], qd['h']
        candles.append([round(qx, 5), round(T_price(o), 3), round(T_price(c), 3),
                        round(T_price(l), 3), round(T_price(h), 3)])
    bars_out = []
    kept_labels = []
    for i, b in enumerate(bars):
        qx = round((b['y'] - Y0) + (b['q'] - 0.5) / 4.0, 5)
        if qx < -1e-9 or qx > XC[END] + 1e-9:
            continue
        bars_out.append([qx, round(T_bar(b['v']), 3), round(T_bar(0.0), 3), round(b['v'], 3)])
        kept_labels.append(m['bar_labels'][i])

    # ---- 阶段指标 ----
    stage_meta = []
    for k in range(n_stages):
        xa = 0.0 if k == 0 else width * k
        xb_ = (width * (k + 1)) if k < n_stages - 1 else 10 ** 9
        idxs = [i for i, d in enumerate(dates) if xa <= XC[d] < xb_]
        if not idxs: idxs = [0]
        ps = [pe[i] for i in idxs if pe[i] is not None]
        qs = [close_qfq[i] for i in idxs]
        bs = [(bars_out[j][0], bars_out[j][3]) for j in range(len(bars_out)) if xa <= bars_out[j][0] < xb_]
        st_year = Y0 + width * k
        en_year = min(YE, Y0 + width * (k + 1) - 1) if k < n_stages - 1 else YE
        if n_stages == 1:
            st_year, en_year = Y0, YE
        q0, q1 = qs[0], qs[-1]
        pe0 = ps[0] if ps else None
        pe1 = ps[-1] if ps else None
        e0 = bs[0][1] if bs else None
        e1 = bs[-1][1] if bs else None
        dq = (q1 / q0 - 1) if q0 else 0
        dpe = (pe1 / pe0 - 1) if (pe0 and pe1) else 0
        deps = (e1 / e0 - 1) if (e0 and e1 and e0 > 0) else None
        stage_meta.append({'k': k, 'st_year': st_year, 'en_year': en_year, 'xa': xa, 'xb': xb_,
                           'q0': q0, 'q1': q1, 'pe_min': min(ps) if ps else None, 'pe_max': max(ps) if ps else None,
                           'pe0': pe0, 'pe1': pe1, 'e0': e0, 'e1': e1, 'dq': dq, 'dpe': dpe, 'deps': deps})

    # ---- 阶段 pills（notes 可覆盖副标题） ----
    note_map = {}
    for j, ns in enumerate((notes or {}).get('stages') or []):
        if not isinstance(ns, dict): continue
        if ns.get('index') is not None:
            note_map[int(ns['index']) - 1] = ns
        else:
            note_map[j] = ns
        if ns.get('from') is not None:
            note_map['y' + str(ns['from'])] = ns

    def note_of(s_):
        return note_map.get('y' + str(s_['st_year'])) or note_map.get(s_['k']) or {}

    pills = []
    for s in stage_meta:
        k = s['k']
        a_date = dates[0] if k == 0 else f'{Y0 + width * k}-01-01'
        left = xpx(max(xcoord(a_date), 0.0)) + 5
        title = f'【第{"一二三四五"[k]}阶段】{s["st_year"]}–{s["en_year"]}'
        sub = (note_of(s).get('sub') or '').strip() or pill_sub(s['dq'], s['dpe'], s['deps'])
        pills.append(f'<div class="pill" style="left:{left:.1f}px"><b>{title}</b><span>{sub}</span></div>')

    # ---- 4px 占用图：先画墨迹，用于极值标签避让与 ★ 框零重叠搜索 ----
    pe_med = st.median(pe_vals) if has_pe else None
    CELL = 4
    NC = int(math.ceil(PLOT_W / CELL)); NR = int(math.ceil(PLOT_H / CELL))
    occ = [[0] * NC for _ in range(NR)]
    def mark_rect(x0, y0_, x1, y1):
        c0 = max(0, int((x0 - GL) / CELL)); c1 = min(NC - 1, int((x1 - GL) / CELL))
        r0 = max(0, int((y0_ - GT) / CELL)); r1 = min(NR - 1, int((y1 - GT) / CELL))
        for rr in range(r0, r1 + 1):
            for cc in range(c0, c1 + 1):
                occ[rr][cc] = 1
    def mark_line_seg(x0, y0_, x1, y1, r=0):
        steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0_)) / 2))
        for t in range(steps + 1):
            f = t / steps
            xx = x0 + (x1 - x0) * f; yy = y0_ + (y1 - y0_) * f
            c_ = int((xx - GL) / CELL); r_ = int((yy - GT) / CELL)
            for dr in range(-r, r + 1):
                for dc in range(-r, r + 1):
                    if 0 <= r_ + dr < NR and 0 <= c_ + dc < NC:
                        occ[r_ + dr][c_ + dc] = 1

    # PE 折线墨迹
    prev = None
    for i, d in enumerate(dates):
        if pe[i] is None:
            prev = None; continue
        pt = (xpx(XC[d]), y_pe(pe[i]))
        if prev: mark_line_seg(prev[0], prev[1], pt[0], pt[1])
        prev = pt
    # 季度 K 线墨迹（candles 存的是 T 值，像素 y = PLOT_B - T，切勿再过 y_price）
    for qx, o, c_, l_, h_ in candles:
        xx = xpx(qx)
        yo, yc, yl, yh = PLOT_B - o, PLOT_B - c_, PLOT_B - l_, PLOT_B - h_
        mark_rect(xx - 1, min(yh, yl), xx + 1, max(yh, yl))
        mark_rect(xx - 3.4, min(yo, yc), xx + 3.4, max(yo, yc))
    # 柱状墨迹（0 基线到柱端；0 越界时夹到图内）
    for qx, tb_, _, _v in bars_out:
        xx = xpx(qx)
        y0b = min(max(PLOT_B - tb_, GT), PLOT_B)
        y1b = PLOT_B - tb_
        mark_rect(xx - 3, min(y0b, y1b), xx + 3, max(y0b, y1b))
    if pe_med:
        mark_rect(GL, y_pe(pe_med) - 2, GL + PLOT_W, y_pe(pe_med) + 2)
    mark_rect(GL, ZERO_Y - 2, GL + PLOT_W, ZERO_Y + 2)
    for b_ in bnds:
        mark_rect(xpx(b_) - 2, GT, xpx(b_) + 2, PLOT_B)

    def dilate(src, k):
        if k <= 0: return src
        out = [row[:] for row in src]
        for r in range(NR):
            for c in range(NC):
                if src[r][c]:
                    for dr in range(-k, k + 1):
                        rr = r + dr
                        if 0 <= rr < NR:
                            for dc in range(-k, k + 1):
                                cc = c + dc
                                if 0 <= cc < NC:
                                    out[rr][cc] = 1
        return out
    def integral(src):
        M = [[0] * (NC + 1) for _ in range(NR + 1)]
        for r in range(NR):
            row = 0
            for c in range(NC):
                row += src[r][c]
                M[r + 1][c + 1] = M[r][c + 1] + row
        return M
    def rect_sum(M, c0, r0, c1, r1):
        return M[r1 + 1][c1 + 1] - M[r0][c1 + 1] - M[r1 + 1][c0] + M[r0][c0]
    S_INK = integral(dilate(occ, 1))

    # ---- 极值标注：HTML 精确排版 + 自动避让，股价与 PE 极值数字标签互不重叠 ----
    pe_med = st.median(pe_vals) if has_pe else None
    mp_pe = []
    obstacles = []   # (x0,x1,y0,y1) 文字标签矩形
    ext_labels = []
    ext_rects = []

    if pe_med:
        _mtxt = f'PE 中位 {pe_med:.2f}×'
        _mw = text_px(_mtxt, 11.5) + 14
        obstacles.append((GL + 4, GL + _mw + 16, y_pe(pe_med) - 32, y_pe(pe_med) + 4))

    def rect_overlap(a, b, pad=3):
        return not (a[1] + pad <= b[0] or b[1] + pad <= a[0] or a[3] + pad <= b[2] or b[3] + pad <= a[2])

    def ink_cost(rect):
        c0 = max(0, int((rect[0] - GL) / CELL)); c1 = min(NC - 1, int((rect[1] - GL) / CELL))
        r0 = max(0, int((rect[2] - GT) / CELL)); r1 = min(NR - 1, int((rect[3] - GT) / CELL))
        if c1 < c0 or r1 < r0: return 9999
        return rect_sum(S_INK, c0, r0, c1, r1)

    def place_extreme(text, x, y, side, color):
        """在指定上/下方寻找与已放置标签、PE 中位标签零重叠且尽量避开曲线墨迹的位置。"""
        w = text_px(text, 11.5) + 16   # 11.5px 粗体数字 + 12px 内边距 + 安全余量
        h = 20
        dx_opts = [0, w / 2 + 12, -(w / 2 + 12), w + 16, -(w + 16), 10, -10,
                   1.5 * w + 20, -(1.5 * w + 20), 2 * w + 24, -(2 * w + 24)]
        cands = []
        for rank, dx in enumerate(dx_opts):
            for vstep in (0, 1, 2, 3):
                dy = (-(h + 4) * vstep) if side == 'top' else ((h + 4) * vstep)
                cx0 = x + dx - w / 2
                cy0 = (y - 9 - h + dy) if side == 'top' else (y + 9 + dy)
                cands.append((rank + vstep * 2.0, cx0, cy0))
        # 保底：同高左右贴放（仍保持高点在上、低点在下）
        for rank, dx in enumerate((w / 2 + 12, -(w / 2 + 12), w + 18, -(w + 18))):
            cy0 = (y - h - 6) if side == 'top' else (y + 6)
            cx0 = x + dx if dx > 0 else x + dx - w
            cands.append((20 + rank, cx0, cy0))
        best = None
        for rank, cx0, cy0 in cands:
            rect = (cx0, cx0 + w, cy0, cy0 + h)
            # 不越出主图范围
            if rect[0] < GL + 2 or rect[1] > GL + PLOT_W - 2: continue
            if rect[2] < GT + 2 or rect[3] > PLOT_B - 2: continue
            # 与已有极值标签、PE 中位标签零重叠
            if any(rect_overlap(rect, o, pad=4) for o in obstacles): continue
            score = (ink_cost(rect), rank)
            if best is None or score < best[0]:
                best = (score, rect)
        if best is None:
            # 极端拥挤时放宽墨迹与边界，但仍保证极值标签之间零重叠
            for rank, cx0, cy0 in cands:
                rect = (cx0, cx0 + w, cy0, cy0 + h)
                if any(rect_overlap(rect, o, pad=3) for o in obstacles): continue
                score = (max(0, GL + 2 - rect[0]) + max(0, rect[1] - (GL + PLOT_W - 2))
                         + max(0, GT + 2 - rect[2]) + max(0, rect[3] - (PLOT_B - 2)), rank)
                if best is None or score < best[0]:
                    best = (score, rect)
        if best is None: return
        x0, x1, y0, y1 = best[1]
        ext_labels.append(f'<div class="xlabel" style="left:{x0:.1f}px;top:{y0:.1f}px;color:{color}">{text}</div>')
        ext_rects.append((x0, x1, y0, y1))
        obstacles.append((x0 - 2, x1 + 2, y0 - 2, y1 + 2))
        mark_rect(x0 - 2, y0 - 2, x1 + 2, y1 + 2)

    # 先放股价高点与 PE 高点（二者最易撞在同一轮泡沫顶部），再放 PE 低点
    hi_v = max((OHLC[d][2], d) for d in dates)
    txt_hi = f'{hi_v[0]:.2f}'
    x_hi = xpx(XC[hi_v[1]])
    mp_price = [{'coord': [XC[hi_v[1]], round(T_price(hi_v[0]), 3)], 'label': {'show': False}}]
    place_extreme(txt_hi, x_hi, y_price(hi_v[0]), 'top', '#15212e')

    if has_pe:
        i_max = max(range(len(dates)), key=lambda i: pe[i] if pe[i] is not None else -1)
        i_min = min(range(len(dates)), key=lambda i: pe[i] if pe[i] is not None else 1e18)
        txt_max = f'{pe[i_max]:.2f}'
        txt_min = f'{pe[i_min]:.2f}'
        mp_pe.append({'coord': [XC[dates[i_max]], round(T_pe(pe[i_max]), 3)], 'label': {'show': False}})
        mp_pe.append({'coord': [XC[dates[i_min]], round(T_pe(pe[i_min]), 3)], 'label': {'show': False}})
        place_extreme(txt_max, xpx(XC[dates[i_max]]), y_pe(pe[i_max]), 'top', '#1f5fa8')
        place_extreme(txt_min, xpx(XC[dates[i_min]]), y_pe(pe[i_min]), 'bottom', '#1f5fa8')

    # ---- 星标文案：自动计算为底稿，notes（AI 总结）可整段覆盖 ----
    stars = []
    stage_facts = []
    notes_used = 0
    for s_ in stage_meta:
        auto_lines = []
        if s_['pe_min'] is not None:
            auto_lines.append(f'PE {s_["pe_min"]:.2f}× – {s_["pe_max"]:.2f}×')
        else:
            auto_lines.append('PE 缺失（无指数估值）' if IDX else 'PE 亏损期（无动态市盈率）')
        if s_['e0'] is not None and s_['e1'] is not None:
            mt = mult_text(s_['e0'], s_['e1'])
            suffix_mt = f'（<em>{mt}</em>）' if mt else ''
            auto_lines.append(f'{L["bar_short"]} {fmt_num(s_["e0"], 2)}→{fmt_num(s_["e1"], 2)} {L["bar_unit"]}{suffix_mt}')
        else:
            auto_lines.append(f'{L["bar_short"]} —（季度数据不足）')
        qmt = mult_text(s_['q0'], s_['q1'])
        auto_lines.append(f'{L["auto_q"]} {fmt_num(s_["q0"], 2)} → {fmt_num(s_["q1"], 2)} {L["price_unit"]}（<em>{qmt}</em>）')
        verdict = verdict_text(s_['dq'], s_['dpe'], s_['deps'])
        auto_lines.append(f'→ {verdict}')

        ns = note_of(s_)
        ai_lines = [x for x in (ns.get('lines') or []) if str(x).strip()]
        if ai_lines:
            lines = [star_line_html(x) for x in ai_lines[:6]]
            notes_used += 1
        else:
            lines = auto_lines
        stars.append(lines)

        stage_facts.append({
            'index': s_['k'] + 1, 'from': s_['st_year'], 'to': s_['en_year'],
            'pe_min': round(s_['pe_min'], 2) if s_['pe_min'] is not None else None,
            'pe_max': round(s_['pe_max'], 2) if s_['pe_max'] is not None else None,
            'pe_start': round(s_['pe0'], 2) if s_['pe0'] is not None else None,
            'pe_end': round(s_['pe1'], 2) if s_['pe1'] is not None else None,
            'price_start': round(s_['q0'], 2), 'price_end': round(s_['q1'], 2),
            'price_change_pct': round(s_['dq'] * 100, 1),
            'eps_avg_start': round(s_['e0'], 2) if s_['e0'] is not None else None,
            'eps_avg_end': round(s_['e1'], 2) if s_['e1'] is not None else None,
            'eps_avg_change_pct': round(s_['deps'] * 100, 1) if s_['deps'] is not None else None,
            'verdict': verdict,
            'auto_sub': pill_sub(s_['dq'], s_['dpe'], s_['deps']),
            'auto_lines': [re.sub(r'<[^>]+>', '', x) for x in auto_lines],
            'ai_lines_used': bool(ai_lines),
        })

    # ---- ★ 框：只放在对应阶段带内的「空白区」，与三条曲线/K线/柱/文字标签零重叠 ----
    for ox0, ox1, oy0, oy1 in obstacles:
        mark_rect(ox0, oy0, ox1, oy1)

    def box_size_for(lines, fs=11.0, lh=1.5, max_w=250, min_w=170):
        maxw = max(text_px(re.sub(r'<[^>]+>', '', ln), fs) for ln in lines)
        w = max(min_w, min(max_w, maxw + 18))
        content_w = w - 16
        n_wrap = sum(max(1, int(math.ceil(text_px(re.sub(r'<[^>]+>', '', ln), fs) / content_w))) for ln in lines)
        h = 19 + fs * lh * n_wrap + 10
        return w, h

    stars_html = []
    blank_flags = []
    for k, lines in enumerate(stars):
        s_ = stage_meta[k]
        band_x0 = xpx(s_['xa']); band_x1 = xpx(min(s_['xb'], round(XC[END], 4)))
        if s_['xa'] == 0.0: band_x0 = float(GL)
        band_w = max(120, band_x1 - band_x0)
        placed = None
        # 尝试多档尺寸与留白，确保找到完全空白的矩形
        size_opts = []
        for fs, lh, maxw in ((11.0, 1.52, 250), (10.5, 1.46, 226), (10.0, 1.42, 202), (9.6, 1.38, 180), (9.6, 1.32, 172), (9.2, 1.34, 158), (9.0, 1.30, 150), (8.6, 1.26, 140), (8.4, 1.24, 132)):
            w, h = box_size_for(lines, fs, lh, maxw, min_w=120)
            w = min(w, band_w - 12)
            if w >= 100: size_opts.append((w, h, fs, lh))
        seen = set()
        size_opts = [x for x in size_opts if not (x[0] in seen or seen.add(x[0]))]
        for box_w, box_h, fs, lh in size_opts:
            cw = int(math.ceil(box_w / CELL)); ch = int(math.ceil(box_h / CELL))
            c0_min = max(0, int((band_x0 + 4 - GL) / CELL))
            c0_max = min(NC - cw, int((band_x1 - 4 - box_w - GL) / CELL))
            r0_min = max(0, int((GT + 4 - GT) / CELL))
            r0_max = min(NR - ch, int((PLOT_B - 4 - box_h - GT) / CELL))
            if c0_max < c0_min or r0_max < r0_min: continue
            for pad in (3, 2, 1, 0):
                S = integral(dilate(occ, pad))
                S2 = integral(dilate(occ, pad + 1))
                zeros = []
                for c0 in range(c0_min, c0_max + 1, 1):
                    for r0 in range(r0_min, r0_max + 1, 1):
                        if rect_sum(S, c0, r0, c0 + cw - 1, r0 + ch - 1) == 0:
                            zeros.append((c0, r0))
                if zeros:
                    center_c = (c0_min + c0_max) / 2.0
                    def sc(candidate):
                        c0, r0 = candidate
                        clearance = rect_sum(S2, c0, r0, c0 + cw - 1, r0 + ch - 1)
                        vpref = (r0 - r0_min) if k < n_stages - 1 else (r0_max - r0)
                        return (clearance, vpref * 0.03 + abs(c0 - center_c) * 0.02, -pad)
                    bc, br = min(zeros, key=sc)
                    placed = (GL + bc * CELL, GT + br * CELL, box_w, box_h, fs, lh, True)
                    break
            if placed: break
        if placed is None:
            # 极端密集时仍选重叠最少的候选，并标记（便于交付说明）
            box_w, box_h, fs, lh = size_opts[0]
            cw = int(math.ceil(box_w / CELL)); ch = int(math.ceil(box_h / CELL))
            c0_min = max(0, int((band_x0 + 4 - GL) / CELL))
            c0_max = min(NC - cw, int((band_x1 - 4 - box_w - GL) / CELL))
            r0_min = max(0, int((GT + 4 - GT) / CELL))
            r0_max = min(NR - ch, int((PLOT_B - 4 - box_h - GT) / CELL))
            S = integral(occ)
            best = None
            for c0 in range(c0_min, max(c0_min, c0_max) + 1, 2):
                for r0 in range(r0_min, max(r0_min, r0_max) + 1, 2):
                    hit = rect_sum(S, c0, r0, c0 + cw - 1, r0 + ch - 1)
                    if best is None or hit < best[0]: best = (hit, c0, r0)
            if best:
                placed = (GL + best[1] * CELL, GT + best[2] * CELL, box_w, box_h, fs, lh, False)
        if placed:
            bx_, by_, bw_, bh_, fs_, lh_, is_blank = placed
            blank_flags.append(is_blank)
            body = ''.join(f'<div>{ln}</div>' for ln in lines)
            stars_html.append(f'<div class="star" style="left:{bx_:.0f}px;top:{by_:.0f}px;width:{bw_:.0f}px;font-size:{fs_:.1f}px;line-height:{lh_}"><b>★ 核心观点</b>{body}</div>')
        else:
            blank_flags.append(True)

    # ---- 统计（底部） ----
    pe_nn = [(d, p) for d, p in zip(dates, pe) if p is not None]
    eps_nn = [(d, e) for d, e in zip(dates, eps_ttm) if e is not None]
    qfq0, qfqN = close_qfq[0], close_qfq[-1]
    qfq_mult = qfqN / qfq0 if qfq0 else 0
    qfq_cagr = (qfq_mult ** (1 / span_years) - 1) if (qfq_mult > 0 and span_years > 0) else None
    pe0v = pe_nn[0][1] if pe_nn else None
    peNv = pe[-1]
    pe_last_v = pe_nn[-1][1] if pe_nn else None
    pe_last_d = pe_nn[-1][0] if pe_nn else None
    pe_cagr = ((peNv / pe0v) ** (1 / span_years) - 1) if (pe0v and peNv and pe0v > 0 and span_years > 0) else None
    eps0v = eps_nn[0][1] if eps_nn else None
    epsNv = eps_ttm[-1]
    eps_cagr = ((epsNv / eps0v) ** (1 / span_years) - 1) if (eps0v and epsNv and eps0v > 0 and epsNv > 0 and span_years > 0) else None
    pct = lambda v: f'{v * 100:+.1f}%' if v is not None else '—'
    name = custom_name or m.get('name') or code
    title = (f'{name}（{code}.{suffix}）{int(span_years)} 年周期复盘：'
             + ('全 A 盈利、点位与估值的非线性共振' if IDX else '利润台阶、股价与估值的非线性共振'))
    sub = (f'<b>{Y0}–{YE} 年实证：</b>{L["bar"]}（柱状）× {L["pe"]}均值回归 × {L["price"]}（季度 K 线）'
           f' ｜ 截至 <b>{END}</b> 收盘')
    split_txt = '' if IDX else (f'含 {m["n_split"]} 次送转与分红再投' if m['n_split'] > 0 else '含分红再投')
    ta = f'<b>核心启示：</b>利润决定长期方向，估值决定中途波动 ｜ {Y0}–{YE}：'
    parts = []
    if eps0v and epsNv is not None:
        if eps0v > 0 and epsNv > 0:
            parts.append(f'{L["eps_short"]} <b>{eps0v:.3f} → {epsNv:.2f} {L["bar_unit"]}</b>（年化 <b>{pct(eps_cagr)}</b>）')
        elif epsNv <= 0:
            parts.append(f'{L["eps_short"]} <b>{eps0v:.3f} → {epsNv:.2f} {L["bar_unit"]}</b>（<b>由盈转亏</b>）')
        else:
            parts.append(f'{L["eps_short"]} <b>{eps0v:.3f} → {epsNv:.2f} {L["bar_unit"]}</b>')
    if pe0v and peNv is not None:
        parts.append(f'PE <b>{pe0v:.2f}× → {peNv:.2f}×</b>（年化 {pct(pe_cagr)}）')
    elif pe0v and peNv is None and pe_last_v is not None:
        parts.append(f'PE <b>{pe0v:.2f}× → 亏损断线</b>（末值 {pe_last_v:.2f}× @ {pe_last_d[:7]}）')
    qpart = f'{L["price"]} <b>{qfq0:.2f} → {qfqN:.2f} {L["price_unit"]}</b>（年化 <b>{pct(qfq_cagr)}</b>'
    parts.append(qpart + (f'，{split_txt}）' if split_txt else '）'))
    takeaway = ta + '，'.join(parts)

    nb = len(bars_out)
    if nb:
        bar_range = f'{kept_labels[0]}–{kept_labels[-1]}'
        bars_txt = f'共 {nb} 根（{bar_range}）'
    else:
        bars_txt = '暂无可用季度（需连续四个季度财报）'
    if IDX:
        foot = ('注：三轴均为线性刻度、显示绝对数值、刻度为等差数值（等步长），三轴 0 轴对齐同一水平线；'
                f'固定映射：左轴＝{L["price"]}（黑色空心涨／黑色实心跌）、右1轴＝{L["pe"]}、右2轴＝{L["bar"]}；'
                'x 轴按自然年等距排列、年份逆时针旋转 90°。中证全指基日 2004-12-31、基点 1000；'
                '官方滚动市盈率（PE TTM）自 2011-06-28 起披露，故本图三序列均自该日起算（指数不复权）；'
                '右2轴「每点归母净利润」由「当期收盘点位÷官方滚动市盈率」派生，等价于成分股 TTM 归母净利润÷指数除数，'
                f'季度柱为当季日度均值，{bars_txt}。数据来源：{L["data_src"]}；仅作数据展示，不构成投资建议。')
    else:
        foot = ('注：三轴均为线性刻度、显示绝对数值、刻度为等差数值（等步长），三轴 0 轴对齐同一水平线；'
                f'固定映射：左轴＝{L["price"]}（黑色空心涨／黑色实心跌）、右1轴＝{L["pe"]}、右2轴＝{L["bar"]}；'
                f'x 轴按自然年等距排列、年份逆时针旋转 90°。动态市盈率＝总市值÷（最新已披露报告期归母净利润×4÷已过季度数）；'
                '股价为等比前复权季度 K 线（阳线空心、阴线实心）；每股归母净利润柱＝当季及前三个季度单季每股收益的算术平均'
                f'（≈滚动四季每股收益÷4），{bars_txt}。数据来源：{L["data_src"]}；仅作数据展示，不构成投资建议。')

    # ---- 三轴刻度与轴线 HTML 叠加 ----
    axis_html = []
    def add_ticks(ticks, left, cls):
        for v, yy, txt in ticks:
            axis_html.append(f'<div class="ytick {cls}" style="left:{left:.0f}px;top:{yy - 7:.1f}px">{txt}</div>')
    # 固定映射：左轴＝前复权股价（黑），右1轴＝动态市盈率（蓝），右2轴＝近四季平均每股净利润（钢蓝）
    add_ticks(ticks_price, GL - 9 - 58, 'yl')   # 左轴刻度右缘落在 GL-9，完全位于主图外侧
    add_ticks(ticks_pe, GL + PLOT_W + 9, 'yr')
    add_ticks(ticks_bar, GL + PLOT_W + 73, 'yr2')
    axis_html.append(f'<div class="axline" style="left:{GL}px;top:{GT}px;height:{PLOT_H}px"></div>')
    axis_html.append(f'<div class="axline" style="left:{GL + PLOT_W}px;top:{GT}px;height:{PLOT_H}px"></div>')
    axis_html.append(f'<div class="axline" style="left:{GL + PLOT_W + 64}px;top:{GT}px;height:{PLOT_H}px"></div>')
    axis_html.append(f'<div class="zeroline" style="left:{GL}px;top:{ZERO_Y:.1f}px;width:{PLOT_W}px"></div>')
    for v, yy, _ in ticks_pe:
        axis_html.append(f'<div class="gridline" style="left:{GL}px;top:{yy:.1f}px;width:{PLOT_W}px"></div>')

    # ---- 数据包 ----
    DATA = {'peLine': [[XC[d], round(T_pe(pe[i]), 3) if pe[i] is not None else None] for i, d in enumerate(dates)],
            'candles': candles, 'bars': [[b[0], b[1], b[2]] for b in bars_out],
            'med': round(T_pe(pe_med), 3) if pe_med else None, 'medVal': round(pe_med, 2) if pe_med else None,
            'bnd': bnds, 'area': areas, 'mpPe': mp_pe, 'mpPrice': mp_price,
            'axis': {'axisMax': AXIS_MAX, 'y0': Y0, 'hasPe': has_pe,
                     'plotH': PLOT_H, 'plotB': PLOT_B}}

    CSS = """
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:#fff}
body{width:1600px;height:900px;overflow:hidden;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;color:#1f2328}
.poster{width:1600px;height:900px;padding:14px 26px 6px;display:flex;flex-direction:column;background:#fff}
h1{margin:0;text-align:center;font-size:27px;line-height:34px;font-weight:800;letter-spacing:.01em;color:#15212e}
.sub{margin:4px 0 0;text-align:center;font-size:13.5px;color:#4b5563}
.sub b{color:#15212e;font-weight:600}
.legend{display:flex;justify-content:center;align-items:center;gap:36px;height:22px;margin:6px 0 2px;font-size:12.5px;color:#2b3138;white-space:nowrap}
.lg{display:inline-flex;align-items:center}
.lg i{display:inline-block;width:28px;height:0;border-top:3px solid #000;margin-right:8px;border-radius:2px}
.lg .kline{display:inline-block;width:9px;height:15px;border:1.6px solid #111111;background:#fff;margin-right:8px;border-radius:1px}
.lg .barsq{display:inline-block;width:11px;height:12px;background:rgba(108,144,190,.56);margin-right:8px;border-radius:1px}
.chartWrap{position:relative;width:1548px;height:700px;flex:none}
#chart{width:1548px;height:700px}
.ytick{position:absolute;font-size:12px;font-weight:600;line-height:14px;white-space:nowrap}
.ytick.yl{width:58px;text-align:right}
.ytick.yr,.ytick.yr2{width:62px;text-align:left}
.yl{color:#15212e}.yr{color:#2F6FB0}.yr2{color:#5b7fa6}
.axline{position:absolute;width:1px;background:#8f9aa8}
.gridline{position:absolute;height:1px;border-top:1px dashed #edf1f5;z-index:0}
.zeroline{position:absolute;height:1.4px;background:#64748b;z-index:2}
.pill{position:absolute;top:44px;background:#e7eff9;border:1px solid #c3d4e8;border-radius:5px;padding:2px 8px 2px;line-height:1.26;color:#1e3a5f;white-space:nowrap;z-index:9}
.pill b{display:block;font-size:12px;font-weight:700}
.pill span{font-size:10.5px;color:#3f5470}
.xlabel{position:absolute;font-size:11.5px;font-weight:700;line-height:14px;padding:3px 6px;border-radius:4px;background:rgba(255,255,255,.92);white-space:nowrap;z-index:8;font-variant-numeric:tabular-nums}
.star{position:absolute;background:transparent;border:none;border-radius:6px;padding:5px 8px 5px;color:#26303b;z-index:9}
.star b{display:block;color:#1b4f8a;font-size:12px;font-weight:700;margin-bottom:1px}
.star em{font-style:normal;font-weight:700;color:#15212e}
.takeaway{margin-top:8px;background:#f4f8fd;border:1px solid #c9d8ea;border-radius:8px;padding:7px 14px;font-size:12.5px;line-height:18px;color:#1e3a5f;white-space:nowrap;font-variant-numeric:tabular-nums}
.takeaway b{font-weight:700}
.foot{margin-top:5px;font-size:10.5px;color:#7b8591;line-height:15px}
"""

    HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>__TITLE__</title>
<style>__CSS__</style></head>
<body><div class="poster">
  <h1>__TITLE__</h1>
  <div class="sub">__SUB__</div>
  <div class="legend">
    <span class="lg"><span class="kline"></span>__LEG_PRICE__（季度 K 线，__PRICE_UNIT__，左轴·绝对坐标）</span>
    <span class="lg"><i style="border-color:#2F6FB0"></i>__LEG_PE__（倍，右1轴·绝对坐标）</span>
    <span class="lg"><span class="barsq"></span>__LEG_BAR__（__BAR_UNIT__，右2轴·绝对坐标）</span>
  </div>
  <div class="chartWrap">
    <div id="chart"></div>
    __AXIS__
    __EXTLABELS__
    __PILLS__
    __STARS__
  </div>
  <div class="takeaway">__TAKEAWAY__</div>
  <div class="foot">__FOOT__</div>
</div>
<script>__ECHARTS__</script>
<script>
__APP_JS__
</script>
</body></html>
"""

    APP_JS = r"""
var D = __DATA__;
var chart = echarts.init(document.getElementById('chart'), null, {renderer: 'canvas'});
var BLUE = '#2F6FB0', INK = '#111111', BAR = '#5b7fa6', AX = D.axis;

function lbl(o) {
  return {show: o.show !== false, formatter: o.formatter || '', position: o.position || 'top', color: o.color || INK,
    fontSize: 11.5, fontWeight: 700, backgroundColor: 'rgba(255,255,255,.92)', padding: [3, 6], borderRadius: 4};
}

function renderBar(params, api) {
  var xv = api.value(0);
  var x = api.coord([xv, 0])[0];
  var yv = api.coord([xv, api.value(1)])[1];
  var tb = Math.max(0, Math.min(AX.plotH, api.value(2)));
  var yb = api.coord([xv, tb])[1];
  var top = Math.min(yv, yb), h = Math.abs(yv - yb);
  if (h < 0.5) return null;
  return {type: 'rect', shape: {x: x - 3, y: top, width: 6, height: h, r: [1, 1, 0, 0]},
          style: {fill: 'rgba(108,144,190,0.46)'}};
}

function renderCandle(params, api) {
  var xv = api.value(0);
  var x = api.coord([xv, api.value(1)])[0];
  var yo = api.coord([xv, api.value(1)])[1];
  var yc = api.coord([xv, api.value(2)])[1];
  var yl = api.coord([xv, api.value(3)])[1];
  var yh = api.coord([xv, api.value(4)])[1];
  var up = api.value(2) >= api.value(1);
  var col = INK;
  var top = Math.min(yo, yc), bot = Math.max(yo, yc);
  if (bot - top < 1.2) { top -= 0.6; bot += 0.6; }
  var w = 3.4;
  var body = up
    ? {type: 'rect', shape: {x: x - w, y: top, width: 2 * w, height: bot - top}, style: {fill: '#ffffff', stroke: col, lineWidth: 1.1}}
    : {type: 'rect', shape: {x: x - w, y: top, width: 2 * w, height: bot - top}, style: {fill: col, stroke: col, lineWidth: 1.1}};
  return {type: 'group', children: [
    {type: 'line', shape: {x1: x, y1: yh, x2: x, y2: yl}, style: {stroke: col, lineWidth: 1}},
    body
  ]};
}

var peSeries = {
  name: '动态市盈率', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.peLine, showSymbol: false, symbol: 'none',
  lineStyle: {width: 1.6, color: BLUE}, itemStyle: {color: BLUE}, z: 7, emphasis: {disabled: true},
  markArea: {silent: true, itemStyle: {color: '#eef4fb'}, data: D.area.map(function (a, i) {
    return [{xAxis: a[0], itemStyle: {color: (i % 2 === 0) ? '#eef4fb' : '#ffffff'}}, {xAxis: a[1]}];
  })},
  markLine: {silent: true, symbol: 'none', data: (function () {
    var arr = [];
    if (D.med) {
      arr.push({yAxis: D.med, lineStyle: {color: '#8b97a5', type: 'dashed', width: 1},
        label: {show: true, formatter: 'PE 中位 ' + D.medVal.toFixed(2) + '×', position: 'insideStartTop',
          color: '#5b6675', fontSize: 11.5, fontWeight: 600,
          backgroundColor: 'rgba(255,255,255,.86)', padding: [2, 5], borderRadius: 3}});
    }
    for (var i = 0; i < D.bnd.length; i++) {
      arr.push({xAxis: D.bnd[i], lineStyle: {color: '#b9c6d6', type: 'dashed', width: 1}, label: {show: false}});
    }
    return arr;
  })()},
  markPoint: {symbol: 'circle', symbolSize: 7, itemStyle: {color: BLUE},
    data: D.mpPe.map(function (p) { return {coord: p.coord, label: lbl(p.label)}; })}
};

var option = {
  animation: false,
  textStyle: {fontFamily: '-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif'},
  grid: {left: 70, right: 138, top: 96, height: AX.plotH}, tooltip: {show: false},
  xAxis: {
    type: 'value', min: 0, max: AX.axisMax, interval: 1, boundaryGap: false,
    axisLine: {lineStyle: {color: '#8f9aa8'}}, axisTick: {show: false},
    axisLabel: {rotate: 90, color: '#3f4a57', fontSize: 12, margin: 10,
      formatter: function (v) {
        var r = Math.round(v);
        return (Math.abs(v - r) < 1e-6 && r >= 0 && r <= AX.axisMax - 1) ? String(AX.y0 + r) : '';
      }},
    splitLine: {show: false}, axisPointer: {show: false}
  },
  yAxis: {
    type: 'value', min: 0, max: AX.plotH, interval: 1,
    axisLine: {show: false}, axisTick: {show: false}, axisLabel: {show: false}, splitLine: {show: false}
  },
  series: [
    peSeries,
    {name: '前复权股价', type: 'custom', renderItem: renderCandle, yAxisIndex: 0, data: D.candles, z: 5},
    {name: '股价最高', type: 'scatter', yAxisIndex: 0, z: 8, symbol: 'circle', symbolSize: 8,
     itemStyle: {color: INK}, emphasis: {disabled: true}, tooltip: {show: false},
     data: D.mpPrice.map(function (p) { return {value: p.coord, label: lbl(p.label)}; })},
    {name: '近四季平均每股归母净利润', type: 'custom', renderItem: renderBar, yAxisIndex: 0, data: D.bars, z: 2}
  ]
};
chart.setOption(option);
"""
    echarts_js = ensure_echarts()
    app_js = APP_JS.replace('__DATA__', json.dumps(DATA, ensure_ascii=False, separators=(',', ':')))
    html = (HTML.replace('__CSS__', CSS)
            .replace('__TITLE__', title)
            .replace('__SUB__', sub)
            .replace('__LEG_PRICE__', L['price']).replace('__PRICE_UNIT__', L['price_unit'])
            .replace('__LEG_PE__', L['pe'])
            .replace('__LEG_BAR__', L['bar']).replace('__BAR_UNIT__', L['bar_unit'])
            .replace('__AXIS__', '\n    '.join(axis_html))
            .replace('__EXTLABELS__', '\n    '.join(ext_labels))
            .replace('__PILLS__', '\n    '.join(pills))
            .replace('__STARS__', '\n    '.join(stars_html))
            .replace('__TAKEAWAY__', takeaway)
            .replace('__FOOT__', foot)
            .replace('__ECHARTS__', echarts_js)
            .replace('__APP_JS__', app_js))
    meta = {'title': title, 'name': name, 'code': code, 'span_years': round(span_years, 1),
            'start': dates[0], 'end': END, 'pe_now': peNv, 'pe_med': round(pe_med, 2) if pe_med else None,
            'pe_last_valid': ({'date': pe_last_d, 'value': pe_last_v} if pe_last_v is not None else None),
            'eps_ttm_now': epsNv, 'bars': nb, 'zero_y': round(ZERO_Y, 1), 'stages': [(s['st_year'], s['en_year']) for s in stage_meta],
            'title_has_pe': has_pe, 'css_h': PAGE_H, 'png_h': 2 * PAGE_H, 'has_neg': has_neg,
            'index_mode': IDX,
            'axis_map': {'left': L['price'], 'right1': L['pe'], 'right2': L['bar']},
            'stars_in_blank': all(blank_flags),
            'ext_labels_no_overlap': all(not rect_overlap(ext_rects[i], ext_rects[j], pad=0)
                                        for i in range(len(ext_rects)) for j in range(i + 1, len(ext_rects))),
            'ext_labels': [{'text': re.search(r'>([^<]+)</div>', e).group(1),
                            'left': float(re.search(r'left:([\d.]+)px', e).group(1)),
                            'top': float(re.search(r'top:([\d.]+)px', e).group(1))} for e in ext_labels],
            'ai_notes': {'used': notes_used > 0, 'stages_from_ai': notes_used},
            'stage_facts': stage_facts}
    return html, meta

def find_chrome():
    env = os.environ.get('CHROME_PATH')
    cands = [env] if env else []
    cands += ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
              '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
              '/Applications/Chromium.app/Contents/MacOS/Chromium',
              shutil_which('google-chrome'), shutil_which('chromium'), shutil_which('chromium-browser'), shutil_which('chrome')]
    for c in cands:
        if c and os.path.exists(c):
            return c
    raise SystemExit('未找到 Chrome/Chromium/Edge，无法无头截图导出 PNG；可安装后重试或设置环境变量 CHROME_PATH。')

def shutil_which(x):
    if not x: return None
    for d in os.environ.get('PATH', '').split(':'):
        p = os.path.join(d, x)
        if os.path.exists(p): return p
    return None

def render_png(html_path, png_path, chrome, css_h=900):
    cmd = [chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-gpu-sandbox',
           '--disable-software-rasterizer', '--hide-scrollbars', f'--window-size=1600,{css_h}',
           '--force-device-scale-factor=2', f'--screenshot={png_path}',
           '--virtual-time-budget=9000', f'--user-data-dir={SKILL_DIR / ".cache" / "chrome-prof"}',
           'file://' + str(html_path.resolve())]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if not os.path.exists(png_path) or os.path.getsize(png_path) < 50000:
        raise SystemExit(f'Chrome 截图失败: rc={r.returncode} {r.stderr[-300:]}')

def main():
    ap = argparse.ArgumentParser(description='stock-cycle: A股周期复盘信息图生成器')
    ap.add_argument('code', help='6 位 A 股代码，如 600519 / 000858 / 300750')
    ap.add_argument('--out', default=os.getcwd(), help='PNG 输出目录（默认当前目录）')
    ap.add_argument('--name', default=None, help='覆盖股票名称（默认取东方财富简称）')
    ap.add_argument('--refresh', action='store_true', help='忽略本地缓存重新抓取数据')
    ap.add_argument('--keep-html', action='store_true', help='保留中间 HTML（调试用）')
    ap.add_argument('--prepare', action='store_true', help='只抓数并输出阶段事实 JSON（不渲染），供 AI 研究后写 notes')
    ap.add_argument('--notes', default=None, help='AI 总结的 ★框文案 JSON 文件；字段 stages[].{from,sub,lines[]}')
    ap.add_argument('--index', action='store_true', help='中证指数模式（如 000985 中证全指）：改用中证指数官方行情与 PE')
    args = ap.parse_args()

    if args.index:
        code = re.search(r'(\d{6})', str(args.code)).group(1)
        suffix = 'SH'
        data = get_index_data(code, refresh=args.refresh)
        m = build_index_model(data)
    else:
        code, prefix, suffix = normalize_code(args.code)
        data = get_data(code, prefix, suffix, refresh=args.refresh)
        m = build_model(data)
    notes = load_notes(args.notes) if args.notes else {}
    html, meta = build_poster(m, code, suffix, args.name, notes=notes)

    if args.prepare:
        out = {'prepare': True, 'code': meta['code'], 'name': meta['name'], 'start': meta['start'], 'end': meta['end'],
               'span_years': meta['span_years'], 'pe_now': meta['pe_now'], 'pe_med': meta['pe_med'],
               'pe_last_valid': meta['pe_last_valid'],
               'eps_ttm_now': meta['eps_ttm_now'], 'bars': meta['bars'], 'stages': meta['stage_facts'],
               'instructions': '研究各阶段重大事件/政策/业绩变化后写 notes.json：{"stages":[{"from":阶段起始年,"sub":"阶段副标题(<=12字)","lines":["第1行","第2行","第3行","→ 结论"]}]}，再以 --notes notes.json 运行渲染；数值请以 stages 里的 PE/EPS/股价为准。'}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = CACHE_DIR / (('IDX' if args.index else '') + code)
    work.mkdir(parents=True, exist_ok=True)
    html_path = work / f'poster_{code}.html'
    html_path.write_text(html, encoding='utf-8')
    name = meta['name'] or code
    png_name = f'{name}_周期复盘_三序列单图_{meta["start"][:4]}-{meta["end"][:4]}.png'
    png_path = out_dir / png_name
    chrome = find_chrome()
    render_png(html_path, png_path, chrome, meta['css_h'])
    try:
        os.chmod(png_path, 0o644)
        subprocess.run(['xattr', '-d', 'com.apple.quarantine', str(png_path)], capture_output=True)
    except Exception:
        pass
    if not args.keep_html:
        try: html_path.unlink()
        except Exception: pass
    meta['png'] = str(png_path)
    print(json.dumps(meta, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
