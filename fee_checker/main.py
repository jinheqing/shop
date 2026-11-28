# -*- coding: utf-8 -*-
"""群收款核对小工具 —— 界面入口。

用法：添加截图 -> 开始识别 -> （可人工修正识别结果）-> 导入名单 -> 开始核对 -> 导出。
"""
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import core

APP_TITLE = "群收款核对小工具"

# 核对状态 -> 显示颜色
STATUS_TAG = {
    "已足额": "ok", "未足额": "part", "未交": "none",
    "名单外": "extra", "未识别姓名": "extra", "未设应交": "unset",
}


def _parse_amount(s: str) -> float | None:
    s = (s or "").strip().replace("¥", "").replace("￥", "").replace("元", "")
    s = s.replace(",", "").replace("，", "")
    if not s:
        return None
    try:
        return round(float(s), 2)
    except ValueError:
        return None


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(APP_TITLE)
        root.geometry("1040x660")
        root.minsize(880, 560)

        self.images: list[str] = []
        self.records: list[core.PaymentRecord] = []
        self.roster: list[core.RosterEntry] = []
        self.roster_desc = "未导入"
        self.rows: list[core.CompareRow] = []
        self.summary = ""
        self.q: queue.Queue = queue.Queue()

        self._build_ui()
        root.after(120, self._poll)

    # ------------------------------------------------------------ 界面

    def _build_ui(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        main = ttk.Frame(self.root, padding=8)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(1, weight=1)
        main.rowconfigure(1, weight=1)

        # ---------- 第一行工具栏 ----------
        bar1 = ttk.Frame(main)
        bar1.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        ttk.Button(bar1, text="添加截图", command=self.add_images).pack(side="left")
        ttk.Button(bar1, text="清空截图", command=self.clear_images).pack(side="left", padx=(4, 16))

        ttk.Label(bar1, text="统一应交金额:").pack(side="left")
        self.var_default = tk.StringVar(value="")
        ent = ttk.Entry(bar1, textvariable=self.var_default, width=8)
        ent.pack(side="left", padx=4)
        ttk.Label(bar1, text="元（个别不同者以名单为准）").pack(side="left")

        ttk.Button(bar1, text="导入名单文件", command=self.load_roster).pack(side="left", padx=(16, 4))
        ttk.Button(bar1, text="粘贴名单", command=self.paste_roster).pack(side="left")
        ttk.Button(bar1, text="使用说明", command=self.show_help).pack(side="right")

        self.lbl_roster = ttk.Label(main, text="名单：未导入（可导入 Excel/CSV 或直接粘贴）",
                                    foreground="#52525B")
        self.lbl_roster.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 4))

        # ---------- 左侧：截图列表 ----------
        left = ttk.LabelFrame(main, text=" 截图（可一次选多张） ", padding=6)
        left.grid(row=2, column=0, sticky="nsew", padx=(0, 8))
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)

        self.lst_images = tk.Listbox(left, width=34, activestyle="none")
        self.lst_images.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.lst_images.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.lst_images.config(yscrollcommand=sb.set)

        self.btn_run = ttk.Button(left, text="开始识别", command=self.start_recognize)
        self.btn_run.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        # ---------- 右侧：两个结果页 ----------
        nb = ttk.Notebook(main)
        nb.grid(row=2, column=1, sticky="nsew")
        nb.columnconfigure(0, weight=1)
        nb.rowconfigure(0, weight=1)

        # 页 1：识别记录
        tab1 = ttk.Frame(nb, padding=6)
        nb.add(tab1, text=" ① 识别记录 ")
        tab1.columnconfigure(0, weight=1)
        tab1.rowconfigure(1, weight=1)
        self.tree_rec = self._make_tree(tab1, row=1,
                                        cols=("name", "amount", "source", "note"),
                                        widths=(140, 100, 150, 260),
                                        texts=("姓名", "金额(元)", "来源截图", "说明"))
        ttk.Label(tab1, text="双击「姓名/金额」可人工修正；选中行按 Delete 删除；改完再到 ② 开始核对",
                  foreground="#52525B").grid(row=0, column=0, sticky="w")
        self.tree_rec.bind("<Double-1>", self._edit_record)
        self.tree_rec.bind("<Delete>", self._delete_record)

        # 页 2：核对结果
        tab2 = ttk.Frame(nb, padding=6)
        nb.add(tab2, text=" ② 核对结果 ")
        tab2.columnconfigure(0, weight=1)
        tab2.rowconfigure(1, weight=1)
        self.lbl_summary = ttk.Label(tab2, text="尚未核对", foreground="#4B3FE3",
                                     font=("", 11, "bold"))
        self.lbl_summary.grid(row=0, column=0, sticky="w")
        self.tree_cmp = self._make_tree(tab2, row=1,
                                        cols=("name", "expect", "paid", "diff", "status", "note"),
                                        widths=(130, 90, 90, 90, 90, 300),
                                        texts=("姓名", "应交(元)", "实交(元)", "差额(元)", "状态", "说明"))
        for status, tag in STATUS_TAG.items():
            color = {"ok": "#1A7F37", "part": "#B45309", "none": "#B91C1C",
                     "extra": "#6D28D9", "unset": "#6B7280"}[tag]
            self.tree_cmp.tag_configure(tag, foreground=color)

        btns = ttk.Frame(tab2)
        btns.grid(row=2, column=0, sticky="e", pady=(6, 0))
        ttk.Button(btns, text="开始核对", command=self.run_compare).pack(side="left")
        ttk.Button(btns, text="导出 Excel", command=lambda: self.export(".xlsx")).pack(side="left", padx=4)
        ttk.Button(btns, text="导出 CSV", command=lambda: self.export(".csv")).pack(side="left")

        # ---------- 底部状态栏 ----------
        self.lbl_status = ttk.Label(main, text="就绪。第一步：点「添加截图」选择群收款截图。",
                                    foreground="#52525B")
        self.lbl_status.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

    @staticmethod
    def _make_tree(parent, row, cols, widths, texts):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="extended")
        for c, w, t in zip(cols, widths, texts):
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w" if c in ("name", "note", "source") else "e")
        tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        tree.config(yscrollcommand=sb.set)
        return tree

    # ------------------------------------------------------------ 截图管理

    def add_images(self):
        paths = filedialog.askopenfilenames(
            title="选择群收款截图（可多选）",
            filetypes=[("图片", "*.jpg *.jpeg *.png *.bmp *.webp"), ("所有文件", "*.*")],
        )
        for p in paths:
            if p not in self.images:
                self.images.append(p)
                self.lst_images.insert("end", f"{len(self.images):>2}. {os.path.basename(p)}")
        self._set_status(f"已加入 {len(self.images)} 张截图，点「开始识别」。")

    def clear_images(self):
        if self.images and not messagebox.askyesno(APP_TITLE, "清空全部截图？"):
            return
        self.images.clear()
        self.lst_images.delete(0, "end")
        self._set_status("已清空截图。")

    # ------------------------------------------------------------ 识别

    def start_recognize(self):
        if not self.images:
            messagebox.showinfo(APP_TITLE, "请先点「添加截图」选择截图。")
            return
        if self.records and not messagebox.askyesno(
                APP_TITLE, "重新识别会覆盖当前识别记录（含人工修改），继续？"):
            return
        self.btn_run.config(state="disabled")
        self._set_status("正在加载 OCR 模型（首次约几秒）...")

        def worker():
            try:
                engine = core.get_ocr_engine()
                recs = []
                for i, p in enumerate(self.images, 1):
                    self.q.put(("msg", f"识别中 {i}/{len(self.images)}：{os.path.basename(p)}"))
                    recs.extend(core.recognize_file(engine, p))
                self.q.put(("done", recs))
            except Exception as e:  # 线程内异常带回主线程展示
                self.q.put(("error", repr(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "msg":
                    self._set_status(payload)
                elif kind == "done":
                    self.records = payload
                    self._refresh_records()
                    self.btn_run.config(state="normal")
                    n_people = len({r.name for r in self.records if r.name})
                    self._set_status(f"识别完成：共 {len(self.records)} 条记录，"
                                     f"约 {n_people} 人。请先人工过一眼，再点 ②「开始核对」。")
                elif kind == "error":
                    self.btn_run.config(state="normal")
                    self._set_status("识别出错。")
                    messagebox.showerror(APP_TITLE, f"识别出错：\n{payload}")
        except queue.Empty:
            pass
        self.root.after(120, self._poll)

    def _refresh_records(self):
        tree = self.tree_rec
        tree.delete(*tree.get_children())
        for i, r in enumerate(self.records):
            tree.insert("", "end", iid=str(i), tags=("warn",) if r.uncertain else (),
                        values=(r.name or "（未识别，请补姓名）",
                                f"{r.amount:.2f}", r.source,
                                "⚠ 存疑，请人工确认" if r.uncertain else ""))

    def _edit_record(self, event):
        tree = self.tree_rec
        item = tree.focus()
        if not item:
            return
        col = tree.identify_column(event.x)
        idx = int(item)
        if col == "#1":
            old, field = self.records[idx].name, "name"
        elif col == "#2":
            old, field = f"{self.records[idx].amount:g}", "amount"
        else:
            return
        bbox = tree.bbox(item, col)
        if not bbox:
            return
        x, y, w, h = bbox
        ent = tk.Entry(tree, justify="center")
        ent.place(x=x, y=y, width=w, height=h)
        ent.insert(0, old)
        ent.focus_set()
        ent.select_range(0, "end")

        def commit(_evt=None):
            val = ent.get().strip()
            if field == "name":
                self.records[idx].name = val
                if val:
                    self.records[idx].uncertain = False
            else:
                v = _parse_amount(val)
                if v is not None:
                    self.records[idx].amount = v
            ent.destroy()
            self._refresh_records()

        ent.bind("<Return>", commit)
        ent.bind("<Escape>", lambda _e: ent.destroy())
        ent.bind("<FocusOut>", commit)

    def _delete_record(self, _event):
        tree = self.tree_rec
        sel = [int(i) for i in tree.selection()]
        if not sel:
            return
        for i in sorted(sel, reverse=True):
            del self.records[i]
        self._refresh_records()
        self._set_status(f"已删除 {len(sel)} 条记录。")

    # ------------------------------------------------------------ 名单

    def load_roster(self):
        path = filedialog.askopenfilename(
            title="选择名单文件",
            filetypes=[("名单文件", "*.xlsx *.xlsm *.csv *.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            entries, kind = core.load_roster_file(path)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"读取名单失败：\n{e}")
            return
        if not entries:
            messagebox.showwarning(APP_TITLE, "名单里没有读到姓名，请检查文件格式。")
            return
        self.roster = entries
        with_amount = sum(1 for e in entries if e.expected is not None)
        self.roster_desc = f"{kind}「{os.path.basename(path)}」，共 {len(entries)} 人"
        self._update_roster_label(with_amount)

    def paste_roster(self):
        win = tk.Toplevel(self.root)
        win.title("粘贴名单")
        win.geometry("460x420")
        win.transient(self.root)
        win.grab_set()
        ttk.Label(win, padding=(10, 8), justify="left", wraplength=430, text=(
            "每行一条，支持这几种写法：\n"
            "  张三\n"
            "  张三 200\n"
            "  3 李四 180.5   （序号会被自动忽略）\n"
            "只写姓名的用上方「统一应交金额」；写了金额的按个人金额算。"
        )).pack(anchor="w")
        txt = tk.Text(win, font=("", 12))
        txt.pack(fill="both", expand=True, padx=10)
        btns = ttk.Frame(win, padding=8)
        btns.pack()
        ok = ttk.Button(btns, text="确定")

        def confirm():
            entries = core.parse_roster_lines(txt.get("1.0", "end").splitlines())
            if not entries:
                messagebox.showwarning(APP_TITLE, "没有解析到姓名，请检查格式。", parent=win)
                return
            self.roster = entries
            with_amount = sum(1 for e in entries if e.expected is not None)
            self.roster_desc = f"粘贴文本，共 {len(entries)} 人"
            self._update_roster_label(with_amount)
            win.destroy()

        ok.config(command=confirm)
        ok.pack(side="left", padx=4)
        ttk.Button(btns, text="取消", command=win.destroy).pack(side="left")

    def _update_roster_label(self, with_amount):
        tip = f"名单：{self.roster_desc}"
        if with_amount:
            tip += f"，其中 {with_amount} 人有个人应交金额"
        else:
            tip += "，未带金额（将使用统一应交金额）"
        self.lbl_roster.config(text=tip)

    # ------------------------------------------------------------ 核对与导出

    def run_compare(self):
        if not self.records:
            messagebox.showinfo(APP_TITLE, "还没有识别记录，请先「开始识别」。")
            return
        default = _parse_amount(self.var_default.get())
        per_amount = sum(1 for e in self.roster if e.expected is not None)
        if not self.roster and default is None:
            messagebox.showinfo(APP_TITLE, "请先导入/粘贴名单，或填写统一应交金额。")
            return
        merged = core.merge_records(self.records)
        self.rows, self.summary = core.compare(merged, self.roster, default_amount=default)

        tree = self.tree_cmp
        tree.delete(*tree.get_children())
        for r in self.rows:
            tag = STATUS_TAG.get(r.status, "unset")
            if r.uncertain and tag == "ok":
                tag = "part"  # 足额但存疑的用醒目色
            tree.insert("", "end", tags=(tag,), values=(
                r.name or "（未识别）",
                "-" if r.expected is None else f"{r.expected:g}",
                f"{r.paid:g}", "-" if r.diff is None else f"{r.diff:g}",
                r.status, r.detail,
            ))
        self.lbl_summary.config(text=self.summary)
        self._set_status("核对完成。黄色/橙色说明建议人工再确认一眼。")

    def export(self, ext: str):
        if not self.rows:
            messagebox.showinfo(APP_TITLE, "请先「开始核对」再导出。")
            return
        path = filedialog.asksaveasfilename(
            title="保存核对结果", defaultextension=ext,
            initialfile=f"收款核对结果{ext}",
            filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv")] if ext == ".xlsx"
            else [("CSV", "*.csv"), ("Excel", "*.xlsx")],
        )
        if not path:
            return
        try:
            if ext == ".xlsx":
                core.export_xlsx(self.rows, self.summary, path)
            else:
                core.export_csv(self.rows, self.summary, path)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"导出失败：\n{e}")
            return
        self._set_status(f"已导出：{path}")
        messagebox.showinfo(APP_TITLE, f"已导出：\n{path}")

    # ------------------------------------------------------------ 其他

    def show_help(self):
        messagebox.showinfo("使用说明", (
            "三步完成核对：\n\n"
            "1. 添加截图：把群收款「已收款名单」截图（可滚动截多张、可多选一次导入），"
            "点「开始识别」。\n"
            "2. 人工过一眼：双击 ① 页里的姓名/金额可修改，识别不出姓名的行请手动补；"
            "选中后按 Delete 可删掉多余记录。\n"
            "3. 导入名单核对：名单来自 Excel/CSV，或直接从微信复制粘贴；"
            "没写金额的人按「统一应交金额」计算。点「开始核对」看颜色结果，"
            "可导出 Excel 发群里。\n\n"
            "小知识：\n"
            "· 同一人多次出现：金额相同按 1 笔计，金额不同自动相加，都会标黄提醒确认。\n"
            "· 绿色=已足额，橙色=未足额，红色=未交，紫色=名单外/没识别出姓名。\n"
            "· 全程在本机离线识别，图片不会上传到任何服务器。"
        ))

    def _set_status(self, text: str):
        self.lbl_status.config(text=text)


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("clam")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
