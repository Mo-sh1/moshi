# -*- coding: utf-8 -*-
"""按水印中的“备注”文字重命名照片"""
import csv, os, re, sys, time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageOps

EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
_engine = None


def ocr(img):
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    result, _ = _engine(img)
    return result or []


def parse_remark(result, width):
    """从 [框, 文字, 置信度] 列表中取出“备注”后面的内容"""
    items = []
    for box, text, _score in result:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append((min(xs), (min(ys) + max(ys)) / 2, max(ys) - min(ys), text.strip(), max(xs)))
    for x, y, h, text, x2 in items:
        m = re.search(r"备\s*[注註]\s*[:：]?", text)
        if not m:
            continue
        # 同一行被拆成几段时拼起来
        parts = [text[m.end():]]
        right = sorted(i for i in items if i[0] > x and abs(i[1] - y) < h * 0.5)
        for i in right:
            if i[0] - x2 > h * 2:   # 间隔太大：是右下角的相机水印，不是备注
                break
            parts.append(i[3])
            x2 = i[4]
        # 备注换行时，接上下面左对齐的行
        last_y = y
        for i in sorted(items, key=lambda i: i[1]):
            if 0 < i[1] - last_y < h * 1.6 and i[1] - y > h * 0.5 and i[0] < width * 0.3:
                parts.append(i[3])
                last_y = i[1]
        return "".join(parts).lstrip(":： ").strip()
    return ""


def read_remark(path):
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
    w, h = im.size
    crop = im.crop((0, int(h * 0.65), w, h))   # 只识别底部 35%
    bgr = np.array(crop)[:, :, ::-1].copy()
    return parse_remark(ocr(bgr), w)


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s)
    return s[:150].rstrip(". ")


def unique_path(folder, stem, ext, taken):
    n = 1
    while True:
        p = os.path.join(folder, f"{stem}{'' if n == 1 else f'_{n}'}{ext}")
        if p.lower() not in taken and not os.path.exists(p):
            return p
        n += 1


class App:
    def __init__(self, root):
        self.root, self.plan = root, []
        root.title("照片按备注重命名")
        root.geometry("900x500")
        bar = tk.Frame(root)
        bar.pack(fill="x", padx=8, pady=8)
        tk.Button(bar, text="1. 选择照片", command=self.pick_files).pack(side="left")
        tk.Button(bar, text="或选择文件夹", command=self.pick_folder).pack(side="left", padx=6)
        self.btn = tk.Button(bar, text="2. 确认重命名", state="disabled", command=self.rename)
        self.btn.pack(side="left", padx=6)
        self.status = tk.Label(bar, text="先识别预览，确认后才改名")
        self.status.pack(side="left", padx=10)
        self.tree = ttk.Treeview(root, columns=("old", "new"), show="headings")
        self.tree.heading("old", text="原文件名")
        self.tree.heading("new", text="新文件名（双击可修改）")
        self.tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree.bind("<Double-1>", self.edit)
        self.busy = False

    def pick_files(self):
        if not self.busy:
            f = filedialog.askopenfilenames(filetypes=[("图片", "*.jpg *.jpeg *.png *.bmp *.webp")])
            if f:
                self.scan(list(f))

    def pick_folder(self):
        if not self.busy:
            d = filedialog.askdirectory()
            if d:
                self.scan([os.path.join(d, n) for n in sorted(os.listdir(d))])

    def scan(self, paths):
        paths = [os.path.normpath(p) for p in paths
                 if os.path.isfile(p) and os.path.splitext(p)[1].lower() in EXTS]
        self.busy, self.plan = True, []
        self.btn.config(state="disabled")
        self.tree.delete(*self.tree.get_children())
        for i, p in enumerate(paths, 1):
            self.status.config(text=f"识别中 {i}/{len(paths)} …")
            self.root.update()
            try:
                name = safe_name(read_remark(p))
                shown = name + os.path.splitext(p)[1] if name else "（未识别到备注，跳过）"
            except Exception as e:
                name, shown = "", f"（出错：{e}）"
            self.plan.append([p, name])
            self.tree.insert("", "end", iid=str(i - 1), values=(os.path.basename(p), shown))
        self.busy = False
        self.status.config(text=f"共 {len(paths)} 张，请核对后点确认")
        if any(n for _, n in self.plan):
            self.btn.config(state="normal")

    def edit(self, event):
        row = self.tree.identify_row(event.y)
        if not row or self.busy or not self.plan:
            return
        from tkinter import simpledialog
        i = int(row)
        path, name = self.plan[i]
        new = simpledialog.askstring("修改", "新文件名（不含扩展名）", initialvalue=name, parent=self.root)
        if new is not None:
            name = safe_name(new.strip())
            self.plan[i][1] = name
            self.tree.set(row, "new", name + os.path.splitext(path)[1] if name else "（跳过）")
            self.btn.config(state="normal")

    def rename(self):
        done, failed, taken = 0, [], set()
        for path, name in self.plan:
            if not name:
                continue
            folder, old = os.path.split(path)
            stem, ext = os.path.splitext(old)
            if stem == name:
                continue
            new = unique_path(folder, name, ext, taken)
            try:
                os.rename(path, new)
                taken.add(new.lower())
                done += 1
            except OSError as e:
                failed.append(f"{old}: {e}")
                continue
            try:  # 记录改名历史，方便找回原名
                log = os.path.join(folder, "rename_log.csv")
                header = not os.path.exists(log)
                with open(log, "a", newline="", encoding="utf-8-sig") as f:
                    w = csv.writer(f)
                    if header:
                        w.writerow(["时间", "原文件名", "新文件名"])
                    w.writerow([time.strftime("%F %T"), old, os.path.basename(new)])
            except OSError as e:
                failed.append(f"日志写入失败: {e}")
        self.btn.config(state="disabled")
        self.plan = []
        messagebox.showinfo("完成", f"已重命名 {done} 张" + ("\n" + "\n".join(failed[:10]) if failed else ""))


if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    if len(sys.argv) > 1:   # 支持把图片拖到 exe 图标上
        root.after(200, lambda: app.scan(sys.argv[1:]))
    root.mainloop()
