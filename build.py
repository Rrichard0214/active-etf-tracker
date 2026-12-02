"""比對每日快照，推算買賣動向，輸出網頁用的 web/data.js

推算規則
1. 股數差 = 今日股數 - 前一份快照股數。
2. 同比例調整：若六成以上的持股（且至少 10 檔）都以幾乎相同的比例變動，
   視為申購／買回造成，該比例的部分算「被動」，其餘才算「主動」。
   不用流通單位數的變化率，因為單位數和實際買賣常差一天以上。
3. 除權、分割：參考價一天變動超過 11%（超過漲跌停）且股數反向變動，
   或多檔 ETF 的股數以完全相同且非整張的比例增加，標為疑似，不計入買賣。
"""
import collections
import datetime as dt
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from fetch import FUNDS, NAMES, SNAP  # noqa: E402

TOP_N = 10  # 網頁只顯示規模前幾大（2026-12-02 使用者決定）


def load():
    out = {}
    for etf in FUNDS:
        out[etf] = [json.loads(f.read_text("utf-8")) for f in sorted((SNAP / etf).glob("*.json"))]
    return out


def price_table(snaps):
    """每日每股參考價。優先用有揭露市值的投信（精確），否則由權重反推（估計）"""
    exact, est = {}, {}
    for days in snaps.values():
        for s in days:
            for x in s["stocks"]:
                k = (s["date"], x["code"])
                if x["amount"]:
                    exact[k] = x["amount"] / x["shares"]
                elif x["weight"] >= 0.2:  # 權重太小時捨入誤差過大
                    v = (x["weight"], x["weight"] / 100 * s["aum"] / x["shares"])
                    if k not in est or v > est[k]:
                        est[k] = v
    price = {k: v[1] for k, v in est.items()}
    price.update(exact)
    return price


def flow_ratio(a, b):
    """多數持股的共同變動比例；沒有共識就回傳 1（不校正）"""
    common = [c for c in a if c in b]
    if len(common) < 10:
        return 1.0
    ratios = [b[c] / a[c] for c in common]
    k = statistics.median(ratios)
    if abs(k - 1) < 0.002:
        return 1.0
    agree = sum(abs(r - k) <= 0.003 for r in ratios) / len(ratios)
    return k if agree >= 0.6 else 1.0


def diff_fund(etf, days, price):
    """回傳 [(日期, 前一日期, 共同比例, [逐檔變動])]"""
    res = []
    for p, n in zip(days, days[1:]):
        a = {x["code"]: x["shares"] for x in p["stocks"]}
        b = {x["code"]: x["shares"] for x in n["stocks"]}
        wa = {x["code"]: x["weight"] for x in p["stocks"]}
        wb = {x["code"]: x["weight"] for x in n["stocks"]}
        k = flow_ratio(a, b)
        rows = []
        for c in sorted(set(a) | set(b)):
            s0, s1 = a.get(c, 0), b.get(c, 0)
            if s0 == s1 and k == 1:
                continue
            d = s1 - s0
            passive = 0
            if s0 and s1 and k != 1:
                passive = s0 * (k - 1)
                if abs(d - passive) <= max(1000, s0 * 0.003):
                    passive = d
            if d == 0 and round(passive) == 0:
                continue
            p0, p1 = price.get((p["date"], c)), price.get((n["date"], c))
            kind = "new" if not s0 else "exit" if not s1 else "add" if d > 0 else "cut"
            split = False
            if s0 and s1 and p0 and p1:
                r, q = s1 / s0, p1 / p0
                split = (abs(q - 1) > 0.11 and abs(r * q - 1) < 0.11 and (r - 1) * (q - 1) < 0)
            rows.append({"c": c, "k": kind, "s0": s0, "s1": s1, "d": d, "act": d - passive,
                         "p": p1 or p0, "w0": wa.get(c, 0), "w1": wb.get(c, 0), "split": split})
        res.append((n["date"], p["date"], k, rows))
    return res


