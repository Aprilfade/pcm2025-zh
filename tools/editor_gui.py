"""车手/车队编辑器（Tkinter GUI）。

用法：
  双击 车手编辑器.cmd，或在游戏关闭时运行：
    python tools/editor_gui.py

功能：
- 读取最新存档（或手动选择存档）
- 显示你的车队车手：姓名、年龄、能力、潜力
- 修改能力/潜力/出生年份（改变年龄）
- 保存（自动生成 .bak-editor 备份）

注意：必须在游戏关闭时使用，否则修改会被游戏覆盖。
"""
import shutil
import struct
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb  # noqa: E402
from extract import table_columns  # noqa: E402
from rewrite_riders import fbits, set_int  # noqa: E402
import season_challenge as sc  # noqa: E402
import rewards as rw  # noqa: E402


def fget(col, row):
    return struct.unpack("<f", struct.pack("<I", int(col[row]) & 0xFFFFFFFF))[0]


def fset(data, table, column, row, value):
    set_int(data, table, column, row, fbits(value))


class Editor:
    def __init__(self, root):
        self.root = root
        self.data = None
        self.save_path = None
        self.cyc = None
        self.team_id = None
        self.rows = []
        self.build_ui()
        self.load(str(sc.latest_save()))

    # ---------- UI ----------
    def build_ui(self):
        self.root.title("PCM2025 车手/车队编辑器")
        self.root.geometry("860x560")
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill=tk.X)
        ttk.Button(top, text="打开存档", command=self.choose).pack(side=tk.LEFT)
        ttk.Button(top, text="重新读取", command=lambda: self.load(self.save_path)).pack(side=tk.LEFT, padx=4)
        ttk.Button(top, text="保存到存档", command=self.save).pack(side=tk.LEFT, padx=16)
        self.info = ttk.Label(top, text="")
        self.info.pack(side=tk.LEFT, padx=10)

        cols = ("name", "age", "birth", "ability", "potential")
        self.tree = ttk.Treeview(self.root, columns=cols, show="headings", height=16)
        for c, txt, w in (("name", "姓名", 230), ("age", "年龄", 60),
                          ("birth", "出生日期", 100), ("ability", "能力", 80),
                          ("potential", "潜力", 80)):
            self.tree.heading(c, text=txt)
            self.tree.column(c, width=w, anchor=tk.CENTER)
        self.tree.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        edit = ttk.LabelFrame(self.root, text="修改所选车手", padding=8)
        edit.pack(fill=tk.X, padx=6, pady=6)
        self.v_ability = tk.StringVar()
        self.v_potential = tk.StringVar()
        self.v_birthyear = tk.StringVar()
        ttk.Label(edit, text="能力").grid(row=0, column=0)
        ttk.Entry(edit, textvariable=self.v_ability, width=8).grid(row=0, column=1)
        ttk.Label(edit, text="潜力").grid(row=0, column=2, padx=(14, 4))
        ttk.Entry(edit, textvariable=self.v_potential, width=8).grid(row=0, column=3)
        ttk.Label(edit, text="出生年份").grid(row=0, column=4, padx=(14, 4))
        ttk.Entry(edit, textvariable=self.v_birthyear, width=8).grid(row=0, column=5)
        ttk.Button(edit, text="应用到列表", command=self.apply_to_row).grid(row=0, column=6, padx=12)
        ttk.Button(edit, text="能力+1", command=self.plus_one).grid(row=0, column=7, padx=4)
        ttk.Button(edit, text="年轻5岁", command=self.younger).grid(row=0, column=8, padx=4)
        ttk.Button(edit, text="全队突破到99", command=self.break_cap).grid(row=0, column=9, padx=8)

        self.status = ttk.Label(self.root, text="游戏必须关闭后再保存", foreground="#a33")
        self.status.pack(fill=tk.X, padx=8, pady=4)

    # ---------- data ----------
    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("PCM 存档", "*.cdb")])
        if path:
            self.load(path)

    def load(self, path):
        try:
            self.save_path = Path(path)
            self.data = bytearray(read_cdb(str(self.save_path)))
            self.cyc = {c["name"]: c["values"] for c in table_columns(self.data, "DYN_cyclist")}
            usr = {c["name"]: c["values"] for c in table_columns(self.data, "GAM_user")}
            self.team_id = usr["fkIDteam_duplicate"][0]
            self.rows = []
            bd = self.cyc["gene_i_birthdate"]
            for i in range(len(self.cyc["IDcyclist"])):
                if self.cyc["fkIDteam"][i] != self.team_id:
                    continue
                raw = int(bd[i])
                if raw <= 0:
                    continue
                self.rows.append(i)
            self.refresh()
            self.info.config(text=f"{self.save_path.name} | 车队 {self.team_id} | {len(self.rows)} 名车手")
            self.status.config(text="已读取，编辑后点『保存到存档』（游戏需关闭）")
        except Exception as exc:
            messagebox.showerror("读取失败", str(exc))

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for i in self.rows:
            raw = int(self.cyc["gene_i_birthdate"][i])
            year, md = raw // 10000, raw % 10000
            name = f"{self.cyc['gene_sz_firstname'][i]} {self.cyc['gene_sz_lastname'][i]}".strip()
            self.tree.insert("", tk.END, iid=str(i), values=(
                name, rw.career_year(self.data) - year, f"{year}-{md // 100:02d}-{md % 100:02d}",
                round(fget(self.cyc["value_f_current_ability"], i), 1),
                round(fget(self.cyc["value_f_potentiel"], i), 1)))

    def on_select(self, _evt=None):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0])
        self.v_ability.set(f"{fget(self.cyc['value_f_current_ability'], i):.1f}")
        self.v_potential.set(f"{fget(self.cyc['value_f_potentiel'], i):.1f}")
        self.v_birthyear.set(str(int(self.cyc["gene_i_birthdate"][i]) // 10000))

    # ---------- edits ----------
    def apply_to_row(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先选择一个车手")
            return
        i = int(sel[0])
        try:
            if self.v_ability.get().strip():
                fset(self.data, "DYN_cyclist", "value_f_current_ability", i, float(self.v_ability.get()))
            if self.v_potential.get().strip():
                fset(self.data, "DYN_cyclist", "value_f_potentiel", i, float(self.v_potential.get()))
            y = self.v_birthyear.get().strip()
            if y:
                old = int(self.cyc["gene_i_birthdate"][i])
                md = old % 10000
                new = int(y) * 10000 + md
                set_int(self.data, "DYN_cyclist", "gene_i_birthdate", i, new)
                self.cyc["gene_i_birthdate"][i] = new
            self.cyc["value_f_current_ability"][i] = fbits(float(self.v_ability.get())) if self.v_ability.get().strip() else self.cyc["value_f_current_ability"][i]
            self.cyc["value_f_potentiel"][i] = fbits(float(self.v_potential.get())) if self.v_potential.get().strip() else self.cyc["value_f_potentiel"][i]
            self.refresh()
            self.tree.selection_set(str(i))
            self.status.config(text="已修改（未保存），点『保存到存档』生效")
        except Exception as exc:
            messagebox.showerror("修改失败", str(exc))

    def plus_one(self):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0])
        cur = fget(self.cyc["value_f_current_ability"], i)
        self.v_ability.set(f"{min(99.0, cur + 1.0):.1f}")
        self.apply_to_row()

    def younger(self):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0])
        old = int(self.cyc["gene_i_birthdate"][i])
        old_year = old // 10000
        career = rw.career_year(self.data)
        new_year = min(old_year + 5, career - 18)  # 年龄不低于 18 岁
        self.v_birthyear.set(str(new_year))
        self.apply_to_row()

    def break_cap(self):
        if self.data is None:
            return
        if not messagebox.askyesno("确认", "把全队所有属性与上限突破到 99？（游戏需关闭）"):
            return
        try:
            changed = rw.raise_characteristics(self.data, self.team_id, 99, only_below=True)
            self.load_data_only()
            self.status.config(text=f"已突破 {len(changed)} 名车手到 99（未保存），点『保存到存档』生效")
        except Exception as exc:
            messagebox.showerror("失败", str(exc))

    def load_data_only(self):
        self.cyc = {c["name"]: c["values"] for c in table_columns(self.data, "DYN_cyclist")}
        self.refresh()

    # ---------- save ----------
    def save(self):
        if self.data is None:
            return
        if not messagebox.askyesno("确认保存", "确定写入存档？（请确保游戏已关闭）"):
            return
        try:
            backup = self.save_path.with_suffix(".cdb.bak-editor")
            if not backup.exists():
                shutil.copy2(self.save_path, backup)
            write_cdb(str(self.save_path), bytes(self.data))
            self.status.config(text=f"已保存（备份 {backup.name}）")
            self.load(str(self.save_path))
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc))


if __name__ == "__main__":
    root = tk.Tk()
    Editor(root)
    root.mainloop()
