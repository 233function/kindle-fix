import os
import sys
import argparse
import threading
import subprocess
import tempfile
import zipfile
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ===== 工具路径 =====
def get_runtime_base_dir():
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def get_app_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_resource_path(*parts):
    return get_runtime_base_dir().joinpath(*parts)


def get_output_base_dir():
    return get_app_base_dir()


BASE_DIR = get_app_base_dir()
RUNTIME_BASE_DIR = get_runtime_base_dir()
LOCAL_DEPENDENCY_DIR = get_resource_path("dependencies")
KINDLEUNPACK_SCRIPT = LOCAL_DEPENDENCY_DIR / "KindleUnpack" / "lib" / "kindleunpack.py"
KINDLEGEN_EXE = LOCAL_DEPENDENCY_DIR / "kindlegen" / "kindlegen.exe"

# ===== 配置 =====
DEFAULT_OUTPUT_FOLDER = "fixed_mobi"
LOG_FILE = "转换日志.txt"   # 日志文件，生成在脚本同目录

# 追加到原 CSS 末尾的精确修复规则
FIX_CSS_APPEND = """
/* === 居中修复（保留原尺寸与定位） === */
div.fs, div.fs div, .div_view {
    text-align: center !important;
}
center {
    display: block !important;
    margin: 0 !important;
    padding: 0 !important;
}
img.singlePage, img.twoPage {
    left: 0 !important;
    right: 0 !important;
    margin-left: auto !important;
    margin-right: auto !important;
}
"""

def log(msg, log_file):
    """写入日志（同时打印到终端）"""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {msg}"
    print(line)
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(line + '\n')

def build_epub(source_dir, output_epub):
    with zipfile.ZipFile(output_epub, 'w', zipfile.ZIP_DEFLATED) as zf:
        mimetype = Path(source_dir) / "mimetype"
        if mimetype.exists():
            zf.write(mimetype, "mimetype", compress_type=zipfile.ZIP_STORED)
        for f in Path(source_dir).rglob('*'):
            if f.is_file() and f.name != "mimetype":
                arcname = f.relative_to(source_dir)
                zf.write(f, arcname)


def is_blank_xhtml(file_path):
    try:
        text = file_path.read_text(encoding='utf-8', errors='ignore')
    except Exception:
        return False

    lowered = text.lower()
    if '<img' in lowered or '<svg' in lowered or '<video' in lowered or '<audio' in lowered or '<object' in lowered or '<embed' in lowered:
        return False

    import re
    stripped = re.sub(r'<(script|style)[\s\S]*?</\1>', '', text, flags=re.IGNORECASE)
    stripped = re.sub(r'<[^>]+>', '', stripped)
    stripped = stripped.replace('\xa0', ' ').strip()
    return stripped == ''


def remove_blank_pages(epub_extract):
    removed = 0
    html_files = list(Path(epub_extract).rglob('*.xhtml')) + list(Path(epub_extract).rglob('*.html'))
    for html_file in html_files:
        if is_blank_xhtml(html_file):
            html_file.unlink(missing_ok=True)
            removed += 1
    return removed

def find_generated_mobi(work_dir):
    candidates = list(work_dir.glob("*.mobi")) + list(work_dir.glob("*.MOBI"))
    if not candidates:
        candidates = list(work_dir.parent.rglob("*.mobi"))
        candidates += list(work_dir.parent.rglob("*.MOBI"))
        candidates = [p for p in candidates if p.suffix.lower() == '.mobi']
    return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None


def is_mobi_file(path):
    return path.is_file() and path.suffix.lower() == '.mobi'


def gather_input_files(input_dir):
    return [p for p in input_dir.rglob('*') if p.is_file()]