def mark_stock_dividends(diffs):
    """多檔 ETF 同一天以相同的非整張比例增加 → 疑似配股"""
    groups = collections.defaultdict(list)
    for etf, res in diffs.items():
        for date, _, _, rows in res:
            for r in rows:
                if r["k"] == "add":
                    groups[date, r["c"]].append(r)
    for g in groups.values():
        odd = [r for r in g if r["d"] % 1000]
        if len(odd) >= 2:
            rs = [r["s1"] / r["s0"] for r in odd]
            if max(rs) - min(rs) < 0.0005:
                for r in odd:
                    r["split"] = True


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    snaps = load()
    price = price_table(snaps)
    names = {}
    for days in snaps.values():
        for s in days:
            for x in s["stocks"]:
                names.setdefault(x["code"], x["name"])
    if NAMES.exists():
        official = json.loads(NAMES.read_text("utf-8"))
        names.update({c: official[c] for c in names if c in official})

    diffs = {e: diff_fund(e, d, price) for e, d in snaps.items()}
    mark_stock_dividends(diffs)

    # 當天沒有參考價的小部位：用同一檔股票最接近日期的參考價估金額
    # （只用於金額；除權偵測仍只看當天價格）
    by_code = collections.defaultdict(list)
    for (date, c), v in price.items():
        by_code[c].append((dt.date.fromisoformat(date), v))
    rough = {}
    for days in snaps.values():
        for s in days:
            for x in s["stocks"]:
                if x["weight"] > 0:
                    rough[x["code"]] = x["weight"] / 100 * s["aum"] / x["shares"]
    for res in diffs.values():
        for date, _, _, rows in res:
            d0 = dt.date.fromisoformat(date)
            for r in rows:
                if not r["p"]:
                    near = min(by_code[r["c"]], key=lambda t: abs(t[0] - d0), default=None)
                    r["p"] = near[1] if near else rough.get(r["c"])

    # 網頁只放規模前 TOP_N 大（依 rank.json）；其餘照樣抓存，排名升上來時才有歷史可比
    rank = json.loads((ROOT / "data" / "rank.json").read_text("utf-8"))
    top = {x[0] for x in rank["list"][:TOP_N]}
    funds, changes, holdings, hist = {}, [], {}, {}
    for etf, (name, co, _) in FUNDS.items():
        days = snaps[etf]
        if not days or etf not in top:
            continue
        ks = {date: round(k, 5) for date, _, k, _ in diffs[etf] if k != 1}
        funds[etf] = {"name": name, "co": co,
                      "days": [[s["date"], s["units"], s["nav"], s["aum"]] for s in days], "flow": ks}
        holdings[etf] = [[x["code"], x["shares"], x["weight"]]
                         for x in sorted(days[-1]["stocks"], key=lambda x: -x["weight"])]
        # 個股歷史只存變動點，網頁端再展開
        h = collections.defaultdict(list)
        prev = {}
        for s in days:
            cur = {x["code"]: x["shares"] for x in s["stocks"]}
            for c in set(cur) | set(prev):
                if cur.get(c, 0) != prev.get(c, 0):
                    h[c].append([s["date"], cur.get(c, 0)])
            prev = cur
        hist[etf] = h
        for date, pdate, _, rows in diffs[etf]:
            for r in rows:
                changes.append([date, etf, r["c"], r["k"], round(r["s0"]), round(r["s1"]), round(r["act"]),
                                round(r["p"], 2) if r["p"] else None, r["w0"], r["w1"], int(r["split"])])
    dates = sorted({d[0] for f in funds.values() for d in f["days"]})
    status = ROOT / "data" / "status.json"
    data = {"built": dt.datetime.now().isoformat(timespec="minutes"),
            "status": json.loads(status.read_text("utf-8")) if status.exists() else None,
            "rank": rank,
            "dates": dates, "names": names, "funds": funds,
            "changes": changes, "holdings": holdings, "hist": hist}
    out = ROOT / "web" / "data.js"
    out.parent.mkdir(exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    out.write_text("window.DATA=" + text + ";", "utf-8")
    print("已輸出 %d 筆變動、%d 個交易日，data.js %.0f KB" % (len(changes), len(dates), out.stat().st_size / 1024))


if __name__ == "__main__":
    main()
