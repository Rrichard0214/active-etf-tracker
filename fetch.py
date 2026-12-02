"""抓取各家投信主動式台股 ETF 的每日持股，存成 data/snapshots/<代號>/<日期>.json

用法： py fetch.py [--days 35]
只用 Python 標準函式庫。已抓過的日期不會重抓。
"""
import argparse
import datetime as dt
import html as htmllib
import http.cookiejar
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
SNAP = ROOT / "data" / "snapshots"
TRIED = ROOT / "data" / "tried.json"
NAMES = ROOT / "data" / "names.json"
UA = "active-etf-tracker/1.0"
DELAY = 0.8  # 每次請求間隔秒數，避免造成對方網站負擔

# 代號: (名稱, 投信, 該投信內部的基金代碼)
FUNDS = {
    "00981A": ("主動統一台股增長", "統一", "49YTW"),
    "00403A": ("主動統一升級50", "統一", "63YTW"),
    "00980A": ("主動野村臺灣優選", "野村", "00980A"),
    "00985A": ("主動野村台灣50", "野村", "00985A"),
    "00999A": ("主動野村臺灣高息", "野村", "00999A"),
    "00982A": ("主動群益台灣強棒", "群益", "399"),
    "00992A": ("主動群益科技創新", "群益", "500"),
    "00415A": ("主動群益核心50", "群益", "504"),
    "00991A": ("主動復華未來50", "復華", "ETF23"),
    "00418A": ("主動復華台灣新星", "復華", "ETF27"),
    "00400A": ("主動國泰動能高息", "國泰", "EA"),
    "00405A": ("主動富邦台灣龍耀", "富邦", "00405A"),
    "00407A": ("主動凱基台灣", "凱基", "J024"),
    "00984A": ("主動安聯台灣高息", "安聯", "E0001"),  # 用本機瀏覽器讀公開頁面，只有最新一天
    "00406A": ("主動中信台灣收益", "中信", "00682450"),  # 網站不允許程式讀取，用 paste.bat 貼上匯入
}

opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


class Blocked(Exception):
    """對方網站拒絕程式存取。不嘗試繞過。"""


def http(url, body=None, form=None):
    headers = {"User-Agent": UA}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json; charset=utf-8"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
    time.sleep(DELAY)
    with opener.open(urllib.request.Request(url, data=data, headers=headers), timeout=40) as r:
        text = r.read().decode("utf-8-sig")
    if "nexusguard.com/errpage" in text:
        raise Blocked("網站防護拒絕了這次請求")
    return text


def num(v):
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    return float(re.sub(r"[,%\s]", "", v) or 0)


def iso(v):
    """把各家的日期格式統一成 YYYY-MM-DD；無效日期回傳 None"""
    m = re.match(r"/Date\((-?\d+)\)/", v or "")
    if m:
        ms = int(m[1])
        if ms <= 0:
            return None
        t = dt.datetime(1970, 1, 1) + dt.timedelta(milliseconds=ms, hours=8)
        return t.date().isoformat()
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", v or "")
    if not m or int(m[1]) < 2000:
        return None
    return "%s-%02d-%02d" % (m[1], int(m[2]), int(m[3]))


def stock(code, name, shares, weight, amount=None):
    return {"code": str(code).strip(), "name": str(name).strip(),
            "shares": num(shares), "weight": num(weight),
            "amount": num(amount) if amount is not None else None}


def snap(date, nav, units, price, stocks):
    stocks = [s for s in stocks if re.match(r"^\d{4}[0-9A-Z]{0,2}$", s["code"]) and s["shares"] > 0]
    return {"date": date, "aum": num(nav), "units": num(units), "nav": num(price), "stocks": stocks}


# 以下各函式：給「查詢日」，回傳快照或 None。
# 統一、群益的查詢日是「申購買回清單公告日」，內容是前一交易日的持股，
# 所以一律以回傳內容裡的資料日期為準。