def get_silent_python_executable():
    system_py = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "py.exe"
    if system_py.exists():
        return str(system_py)

    candidates = []
    for name in ("pythonw.exe", "python.exe", "py.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)

    for candidate in candidates:
        lowered = candidate.lower()
        if "windowsapps" not in lowered:
            return candidate

    for candidate in candidates:
        if candidate:
            return candidate

    if getattr(sys, "frozen", False):
        raise FileNotFoundError("未找到可用的外部 Python 解释器，请安装 Python 或确保 py/python/pythonw 在 PATH 中")
    return sys.executable


def get_hidden_creationflags():
    flags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        flags |= subprocess.CREATE_NO_WINDOW
    return flags


def process_file(source_file, input_root, output_root, log_file):
    source_path = Path(source_file)
    relative_path = source_path.relative_to(input_root)
    target_path = output_root / relative_path
    overwrite_source = source_path.resolve() == target_path.resolve()

    if not source_path.exists():
        log(f"跳过不存在文件：{source_path}", log_file)
        return False

    if not is_mobi_file(source_path):
        if overwrite_source:
            return True
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target_path)
        return True

    log(f"开始处理：{relative_path}", log_file)

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8'
            env['PYTHONUTF8'] = '1'
            env['PYTHONUNBUFFERED'] = '1'
            env['OMP_NUM_THREADS'] = str(max(1, os.cpu_count() or 1))
            env['OPENBLAS_NUM_THREADS'] = '1'
            env['MKL_NUM_THREADS'] = '1'
            env['NUMEXPR_NUM_THREADS'] = '1'
            env['VECLIB_MAXIMUM_THREADS'] = '1'

            cmd = [get_silent_python_executable(), str(KINDLEUNPACK_SCRIPT), "-s", "-i", str(source_path), tmpdir]
            log(f"调试：调用 KindleUnpack 命令 = {' '.join(cmd)}", log_file)
            unpack_result = subprocess.run(
                cmd,
                env=env,
                cwd=str(KINDLEUNPACK_SCRIPT.parent),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=get_hidden_creationflags(),
            )
            if unpack_result.returncode != 0:
                detail = (unpack_result.stderr or unpack_result.stdout or "").strip()
                raise Exception(detail or f"KindleUnpack 返回码 {unpack_result.returncode}")

            epub_candidates = list(Path(tmpdir).rglob("mobi8/*.epub"))
            if not epub_candidates:
                raise Exception("未找到 mobi8/*.epub")

            epub_file = epub_candidates[0]
            epub_extract = Path(tmpdir) / "epub_extracted"
            with zipfile.ZipFile(epub_file, 'r') as zf:
                zf.extractall(epub_extract)

            css_files = list(epub_extract.rglob("*.css"))
            if not css_files:
                raise Exception("EPUB 内无 CSS 文件")

            style_css = next((css for css in css_files if 'Styles' in css.parts or 'styles' in css.parts), css_files[0])

            with open(style_css, 'r', encoding='utf-8') as f:
                original_css = f.read()
            with open(style_css, 'w', encoding='utf-8') as f:
                f.write(original_css + "\n" + FIX_CSS_APPEND)

            removed_pages = remove_blank_pages(epub_extract)
            if removed_pages:
                log(f"已删除空白页：{removed_pages} 个", log_file)

            new_epub = Path(tmpdir) / "fixed.epub"
            build_epub(epub_extract, new_epub)

            work_dir = Path(tmpdir) / "kg_out"
            work_dir.mkdir(exist_ok=True)
            cmd = [str(KINDLEGEN_EXE), str(new_epub), "-dont_append_source", "-o", "out.mobi"]
            gen_result = subprocess.run(
                cmd,
                cwd=str(work_dir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=get_hidden_creationflags(),
            )
            if gen_result.returncode != 0:
                detail = (gen_result.stderr or gen_result.stdout or "").strip()
                raise Exception(detail or f"KindleGen 返回码 {gen_result.returncode}")

            generated_mobi = find_generated_mobi(work_dir)
            if generated_mobi is None:
                raise Exception("KindleGen 未生成 MOBI 文件")

            target_path.parent.mkdir(parents=True, exist_ok=True)
            if overwrite_source:
                temp_output = target_path.with_suffix(target_path.suffix + ".tmp")
                shutil.copy2(generated_mobi, temp_output)
                os.replace(temp_output, target_path)
                log(f"✓ 成功：{relative_path} 已修复并覆盖原文件", log_file)
            else:
                shutil.copy2(generated_mobi, target_path)
                log(f"✓ 成功：{relative_path} 已修复并保存至 {target_path}", log_file)
            return True

    except Exception as e:
        try:
            if not overwrite_source:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_path, target_path)
                log(f"✗ 失败：{relative_path} → {e}，已复制原文件到输出目录", log_file)
            else:
                log(f"✗ 失败：{relative_path} → {e}，覆盖模式下保留原文件", log_file)
        except Exception as copy_error:
            log(f"✗ 失败：{relative_path} → {e}，且复制原文件失败：{copy_error}", log_file)
        return False


