"""用本機 Edge／Chrome 開安聯的公開頁面，讀畫面上的持股表格；也負責解析中信貼上的文字

只像一般訪客一樣開頁面、點「顯示更多」，然後讀畫面文字。
中信的網站防護會擋程式開的瀏覽器（2026-11-30 實測），所以不自動讀，改由 paste.py 匯入。
不偽裝瀏覽器、不取用網站權杖、不直接呼叫網站 API；被擋就停止，不繞過。
只用 Python 標準函式庫，透過瀏覽器內建的 DevTools 介面操作（只開在本機）。
"""
import base64
import json
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

from fetch import Blocked, iso, snap, stock

EXES = [os.path.expandvars(p) for p in (
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe")]
ALLIANZ = "https://etf.allianzgi.com.tw/etf-info/%s?tab=4"


class Browser:
    """一個無視窗瀏覽器分頁，使用用完即丟的暫存設定檔（不碰使用者的瀏覽器資料）"""

    def __enter__(self):
        exe = next((p for p in EXES if pathlib.Path(p).exists()), None)
        if not exe:
            raise RuntimeError("找不到 Edge 或 Chrome")
        self.dir = tempfile.mkdtemp(prefix="etf-browse-")
        self.sock = None
        self.n = 0
        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + self.dir,
             "--no-first-run", "--no-default-browser-check", "--disable-extensions",
             "--lang=zh-TW", "--window-size=1280,900", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self._connect()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        try:
            if self.sock:
                self.call("Browser.close")
        except Exception:
            pass
        try:
            self.proc.wait(8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(5)
        if self.sock:
            self.sock.close()
        time.sleep(0.5)
        shutil.rmtree(self.dir, ignore_errors=True)

    def _connect(self):
        f = pathlib.Path(self.dir) / "DevToolsActivePort"
        end = time.time() + 20
        while not (f.exists() and f.read_text().strip()):
            if time.time() > end:
                raise RuntimeError("瀏覽器沒有啟動")
            time.sleep(0.2)
        port = int(f.read_text().split()[0])
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with local.open("http://127.0.0.1:%d/json" % port, timeout=10) as r:
            page = next(t for t in json.loads(r.read()) if t["type"] == "page")
        path = page["webSocketDebuggerUrl"].split(str(port), 1)[1]
        s = socket.create_connection(("127.0.0.1", port), timeout=40)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, port, key)).encode())
        self.sock, self.buf = s, b""
        while b"\r\n\r\n" not in self.buf:
            self.buf += self._recv()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise RuntimeError("無法連上瀏覽器")

    def _recv(self):
        d = self.sock.recv(65536)
        if not d:
            raise RuntimeError("瀏覽器中斷連線")
        return d

    def _take(self, n):
        while len(self.buf) < n:
            self.buf += self._recv()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, op, data):
        n = len(data)
        size = (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n) if n < 65536
                else bytes([0xFF]) + struct.pack(">Q", n))
        mask = os.urandom(4)
        self.sock.sendall(bytes([0x80 | op]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _message(self):
        out = b""
        while True:
            b0, b1 = self._take(2)
            n = b1 & 127
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            data = self._take(n)
            op = b0 & 15
            if op == 9:
                self._send(10, data)
            elif op == 8:
                raise RuntimeError("瀏覽器中斷連線")
            elif op in (0, 1):
                out += data
                if b0 & 128:
                    return json.loads(out)

    def call(self, method, **params):
        self.n += 1
        self._send(1, json.dumps({"id": self.n, "method": method, "params": params}).encode())
        while True:
            m = self._message()
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"].get("message"))
                return m["result"]

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError("頁面操作失敗：" + str(r["exceptionDetails"].get("text")))
        return r["result"].get("value")

    def text(self):
        t = self.js("document.body ? document.title + '\\n' + document.body.innerText : ''") or ""
        if re.search(r"nexusguard|access denied|request blocked|has been blocked|page blocked|403 forbidden|captcha", t, re.I):
            raise Blocked("網站防護拒絕了瀏覽器讀取")
        return t

    def open(self, url):
        r = self.call("Page.navigate", url=url)
        if r.get("errorText"):
            raise RuntimeError("頁面打不開：" + r["errorText"])

    def wait(self, ok, secs=20):
        """等到 ok(畫面文字) 有結果；逾時回傳 None"""
        end = time.time() + secs
        while time.time() < end:
            v = ok(self.text())
            if v:
                return v
            time.sleep(0.4)
        return None

    def click(self, label):
        """點畫面上文字完全等於 label 的元素"""
        return self.js("(()=>{const e=[...document.querySelectorAll('button,a,p,span,div')].filter(e=>"
                       "e.innerText&&e.innerText.trim()===%s&&e.offsetParent).pop();"
                       "if(e)e.click();return !!e})()" % json.dumps(label))


def num_after(label, t):
    m = re.search(re.escape(label) + r"\s*(?:NTD|TWD\$)?\s*([\d,]+(?:\.\d+)?)", t)
    if not m:
        raise ValueError("頁面格式改變，找不到「%s」" % label)
    return m[1]


def rows(section, total):
    """從畫面文字解析股票列，並用序號連續、權重合計確認沒有漏列"""
    flat = "|".join(x.strip() for x in re.split(r"[\t\n]+", section) if x.strip())
    found = re.findall(r"(?:^|(?<=\|))(\d{1,3})\|(\d{4}[0-9A-Z]{0,2})\|([^|]+)\|(?:([^|]+)\|)?"
                       r"([\d,]+(?:\.\d+)?)\|(\d+\.\d+)%?(?=\||$)", flat)
    if [int(r[0]) for r in found] != list(range(1, len(found) + 1)) or not found:
        raise ValueError("持股表序號不連續（讀到 %d 列）" % len(found))
    st = [stock(r[1], r[2], r[4], r[5]) for r in found]
    w = sum(s["weight"] for s in st)
    if abs(w - total) > 0.02 + 0.006 * len(st):  # 每列四捨五入誤差
        raise ValueError("權重合計 %.2f 與網頁的 %.2f 不符，可能漏列" % (w, total))
    return st


def parse_ctbc(t):
    m = re.search(r"基金資產 \(資料日期：(\d{4}/\d+/\d+)\)", t)
    total = re.search(r"股票合計\s*([\d.]+)", t)
    if not m or not total:
        return None
    sec = t[:total.start()]
    if re.search(r"\n股票代碼\s*\n", sec):
        # 手機版是卡片：每個值前面一行欄名，去掉欄名就和電腦版表格一樣
        sec = sec[re.search(r"\n序號\s*\n", sec).start():]
        sec = re.sub(r"(?m)^\s*(序號|股票代碼|中文名稱|英文名稱|股數|權重\(%\))\s*$", "", sec)
    else:
        sec = sec.split("權重(%)", 1)[1]
    return snap(iso(m[1]), num_after("基金資產總淨值(台幣)", t), num_after("基金在外流通單位數", t),
                num_after("基金每單位淨值(台幣)", t), rows(sec, float(total[1])))


def parse_allianz(t):
    m = re.search(r"資料日期\s*:\s*(\d{4}/\d+/\d+)", t)
    total = re.search(r"股票 \(([\d.]+)%\)", t)
    if not m or not total:
        return None
    sec = re.split(r"\n期貨\s*\n", t[total.end():])[0]
    return snap(iso(m[1]), num_after("基金淨值資產價值", t), num_after("基金在外流通單位數", t),
                num_after("基金每單位淨值", t), rows(sec, float(total[1])))


def allianz(code):
    """頁面沒有日期查詢，只有最新一天"""
    with Browser() as b:
        b.open(ALLIANZ % code)
        if not b.wait(lambda t: re.search(r"股票 \([\d.]+%\)", t) and "顯示更多" in t):
            raise ValueError("安聯頁面沒有出現持股")
        b.click("不接受")  # Cookie 只用必要的
        time.sleep(0.5)
        b.click("顯示更多")
        b.wait(lambda t: "顯示更多" not in t, 5)
        s = parse_allianz(b.text())
        if not s:
            raise ValueError("安聯頁面找不到資料日期或股票合計")
        return s

