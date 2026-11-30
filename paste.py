"""把複製的中信「投資組合」頁面文字匯入成快照

在中信網頁選好日期、按「看更多」，Ctrl+A、Ctrl+C，再執行 paste.bat。
用法： py paste.py            讀剪貼簿
       py paste.py 檔案.txt   讀文字檔
"""
import pathlib
import sys

from browse import parse_ctbc
from fetch import save


def clipboard():
    import tkinter
    root = tkinter.Tk()
    root.withdraw()
    try:
        return root.clipboard_get()
    except tkinter.TclError:
        return ""
    finally:
        root.destroy()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    t = pathlib.Path(sys.argv[1]).read_text("utf-8-sig") if len(sys.argv) > 1 else clipboard()
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    if "00406A" not in t:
        sys.exit("剪貼簿裡不是中信 00406A 的頁面。請在網頁按 Ctrl+A、Ctrl+C 再試一次。")
    try:
        s = parse_ctbc(t)
        if not s:
            sys.exit("找不到資料日期或股票合計，請確認頁面已經載入完成。")
        log = []
        new = save("00406A", s, log)
    except ValueError as e:
        sys.exit("沒有匯入：%s。請確認已按「看更多」再複製。" % e)
    print("00406A %s：%d 檔，%s" % (s["date"], len(s["stocks"]), "已匯入" if new else "之前就有了，沒有變動"))
    for x in log:
        print("注意：", x)


if __name__ == "__main__":
    main()