def run_batch(input_root, output_root, workers, progress_callback=None):
    script_dir = get_output_base_dir()
    log_path = script_dir / LOG_FILE

    with open(log_path, 'w', encoding='utf-8') as f:
        f.write(f"转换日志 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n{'='*40}\n")

    if not Path(KINDLEUNPACK_SCRIPT).exists():
        raise FileNotFoundError(f"找不到 {KINDLEUNPACK_SCRIPT}")
    if not Path(KINDLEGEN_EXE).exists():
        raise FileNotFoundError(f"找不到 {KINDLEGEN_EXE}")
    if not input_root.exists() or not input_root.is_dir():
        raise NotADirectoryError(f"输入目录不存在或不是目录：{input_root}")

    output_root.mkdir(parents=True, exist_ok=True)
    all_files = gather_input_files(input_root)
    if not all_files:
        return {"total": 0, "success": 0, "failure": 0, "log_path": log_path}

    log(f"输入目录：{input_root}", log_path)
    log(f"输出目录：{output_root}", log_path)
    log(f"发现文件总数：{len(all_files)}", log_path)
    log(f"并行线程数：{workers}", log_path)

    success_count = 0
    completed = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(process_file, file_path, input_root, output_root, log_path) for file_path in all_files]
        for future in as_completed(futures):
            if future.result():
                success_count += 1
            completed += 1
            if progress_callback:
                progress_callback(completed, len(all_files))

    failure_count = len(all_files) - success_count
    log(f"处理完成：成功 {success_count}，失败 {failure_count}，总数 {len(all_files)}", log_path)
    log(f"输出目录已生成：{output_root}", log_path)
    return {"total": len(all_files), "success": success_count, "failure": failure_count, "log_path": log_path}


def parse_input_dirs(raw_value):
    parts = [part.strip() for part in raw_value.replace("\n", ";").split(";")]
    return [Path(part).expanduser().resolve() for part in parts if part]


def run_all_batches(input_roots, output_root, workers, progress_callback=None):
    total = success = failure = 0
    script_dir = get_output_base_dir()
    log_path = script_dir / LOG_FILE
    for input_root in input_roots:
        sub_output_root = output_root / input_root.name if len(input_roots) > 1 else output_root
        result = run_batch(input_root, sub_output_root, workers, progress_callback=progress_callback)
        total += result["total"]
        success += result["success"]
        failure += result["failure"]
    return {"total": total, "success": success, "failure": failure, "log_path": log_path}


def run_with_ui(input_roots, output_root, workers, status_var=None, progress_var=None):
    result = run_all_batches(input_roots, output_root, workers, progress_callback=None)
    if status_var is not None:
        status_var.set(f"完成：成功 {result['success']}，失败 {result['failure']}，总数 {result['total']}")
    if progress_var is not None:
        progress_var.set(100 if result['total'] else 0)
    return result