def get_uni(code, day):
    roc = "%d/%02d/%02d" % (day.year - 1911, day.month, day.day)
    j = json.loads(http("https://www.ezmoney.com.tw/ETF/Transaction/GetPCF",
                        {"fundCode": code, "date": roc, "specificDate": True}))
    pcf = {x["PCFCode"]: x for x in j["pcf"]}
    if not pcf.get("NAV") or not pcf["NAV"]["Amount"]:
        return None
    date = iso(pcf["NAV"]["TranDate"])
    st = []
    for a in j["asset"] or []:
        if a["AssetCode"] == "ST":
            for d in a["Details"] or []:
                st.append(stock(d["DetailCode"], d["DetailName"], d["Share"], d["NavRate"], d["Amount"]))
    return snap(date, pcf["NAV"]["Amount"], pcf["OUT_UNIT"]["Amount"], pcf["P_UNIT"]["Amount"], st)


def get_uni_latest(code):
    import html
    page = http("https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=" + code)
    m = re.search(r'id="DataAsset"[^>]*data-content="([^"]*)"', page)
    if not m:
        raise ValueError("頁面格式改變，找不到 DataAsset")
    a = {x["AssetCode"]: x for x in json.loads(html.unescape(m[1]))}
    det = a["ST"]["Details"]
    return snap(iso(det[0]["TranDate"]), a["NAV"]["Value"], a["OUT_UNIT"]["Value"], a["P_UNIT"]["Value"],
                [stock(d["DetailCode"], d["DetailName"], d["Share"], d["NavRate"], d["Amount"]) for d in det])


def get_nomura(code, day):
    j = json.loads(http("https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundAssets",
                        {"FundID": code, "SearchDate": day.isoformat()}))
    d = (j.get("Entries") or {}).get("Data") or {}
    if not d.get("FundAsset"):
        return None
    st = []
    for t in d["Table"]:
        if t["TableTitle"] == "股票":
            st = [stock(*r[:4]) for r in t["Rows"]]
    f = d["FundAsset"]
    return snap(iso(f["NavDate"]), f["Aum"], f["Units"], f["Nav"], st)


def get_capital(code, day):
    body = {"fundId": code, "date": day.isoformat() if day else None}
    j = json.loads(http("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback", body))
    d = j.get("data")
    if not d or not d.get("stocks"):
        return None
    p = d["pcf"]
    return snap(iso(p["date2"]), p["nav"], p["totUnit"], p["pUnit"],
                [stock(s["stocNo"], s["stocName"], s["share"], s["weight"]) for s in d["stocks"]])


def get_fuhhwa(code, day):
    q = urllib.parse.urlencode({"fundID": code, "qDate": day.strftime("%Y/%m/%d")})
    j = json.loads(http("https://www.fhtrust.com.tw/api/assets?" + q))
    r = j.get("result") or []
    if not r or not r[0].get("detail"):
        return None
    r = r[0]
    st = [stock(s["stockid"], s["stockname"], s["qshare"], s["prate_addaccint"], s["mvalue"])
          for s in r["detail"] if s["ftype"] == "股票"]
    return snap(iso(r["dDate"]), r["pcf_FundNav"], r["pcf_FundQissue"], r["pcf_Fundpnav"], st)


def get_cathay(code, day):
    q = urllib.parse.urlencode({"FundCode": code, "SearchDate": day.isoformat()})
    base = "https://cwapi.cathaysite.com.tw/api/ETF/"
    r = json.loads(http(base + "GetETFDetailStockList?" + q)).get("result")
    if not r:
        return None
    a = json.loads(http(base + "GetETFAssets?" + q))["result"]
    return snap(iso(a["preDate"]), a["fundNav"], a["fundOutstandingShares"], a["fundPerNav"],
                [stock(s["stockCode"], s["stockName"], s["volumn"], s["weights"]) for s in r])


def text_of(h):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", h)))


