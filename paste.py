"""把複製的中信 00406A「投資組合」頁面文字匯入成快照

在中信網頁選好日期、按「看更多」，Ctrl+A、Ctrl+C 即可匯入。
用法： py paste.py            讀剪貼簿一次
       py paste.py --watch    剪貼簿自動監看模式（免切視窗，連續補多天超方便）
       py paste.py 檔案.txt   讀文字檔
"""
import argparse
import hashlib
import pathlib
import sys
import time
import webbrowser

from browse import parse_ctbc
from fetch import SNAP, save

CTBC_URL = "https://www.ctbcinvestments.com.tw/Etf/00682450/Combination"


def beep(kind="ok"):
    try:
        import winsound
        if kind == "ok":
            winsound.Beep(880, 90)
            winsound.Beep(1175, 130)
        elif kind == "dup":
            winsound.Beep(523, 80)
        else:
            winsound.Beep(330, 180)
    except Exception:
        pass


class ClipboardReader:
    """複用同一個隱藏的 Tk 視窗讀取剪貼簿，避免輪詢時反覆建立視窗"""

    def __init__(self):
        import tkinter
        self._tk = tkinter
        self.root = tkinter.Tk()
        self.root.withdraw()

    def get(self):
        try:
            return self.root.clipboard_get()
        except self._tk.TclError:
            return ""

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def missing_dates(limit=10):
    """對照 00981A 的近期交易日，列出 00406A 尚未匯入的日期"""
    have = {f.stem for f in (SNAP / "00406A").glob("*.json")} if (SNAP / "00406A").exists() else set()
    ref = sorted(f.stem for f in (SNAP / "00981A").glob("*.json")) if (SNAP / "00981A").exists() else []
    miss = [d for d in ref if d not in have]
    return sorted(have), miss[-limit:]


def import_text(t, quiet_not_ctbc=False):
    """匯入一段頁面文字，回傳 (status, message)
    status: 'new' | 'dup' | 'skip' | 'err'
    """
    t = t.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ").replace("　", " ")
    if "00406A" not in t:
        if quiet_not_ctbc:
            return "skip", ""
        return "err", "剪貼簿裡不是中信 00406A 的頁面。請在網頁按 Ctrl+A、Ctrl+C 再試一次。"
    try:
        s = parse_ctbc(t)
        if not s:
            return "err", "找不到資料日期或股票合計，請確認頁面已經載入完成。"
        log = []
        new = save("00406A", s, log)
    except ValueError as e:
        return "err", "沒有匯入：%s。請確認已按「看更多」再複製。" % e
    extra = ("\n  注意：" + "；".join(log)) if log else ""
    if new:
        return "new", "[%s] 已匯入 %d 檔持股！%s" % (s["date"], len(s["stocks"]), extra)
    return "dup", "[%s] 之前就有了（%d 檔），沒有變動。%s" % (s["date"], len(s["stocks"]), extra)


def watch():
    have, miss = missing_dates(10)
    print("=" * 60)
    print("  🐭 00406A 主動中信台灣收益 — 剪貼簿自動監看匯入模式")
    print("=" * 60)
    print("目前已存：%d 天%s" % (len(have), "（最新 %s）" % have[-1] if have else "（尚未匯入任何一天）"))
    if miss:
        print("近期尚未補的交易日（最多列 10 天）：")
        print("  " + "、".join(miss))
    print("-" * 60)
    print("操作方式（全程不用切換回這個視窗）：")
    print("  1. 按 [O] 直接開啟中信 00406A 官網（或自行打開）")
    print("     %s" % CTBC_URL)
    print("  2. 在網頁選日期 → 點「看更多」→ Ctrl+A、Ctrl+C")
    print("     聽到叮咚聲就是自動存好了！可連續切下一個日期重複複製。")
    print("  3. 全部複製完畢後，回到這裡按 [Enter]（或 Q）結束並自動重建上傳。")
    print("-" * 60, flush=True)

    try:
        import msvcrt
    except ImportError:
        msvcrt = None

    added = 0
    last_hash = None
    with ClipboardReader() as cb:
        # 先檢查啟動當下剪貼簿裡是否已經有複製好的 00406A 頁面
        init_text = cb.get()
        if init_text:
            last_hash = hashlib.sha1(init_text.encode("utf-8", "ignore")).hexdigest()
            st, msg = import_text(init_text, quiet_not_ctbc=True)
            if st == "new":
                added += 1
                beep("ok")
                print("  ✓ %s（本次累計 +%d 天）" % (msg, added), flush=True)
            elif st == "dup":
                print("  · %s" % msg, flush=True)
            elif st == "err":
                beep("err")
                print("  ⚠ %s" % msg, flush=True)

        print("正在監看剪貼簿…（按 [O] 開網頁，按 [Enter] 結束）", flush=True)
        try:
            while True:
                if msvcrt and msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("\r", "\n", "q", "Q", "\x1b"):
                        break
                    if ch in ("o", "O"):
                        print("  ↗ 正在用瀏覽器開啟中信 00406A 頁面…", flush=True)
                        webbrowser.open(CTBC_URL)
                cur = cb.get()
                if cur:
                    h = hashlib.sha1(cur.encode("utf-8", "ignore")).hexdigest()
                    if h != last_hash:
                        last_hash = h
                        st, msg = import_text(cur, quiet_not_ctbc=True)
                        if st == "new":
                            added += 1
                            beep("ok")
                            print("  ✓ %s（本次累計 +%d 天）" % (msg, added), flush=True)
                        elif st == "dup":
                            beep("dup")
                            print("  · %s" % msg, flush=True)
                        elif st == "err":
                            beep("err")
                            print("  ⚠ %s" % msg, flush=True)
                time.sleep(0.45)
        except KeyboardInterrupt:
            pass

    print("-" * 60)
    if added > 0:
        print("完成！本次共新增 %d 天 00406A 持股快照。" % added)
        return 0
    print("本次沒有匯入新的資料。")
    return 2


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="匯入中信 00406A 持股頁面文字")
    ap.add_argument("file", nargs="?", help="選填：要讀取的文字檔路徑")
    ap.add_argument("--watch", "-w", action="store_true", help="啟動剪貼簿自動監看模式")
    args = ap.parse_args()

    if args.watch:
        sys.exit(watch())

    if args.file:
        t = pathlib.Path(args.file).read_text("utf-8-sig")
    else:
        with ClipboardReader() as cb:
            t = cb.get()

    st, msg = import_text(t, quiet_not_ctbc=False)
    if st == "err":
        sys.exit(msg)
    print("00406A " + msg)


if __name__ == "__main__":
    main()