def launch_gui():
    try:
        import ctypes
        if hasattr(ctypes.windll, 'user32') and hasattr(ctypes.windll.user32, 'SetProcessDpiAwarenessContext'):
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        elif hasattr(ctypes.windll, 'shcore') and hasattr(ctypes.windll.shcore, 'SetProcessDpiAwareness'):
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

    root = tk.Tk()
    try:
        scale = max(1.0, root.winfo_fpixels('1i') / 96.0)
        root.tk.call('tk', 'scaling', scale)
    except Exception:
        pass

    root.title("MOBI 批量修复工具")
    root.geometry("860x460")
    root.minsize(820, 420)

    output_var = tk.StringVar(value=str((get_output_base_dir() / DEFAULT_OUTPUT_FOLDER).resolve()))
    workers_var = tk.IntVar(value=max(2, os.cpu_count() or 2))
    status_var = tk.StringVar(value="等待开始")
    progress_var = tk.DoubleVar(value=0)

    def current_input_dirs():
        return [Path(item).resolve() for item in input_listbox.get(0, tk.END)]

    def add_input_dirs():
        paths = filedialog.askdirectory(title="选择输入目录")
        if paths:
            existing = set(input_listbox.get(0, tk.END))
            if paths not in existing:
                input_listbox.insert(tk.END, paths)

    def choose_output():
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            output_var.set(path)

    def remove_selected():
        for index in reversed(input_listbox.curselection()):
            input_listbox.delete(index)

    def clear_inputs():
        input_listbox.delete(0, tk.END)

    def start():
        input_roots = current_input_dirs()
        output_root = Path(output_var.get()).resolve()
        workers = max(1, int(workers_var.get()))

        if not input_roots:
            messagebox.showerror("错误", "请至少添加一个输入目录")
            return

        invalid_dirs = [str(p) for p in input_roots if not p.exists() or not p.is_dir()]
        if invalid_dirs:
            messagebox.showerror("错误", "以下输入目录不存在或不是目录：\n" + "\n".join(invalid_dirs))
            return

        run_btn.config(state=tk.DISABLED)
        progress_var.set(0)
        if len(input_roots) == 1 and input_roots[0] == output_root:
            status_var.set("正在启动... 当前为覆盖模式，将直接覆盖原文件")
        elif len(input_roots) > 1:
            status_var.set("正在启动... 已选择多个输入目录，将自动创建对应子目录")
        else:
            status_var.set("正在启动... 当前为另存为模式")

        def worker():
            try:
                result = run_with_ui(input_roots, output_root, workers, status_var=status_var, progress_var=progress_var)
                mode_text = "覆盖原文件" if len(input_roots) == 1 and input_roots[0] == output_root else f"输出到 {output_root}"
                status_var.set(f"完成：成功 {result['success']}，失败 {result['failure']}，{mode_text}")
            except Exception as e:
                status_var.set(f"失败：{e}")
                messagebox.showerror("运行失败", str(e))
            finally:
                run_btn.config(state=tk.NORMAL)

        threading.Thread(target=worker, daemon=True).start()

    style = ttk.Style(root)
    try:
        style.theme_use('vista')
    except Exception:
        pass
    style.configure('TFrame', padding=0)
    style.configure('TLabel', font=('Segoe UI', 10))
    style.configure('TButton', font=('Segoe UI', 10))
    style.configure('TEntry', font=('Segoe UI', 10))
    style.configure('TSpinbox', font=('Segoe UI', 10))
    style.configure('Horizontal.TProgressbar', thickness=18)

    main_frame = ttk.Frame(root, padding=18)
    main_frame.pack(fill=tk.BOTH, expand=True)

    ttk.Label(main_frame, text="输入目录（可多选）").grid(row=0, column=0, sticky="nw", pady=(0, 8))
    input_list_frame = ttk.Frame(main_frame)
    input_list_frame.grid(row=0, column=1, sticky="nsew", padx=(8, 8), pady=(0, 8))
    input_listbox = tk.Listbox(input_list_frame, height=7, selectmode=tk.EXTENDED, font=('Segoe UI', 10), activestyle='dotbox', relief='solid', borderwidth=1)
    input_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    input_scroll = ttk.Scrollbar(input_list_frame, orient=tk.VERTICAL, command=input_listbox.yview)
    input_scroll.pack(side=tk.RIGHT, fill=tk.Y)
    input_listbox.config(yscrollcommand=input_scroll.set)

    input_btn_frame = ttk.Frame(main_frame)
    input_btn_frame.grid(row=0, column=2, sticky="n", pady=(0, 8))
    ttk.Button(input_btn_frame, text="添加目录...", command=add_input_dirs).pack(fill=tk.X, pady=(0, 6))
    ttk.Button(input_btn_frame, text="删除选中", command=remove_selected).pack(fill=tk.X, pady=(0, 6))
    ttk.Button(input_btn_frame, text="清空", command=clear_inputs).pack(fill=tk.X)

    ttk.Label(main_frame, text="输出目录").grid(row=1, column=0, sticky="w", pady=(0, 8))
    ttk.Entry(main_frame, textvariable=output_var).grid(row=1, column=1, sticky="ew", padx=(8, 8), pady=(0, 8))
    ttk.Button(main_frame, text="选择...", command=choose_output).grid(row=1, column=2, pady=(0, 8))

    ttk.Label(main_frame, text="并行线程数").grid(row=2, column=0, sticky="w", pady=(0, 8))
    ttk.Spinbox(main_frame, from_=1, to=max(2, (os.cpu_count() or 2) * 4), textvariable=workers_var, width=10).grid(row=2, column=1, sticky="w", padx=(8, 8), pady=(0, 8))

    ttk.Progressbar(main_frame, variable=progress_var, maximum=100, style='Horizontal.TProgressbar').grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 10))
    ttk.Label(main_frame, textvariable=status_var).grid(row=4, column=0, columnspan=3, sticky="w", pady=(0, 14))

    run_btn = ttk.Button(main_frame, text="开始修复", command=start)
    run_btn.grid(row=5, column=0, columnspan=3, pady=(6, 0))

    main_frame.columnconfigure(1, weight=1)
    main_frame.rowconfigure(0, weight=1)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="批量修复目录下的 MOBI 文件，并保持目录结构输出")
    parser.add_argument("input_dirs", nargs='*', default=None, help="输入目录，可填写多个；默认当前目录")
    parser.add_argument("output_dir", nargs='?', default=None, help="输出目录，默认脚本同级的 fixed_mobi")
    parser.add_argument("-s", "--split", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("-i", "--hd", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, default=max(2, (os.cpu_count() or 2)), help="并行线程数，默认按 CPU 核心数启动")
    parser.add_argument("--gui", action="store_true", help="启动图形界面")
    args = parser.parse_args()

    if args.gui or not args.input_dirs:
        launch_gui()
        return

    script_dir = get_output_base_dir()
    log_path = script_dir / LOG_FILE
    input_roots = [Path(p).resolve() for p in args.input_dirs]
    output_root = Path(args.output_dir).resolve() if args.output_dir else (script_dir / DEFAULT_OUTPUT_FOLDER).resolve()

    with open(log_path, 'w', encoding='utf-8') as f:
        f.write(f"转换日志 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n{'='*40}\n")

    if not Path(KINDLEUNPACK_SCRIPT).exists():
        log(f"错误：找不到 {KINDLEUNPACK_SCRIPT}", log_path)
        sys.exit(1)
    if not Path(KINDLEGEN_EXE).exists():
        log(f"错误：找不到 {KINDLEGEN_EXE}", log_path)
        sys.exit(1)

    normalized_inputs = []
    for input_root in input_roots:
        if not input_root.exists() or not input_root.is_dir():
            log(f"错误：输入目录不存在或不是目录：{input_root}", log_path)
            sys.exit(1)
        normalized_inputs.append(input_root)

    if not normalized_inputs:
        log("错误：未提供有效输入目录", log_path)
        sys.exit(1)

    output_root.mkdir(parents=True, exist_ok=True)
    for input_root in normalized_inputs:
        all_files = gather_input_files(input_root)
        if not all_files:
            log(f"输入目录中没有文件：{input_root}", log_path)
            continue

        sub_output_root = output_root / input_root.name if len(normalized_inputs) > 1 else output_root
        log(f"输入目录：{input_root}", log_path)
        log(f"输出目录：{sub_output_root}", log_path)
        log(f"发现文件总数：{len(all_files)}", log_path)
        log(f"并行线程数：{args.workers}", log_path)

        success_count = 0
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = [executor.submit(process_file, file_path, input_root, sub_output_root, log_path) for file_path in all_files]
            for future in as_completed(futures):
                if future.result():
                    success_count += 1

        failure_count = len(all_files) - success_count
        log(f"处理完成：成功 {success_count}，失败 {failure_count}，总数 {len(all_files)}", log_path)
        log(f"输出目录已生成：{sub_output_root}", log_path)

    if sys.stdin and sys.stdin.isatty():
        input("处理完成，按任意键退出...")

if __name__ == "__main__":
    main()