def table_rows(h, n):
    """取出第一欄是股票代號、共 n 欄的表格列（同一代號只取一次）"""
    out = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        td = [text_of(x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(td) == n and re.match(r"^\d{4}[0-9A-Z]{0,2}$", td[0]):
            out.setdefault(td[0], td)
    return list(out.values())


def grab(pat, t):
    m = re.search(pat, t)
    if not m:
        raise ValueError("頁面格式改變：" + pat)
    return m[1]


def get_fubon(code, day):
    h = http("https://websys.fsit.com.tw/FubonETF/Trade/Assets.aspx?" + urllib.parse.urlencode(
        {"stkId": code, "ddate": day.strftime("%Y/%m/%d"), "lan": "TW"}))
    t = text_of(h)
    rows = table_rows(h, 5)
    if not rows:
        return None
    return snap(iso(grab(r"資料日期：\s*(\d{4}/\d+/\d+)", t)),
                grab(r"基金淨資產\(新台幣\)\s*([\d,]+)", t),
                grab(r"流通單位數\(單位\)\s*([\d,]+)", t),
                grab(r"每單位淨值\(新台幣\)\s*([\d.]+)", t),
                [stock(r[0], r[1], r[2], r[4], r[3]) for r in rows])


def get_kgi(code, day):
    h = http("https://www.kgifund.com.tw/Fund/RedemptionVC",
             form={"fundID": code, "queryDate": day.strftime("%Y/%m/%d") if day else ""})
    rows = table_rows(h, 4)
    if not rows:
        return None
    t = text_of(h)
    return snap(iso(grab(r"\((\d{4}/\d+/\d+)\)\s*每受益權單位淨資產價值", t)),
                grab(r"基金淨資產價值\(元\)\s*TWD\$\s*([\d,]+)", t),
                grab(r"已發行受益權單位總數\s*([\d,]+)", t),
                grab(r"每受益權單位淨資產價值\(元\)\s*TWD\$\s*([\d.]+)", t),
                [stock(*r) for r in rows])


def get_allianz_latest(code):
    import browse  # 會開無視窗的 Edge，只有安聯需要
    return browse.allianz(code)


def fetch_rank():
    """投資國內的主動式 ETF 依「台股現貨」規模排名：發行單位數 × 收盤價 × 最新快照的股票權重合計。
    期貨、現金不算；沒有追蹤持股的 ETF 以基金規模當上限。"""
    info = json.loads(http("https://openapi.twse.com.tw/v1/opendata/t187ap47_L"))
    close = {x["Code"]: x for x in json.loads(http("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"))}
    size = {}
    for x in info:
        c = x["基金代號"].strip()
        kind = x["基金類型"]
        if "主動" not in kind or not kind.startswith("國內") or c not in close:
            continue
        size[c] = (x["基金簡稱"].strip(), num(x["發行單位數/轉換數"]) * num(close[c]["ClosingPrice"]))
    d = close[next(iter(size))]["Date"] if size else ""
    try:  # 上櫃的主動式 ETF（櫃買中心沒有基金類型，Capitals 為發行單位數）
        for x in json.loads(http("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")):
            c = x["SecuritiesCompanyCode"].strip()
            if c.startswith("00") and c.endswith("A") and x["CompanyName"].startswith("主動") and c not in size:
                size[c] = (x["CompanyName"].strip(), num(x["Capitals"]) * num(x["Close"]))
    except Exception as e:
        print("  上櫃 ETF 取得失敗，排名先不含上櫃：", e)
    out = []
    for c, (name, v) in size.items():
        files = sorted((SNAP / c).glob("*.json"))
        if files:
            w = sum(x.get("weight") or 0 for x in json.loads(files[-1].read_text("utf-8"))["stocks"])
            if 30 < w <= 101:
                v *= min(w, 100) / 100
        out.append([c, name, round(v)])
    if len(out) < 15:
        raise ValueError("規模排名只有 %d 檔" % len(out))
    out.sort(key=lambda r: -r[2])
    (ROOT / "data" / "rank.json").write_text(json.dumps(
        {"date": "%d-%s-%s" % (int(d[:-4]) + 1911, d[-4:-2], d[-2:]), "list": out}, ensure_ascii=False), "utf-8")


GET = {"統一": get_uni, "野村": get_nomura, "群益": get_capital, "復華": get_fuhhwa,
       "國泰": get_cathay, "富邦": get_fubon, "凱基": get_kgi}
LATEST = {"統一": get_uni_latest, "群益": lambda c: get_capital(c, None), "凱基": lambda c: get_kgi(c, None),
          "安聯": get_allianz_latest}


def check(s):
    """資料不合理就不存，避免產生假的買賣訊號"""
    if not s["date"]:
        raise ValueError("沒有資料日期")
    if s["date"] > dt.date.today().isoformat():
        raise ValueError("資料日期在未來：" + s["date"])
    if len(s["stocks"]) < 5:
        raise ValueError("持股只有 %d 檔" % len(s["stocks"]))
    if s["units"] <= 0 or s["aum"] <= 0:
        raise ValueError("淨資產或單位數為 0")
    codes = [x["code"] for x in s["stocks"]]
    if len(codes) != len(set(codes)):
        raise ValueError("股票代號重複")
    w = sum(x["weight"] for x in s["stocks"])
    if not 1 <= w <= 130:  # 新成立的基金建倉期權重可能很低
        raise ValueError("權重合計 %.1f%% 不合理" % w)


def save(etf, s, log):
    check(s)
    f = SNAP / etf / (s["date"] + ".json")
    text = json.dumps(s, ensure_ascii=False, separators=(",", ":"))
    if f.exists():
        if f.read_text("utf-8") != text:
            old = json.loads(f.read_text("utf-8"))
            key = lambda z: {x["code"]: x["shares"] for x in z["stocks"]}
            if key(old) == key(s):
                return False  # 只差捨入或來源頁面不同
            log.append("%s %s 持股與先前不同，已更新" % (etf, s["date"]))
        else:
            return False
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, "utf-8")
    return True


def fetch_names():
    """證交所／櫃買中心的公司簡稱，統一各家投信不同的寫法"""
    # 從上次的結果開始，某個來源失敗時才不會弄丟名稱
    out = json.loads(NAMES.read_text("utf-8")) if NAMES.exists() else {}
    for url, kc, kn in (
        ("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "公司代號", "公司簡稱"),
        ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", "SecuritiesCompanyCode", "CompanyAbbreviation"),
    ):
        try:
            for x in json.loads(http(url)):
                if x.get(kc) and x.get(kn):
                    out[x[kc].strip()] = x[kn].strip()
        except Exception as e:
            print("  公司簡稱取得失敗（不影響持股）：", url, e)
    if out:
        NAMES.write_text(json.dumps(out, ensure_ascii=False), "utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=35, help="往回補幾個日曆天")
    days = ap.parse_args().days
    SNAP.mkdir(parents=True, exist_ok=True)
    tried = json.loads(TRIED.read_text("utf-8")) if TRIED.exists() else {}
    today = dt.date.today()
    log, status = [], {}
    for etf, (name, co, code) in FUNDS.items():
        new, err, streak = 0, None, 0
        done = set(tried.get(etf, []))
        if co in LATEST:
            try:
                s = LATEST[co](code)
                new += bool(s and save(etf, s, log))
            except Exception as e:
                err = "%s: %s" % (type(e).__name__, e)
        for back in range(days, -1, -1) if co in GET else ():
            day = today - dt.timedelta(days=back)
            if day.weekday() >= 5 or day.isoformat() in done:
                continue
            try:
                s = GET[co](code, day)
                if s:
                    new += save(etf, s, log)
                # 超過 5 天的查詢日不會再變，記下來不重查
                if back > 5 or (s and back > 2):
                    done.add(day.isoformat())
                streak = 0
                if s:
                    err = None
            except Blocked as e:
                err = str(e)
                break
            except ValueError as e:
                # 剛成立尚未開始建倉的歷史日（持股 0 檔），超過 5 天就記錄不再重查
                if "持股只有 0 檔" in str(e) and back > 5:
                    done.add(day.isoformat())
                    streak = 0
                    continue
                err = "%s %s: %s" % (day, type(e).__name__, e)
                streak += 1
                if streak >= 3:
                    break
            except Exception as e:
                err = "%s %s: %s" % (day, type(e).__name__, e)
                streak += 1
                if streak >= 3:
                    break
        tried[etf] = sorted(done)
        TRIED.write_text(json.dumps(tried, indent=0), "utf-8")
        files = sorted((SNAP / etf).glob("*.json"))
        last = files[-1].stem if files else None
        status[etf] = {"last": last, "error": err}
        print("%s %s：新增 %d 天，共 %d 天，最新 %s%s" % (
            etf, name, new, len(files), last, "  ⚠ " + err if err else ""), flush=True)
    fetch_names()
    try:
        fetch_rank()
    except Exception as e:
        print("  規模排名取得失敗，沿用上次結果：", e)
    for x in log:
        print("注意：", x)
    (ROOT / "data" / "status.json").write_text(json.dumps(
        {"at": dt.datetime.now().isoformat(timespec="minutes"), "funds": status},
        ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
