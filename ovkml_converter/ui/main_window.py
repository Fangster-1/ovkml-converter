import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tkinter import filedialog, messagebox, ttk

from ..convert.conversion_service import SUPPORTED_EXTS, batch_output_names, convert_file
from ..models.geo_objects import CoordType

CRS_LABELS = ["与输入坐标系一致", "WGS84", "CGCS2000", "GCJ02", "BD09"]
INPUT_CRS_LABELS = ["CGCS2000", "WGS84", "GCJ02", "BD09"]
_LABEL_TO_CRS = {
    "与输入坐标系一致": CoordType.UNKNOWN,
    "WGS84": CoordType.WGS84,
    "CGCS2000": CoordType.CGCS2000,
    "GCJ02": CoordType.GCJ02,
    "BD09": CoordType.BD09,
}


def label_to_crs(label: str) -> CoordType:
    return _LABEL_TO_CRS.get(label, CoordType.UNKNOWN)


class MainWindow:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("奥维数据格式转换工具")
        self.root.geometry("660x660")
        self.root.minsize(620, 600)

        self.files = []
        self.worker = None
        self.events = Queue()

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _build_ui(self):
        toolbar = ttk.Frame(self.root)
        toolbar.pack(fill=tk.X, padx=10, pady=(10, 5))

        ttk.Button(toolbar, text="添加文件", command=self.add_files).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="添加文件夹", command=self.add_folder).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="清空", command=self.clear_files).pack(side=tk.LEFT, padx=2)

        list_frame = ttk.LabelFrame(self.root, text="文件列表")
        list_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        scrollbar = ttk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.file_listbox = tk.Listbox(list_frame, yscrollcommand=scrollbar.set)
        self.file_listbox.pack(fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.file_listbox.yview)

        fmt_frame = ttk.LabelFrame(self.root, text="输出格式")
        fmt_frame.pack(fill=tk.X, padx=10, pady=5)

        self.output_format = tk.StringVar(value="kml")
        ttk.Radiobutton(fmt_frame, text="KML", variable=self.output_format, value="kml").pack(side=tk.LEFT, padx=15)
        ttk.Radiobutton(fmt_frame, text="SHP", variable=self.output_format, value="shp").pack(side=tk.LEFT, padx=15)
        ttk.Radiobutton(fmt_frame, text="DXF", variable=self.output_format, value="dxf").pack(side=tk.LEFT, padx=15)
        ttk.Radiobutton(fmt_frame, text="全部", variable=self.output_format, value="all").pack(side=tk.LEFT, padx=15)

        crs_frame = ttk.LabelFrame(self.root, text="坐标系")
        crs_frame.pack(fill=tk.X, padx=10, pady=5)

        crs_row = ttk.Frame(crs_frame)
        crs_row.pack(fill=tk.X, padx=5, pady=(4, 0))

        ttk.Label(crs_row, text="未标注时使用").pack(side=tk.LEFT, padx=(5, 2))
        self.input_crs_var = tk.StringVar(value="CGCS2000")
        ttk.Combobox(crs_row, textvariable=self.input_crs_var,
                     values=INPUT_CRS_LABELS, state="readonly", width=12).pack(side=tk.LEFT, padx=2)

        ttk.Label(crs_row, text="SHP / DXF 输出").pack(side=tk.LEFT, padx=(24, 2))
        self.target_crs_var = tk.StringVar(value=CRS_LABELS[0])
        ttk.Combobox(crs_row, textvariable=self.target_crs_var,
                     values=CRS_LABELS, state="readonly", width=16).pack(side=tk.LEFT, padx=2)

        ttk.Label(crs_frame,
                  text="转换时读取文件的坐标系标记。OVOBJ 优先参考同目录同名文件。"
                       "标准 KML 固定输出 WGS84。",
                  foreground="gray", wraplength=600, justify=tk.LEFT).pack(
            fill=tk.X, padx=8, pady=(2, 4))

        dir_frame = ttk.Frame(self.root)
        dir_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(dir_frame, text="输出目录:").pack(side=tk.LEFT)
        self.output_dir_var = tk.StringVar()
        ttk.Entry(dir_frame, textvariable=self.output_dir_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        ttk.Button(dir_frame, text="浏览...", command=self.browse_output).pack(side=tk.LEFT)

        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(side=tk.BOTTOM, fill=tk.X, padx=10)

        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)
        ttk.Button(btn_frame, text="退出", command=self._close).pack(side=tk.RIGHT, padx=5)
        self.convert_btn = ttk.Button(btn_frame, text="开始转换", command=self.start_convert)
        self.convert_btn.pack(side=tk.RIGHT, padx=5)

        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(self.root, textvariable=self.status_var).pack(side=tk.BOTTOM, fill=tk.X, padx=10)

        self.progress = ttk.Progressbar(self.root, mode='determinate')
        self.progress.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=5)

    def add_files(self):
        files = filedialog.askopenfilenames(
            title="选择文件",
            filetypes=[("奥维文件", " ".join(f"*{ext}" for ext in SUPPORTED_EXTS)),
                       ("所有文件", "*.*")]
        )
        self._add_paths(files)

    def add_folder(self):
        folder = filedialog.askdirectory(title="选择文件夹")
        if folder:
            try:
                files = sorted(Path(folder).iterdir(), key=lambda path: path.name.casefold())
                self._add_paths(path for path in files if path.is_file())
            except OSError as exc:
                messagebox.showerror("无法读取文件夹", str(exc))

    def _add_paths(self, paths):
        known = set(self.files)
        for path in map(Path, paths):
            if path.suffix.lower() in SUPPORTED_EXTS and path not in known:
                known.add(path)
                self.files.append(path)
                self.file_listbox.insert(tk.END, str(path))

    def clear_files(self):
        self.files.clear()
        self.file_listbox.delete(0, tk.END)

    def browse_output(self):
        folder = filedialog.askdirectory(title="选择输出目录")
        if folder:
            self.output_dir_var.set(folder)

    def start_convert(self):
        if not self.files:
            messagebox.showwarning("提示", "请先添加要转换的文件")
            return

        output_dir = self.output_dir_var.get().strip()
        if not output_dir:
            messagebox.showwarning("提示", "请选择输出目录")
            return

        try:
            Path(output_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("无法使用输出目录", str(exc))
            return

        self.convert_btn.config(state=tk.DISABLED)
        self.progress["maximum"] = len(self.files)
        self.progress["value"] = 0

        target_crs = label_to_crs(self.target_crs_var.get())
        fallback_crs = label_to_crs(self.input_crs_var.get())
        self.worker = threading.Thread(
            target=self._do_convert,
            args=(list(self.files), self.output_format.get(), output_dir, target_crs, fallback_crs),
            daemon=True)
        self.worker.start()
        self.root.after(50, self._poll_events)

    def _do_convert(self, files, fmt, output_dir, target_crs, fallback_crs):
        fmt_list = ["kml", "shp", "dxf"] if fmt == "all" else [fmt]
        output_names = batch_output_names(files)
        success = 0
        errors = []
        skipped_offsets = []
        for i, filepath in enumerate(files, 1):
            self.events.put(("progress", i - 1, f"正在处理 {filepath.name}"))
            try:
                result = convert_file(filepath, target_crs, fallback_crs, fmt_list, output_dir,
                                      output_names=output_names)
                if result["out_of_china"]:
                    skipped_offsets.append(filepath.name)
                success += 1
            except Exception as exc:
                errors.append(f"{filepath.name}: {exc}")
        self.events.put(("finish", success, errors, skipped_offsets))

    def _poll_events(self):
        while True:
            try:
                event, *values = self.events.get_nowait()
            except Empty:
                self.root.after(50, self._poll_events)
                return
            if event == "finish":
                self._finish(*values)
                return
            self.progress["value"], status = values
            self.status_var.set(status)

    def _finish(self, success, errors, skipped_offsets):
        self.worker = None
        fail = len(errors)
        self.convert_btn.config(state=tk.NORMAL)
        self.progress["value"] = self.progress["maximum"]
        self.status_var.set(f"完成: 成功 {success}, 失败 {fail}")
        text = f"转换完成\n成功: {success}\n失败: {fail}"
        if skipped_offsets:
            text += "\n\n超出坐标偏移适用范围的坐标已保留：" + "、".join(skipped_offsets)
        if errors:
            text += "\n\n失败详情：\n" + "\n".join(errors)
            messagebox.showwarning("完成", text)
        else:
            messagebox.showinfo("完成", text)

    def _close(self):
        if self.worker is not None:
            messagebox.showinfo("正在转换", "请等待当前批次转换完成。")
            return
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def run():
    app = MainWindow()
    app.run()
