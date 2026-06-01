# -*- coding: utf-8 -*-
"""
建筑高度计算 GUI 程序
基于ArcPy处理LAS点云和建筑面，计算建筑高度
"""
import shutil
import arcpy
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import traceback

# 设置ArcPy环境
arcpy.env.overwriteOutput = True

# ============================================================================
# 处理函数
# ============================================================================
def process_building_height(las_file, building_shp, output_dir, cell_size, progress_callback=None, log_callback=None):
    """
    计算建筑高度的主处理函数

    参数:
        las_file: LAS文件路径
        building_shp: 建筑面Shapefile路径
        output_dir: 最终输出目录
        cell_size: 栅格像元大小
        progress_callback: 进度回调函数(percent, message)
        log_callback: 日志回调函数(message)

    返回:
        success: 是否成功
        result_path: 最终输出路径
    """
    def log(msg):
        if log_callback:
            log_callback(msg)
        else:
            print(msg)

    def progress(percent, msg):
        if progress_callback:
            progress_callback(percent, msg)
        log(msg)

    try:
        # 初始化进度
        progress(0, "开始处理...")

        # =========================
        # 参数设置
        # =========================
        # 在输出目录下创建临时地理数据库
        gdb_name = "temp_results.gdb"
        out_gdb = os.path.join(output_dir, gdb_name)

        # 如果gdb已存在，先删除
        if arcpy.Exists(out_gdb):
            log(f"删除已存在的临时地理数据库: {out_gdb}")
            try:
                arcpy.management.Delete(out_gdb)
            except Exception as e:
                log(f"警告: 删除现有gdb失败: {e}")
                # 尝试其他方法
                try:
                    import shutil
                    shutil.rmtree(out_gdb, ignore_errors=True)
                except:
                    pass

        log(f"输出目录: {output_dir}")

        # 确保输出目录存在
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)

        # 创建临时地理数据库
        log(f"创建临时地理数据库: {out_gdb}")
        try:
            arcpy.management.CreateFileGDB(os.path.dirname(out_gdb), os.path.basename(out_gdb))
            log(f"临时地理数据库创建成功: {out_gdb}")
        except Exception as e:
            error_msg = f"创建临时地理数据库失败: {e}\n请检查ArcGIS许可和目录权限。"
            log(error_msg)
            raise Exception(error_msg)

        # =========================
        # 输出路径（中间结果在GDB，最终结果在输出目录）
        # =========================
        # LAS数据集输出到文件目录（与原始脚本一致）
        lasd = os.path.join(os.path.dirname(las_file), "data.lasd")
        if os.path.exists(lasd):
            os.remove(lasd)

        # 中间结果在临时GDB
        dsm = os.path.join(out_gdb, "DSM")
        dtm = os.path.join(out_gdb, "DTM")
        ndsm = os.path.join(out_gdb, "nDSM")
        building_in = os.path.join(out_gdb, "building_in")
        height_table = os.path.join(out_gdb, "height_table")

        # 最终结果在用户指定目录
        building_out_name = "building_height.shp"
        building_out = os.path.join(output_dir, building_out_name)

        progress(5, "参数设置完成")

        # =========================
        # Step 1 创建 LAS Dataset
        # =========================
        progress(10, "创建 LAS Dataset...")
        arcpy.management.CreateLasDataset(
            input=las_file,
            out_las_dataset=lasd,
        )

        # =========================
        # Step 2 分类
        # =========================
        progress(20, "LAS 分类（地面、建筑）...")
        arcpy.ddd.ClassifyLasGround(lasd)
        arcpy.ddd.ClassifyLasBuilding(lasd)

        # =========================
        # Step 3 DSM（关键：MAX）
        # =========================
        progress(30, "生成 DSM...")
        arcpy.conversion.LasDatasetToRaster(
            lasd,
            dsm,
            value_field="ELEVATION",
            sampling_type="CELLSIZE",
            sampling_value=cell_size
        )

        # =========================
        # Step 4 DTM（地面）
        # =========================
        progress(40, "生成 DTM...")
        ground_layer = "ground_layer"
        arcpy.management.MakeLasDatasetLayer(
            lasd,
            ground_layer,
            class_code=[2]
        )

        arcpy.conversion.LasDatasetToRaster(
            ground_layer,
            dtm,
            value_field="ELEVATION",
            sampling_type="CELLSIZE",
            sampling_value=cell_size
        )

        # =========================
        # Step 5 nDSM
        # =========================
        progress(50, "计算 nDSM...")
        ndsm_raster = arcpy.sa.Minus(dsm, dtm)
        ndsm_raster.save(ndsm)

        # =========================
        # Step 6 建筑面内缩
        # =========================
        progress(60, "建筑面内缩...")
        arcpy.analysis.Buffer(
            building_shp,
            building_in,
            "-0.5 Meters"
        )

        # =========================
        # Step 7 Zonal（P95）
        # =========================
        progress(70, "计算建筑高度（P95）...")
        arcpy.sa.ZonalStatisticsAsTable(
            in_zone_data=building_in,
            zone_field="OBJECTID",
            in_value_raster=ndsm,
            out_table=height_table,
            statistics_type="PERCENTILE",
            percentile_values=[95]
        )

        # =========================
        # Step 8 回写结果
        # =========================
        progress(80, "写入结果...")



        # 添加高度字段
        fields = [f.name for f in arcpy.ListFields(building_shp)]
        if "height" not in fields:
            arcpy.management.AddField(building_shp, "height", "DOUBLE")

        # 连接高度数据

        arcpy.management.JoinField(
            building_in,
            "OBJECTID",
            height_table,
            "OBJECTID",
            ["PCT95"]
        )

        # 计算高度字段
        arcpy.management.CalculateField(
            building_in,
            "height",
            "!PCT95!",
            "PYTHON3"
        )

        ###计算层数

        arcpy.management.AddField(building_in, "floor_num", "TEXT", field_length=10)

        codeblock = "def get_structure(val):\n" \
                    "    import math\n" \
                    "    if val is None:\n" \
                    "        return \"\"\n" \
                    "    num = math.ceil(val / 5)\n" \
                    "    return \"砖{}\".format(num)"

        arcpy.management.CalculateField(
            building_in,
            "floor_num",
            "get_structure(!PCT95!)",
            "PYTHON3",
            codeblock
        )
        
        """
        砖1改为砖
         """
        arcpy.management.CalculateField(
            building_in,
            "floor_num",
            '"砖" if (!PCT95! + 4) // 5 == 1 else "砖" + str((!PCT95! + 4) // 5)',
            "PYTHON3"
        )


        # 安全检查
        if arcpy.Exists(building_out):
            arcpy.Delete_management(building_out)

        # 复制建筑面到输出目录
        arcpy.management.CopyFeatures(building_in, building_out)
        # 清理临时LAS数据集（可选）
        if os.path.exists(lasd):
            try:
                arcpy.management.Delete(lasd)
                log(f"清理临时LAS数据集: {lasd}")
            except:
                pass

        progress(100, f"处理完成！结果保存到: {building_out}")
        return True, building_out

    except Exception as e:
        error_msg = f"处理过程中发生错误:\n{str(e)}\n\n详细错误:\n{traceback.format_exc()}"
        log(error_msg)
        return False, error_msg

# ============================================================================
# GUI 应用程序
# ============================================================================
class BuildingHeightApp:
    def __init__(self, root):
        self.root = root
        self.root.title("建筑高度计算工具")
        self.root.geometry("800x700")
        self.root.resizable(True, True)

        # 设置图标（如果有）
        try:
            self.root.iconbitmap(default='')  # 可以添加图标路径
        except:
            pass

        # 变量
        self.las_file = tk.StringVar()
        self.building_shp = tk.StringVar()
        self.output_dir = tk.StringVar()
        self.cell_size = tk.DoubleVar(value=0.5)

        # 运行状态
        self.is_running = False

        # 设置样式
        self.setup_styles()

        # 初始化UI
        self.setup_ui()

    def setup_styles(self):
        """设置GUI样式"""
        style = ttk.Style()

        # 尝试使用clam主题（更现代）
        available_themes = style.theme_names()
        if 'clam' in available_themes:
            style.theme_use('clam')

        # 配置按钮样式
        style.configure('Accent.TButton', font=('Arial', 10, 'bold'))
        style.configure('TButton', font=('Arial', 9))
        style.configure('TLabel', font=('Arial', 9))
        style.configure('Title.TLabel', font=('Arial', 16, 'bold'))

        # 配置进度条颜色
        style.configure('Horizontal.TProgressbar', background='#4CAF50')

    def setup_ui(self):
        """设置用户界面"""
        # 主框架
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 标题
        title_label = ttk.Label(
            main_frame,
            text="建筑高度计算工具",
            style="Title.TLabel"
        )
        title_label.pack(pady=(0, 20))

        # 说明
        desc_label = ttk.Label(
            main_frame,
            text="使用ArcPy处理LAS点云和建筑面数据，计算建筑高度（P95）。\n中间结果保存在输出目录下的临时地理数据库(temp_results.gdb)，最终结果输出到指定目录。",
            font=("Arial", 10),
            justify=tk.LEFT
        )
        desc_label.pack(pady=(0, 20))

        # 输入框架
        input_frame = ttk.LabelFrame(main_frame, text="输入参数", padding="15")
        input_frame.pack(fill=tk.X, pady=(0, 15))

        # LAS文件选择
        ttk.Label(input_frame, text="LAS点云文件:").grid(row=0, column=0, sticky=tk.W, pady=5)
        ttk.Entry(input_frame, textvariable=self.las_file, width=50).grid(row=0, column=1, padx=(10, 5), pady=5)
        ttk.Button(input_frame, text="浏览...", command=self.browse_las_file).grid(row=0, column=2, padx=(0, 10), pady=5)

        # 建筑面选择
        ttk.Label(input_frame, text="建筑面Shapefile:").grid(row=1, column=0, sticky=tk.W, pady=5)
        ttk.Entry(input_frame, textvariable=self.building_shp, width=50).grid(row=1, column=1, padx=(10, 5), pady=5)
        ttk.Button(input_frame, text="浏览...", command=self.browse_building_shp).grid(row=1, column=2, padx=(0, 10), pady=5)

        # 输出目录
        ttk.Label(input_frame, text="输出目录:").grid(row=2, column=0, sticky=tk.W, pady=5)
        ttk.Entry(input_frame, textvariable=self.output_dir, width=50).grid(row=2, column=1, padx=(10, 5), pady=5)
        ttk.Button(input_frame, text="浏览...", command=self.browse_output_dir).grid(row=2, column=2, padx=(0, 10), pady=5)

        # 单元格大小
        ttk.Label(input_frame, text="栅格像元大小 (米):").grid(row=3, column=0, sticky=tk.W, pady=5)
        ttk.Spinbox(input_frame, textvariable=self.cell_size, from_=0.1, to=10.0, increment=0.1, width=10).grid(row=3, column=1, sticky=tk.W, padx=(10, 0), pady=5)

        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=(0, 15))

        ttk.Button(button_frame, text="开始处理", command=self.start_processing, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(button_frame, text="清除日志", command=self.clear_log).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(button_frame, text="关于", command=self.show_about).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(button_frame, text="退出", command=self.root.quit).pack(side=tk.LEFT)

        # 进度条
        self.progress_bar = ttk.Progressbar(main_frame, mode='determinate', length=400)
        self.progress_bar.pack(pady=(0, 10))

        self.progress_label = ttk.Label(main_frame, text="准备就绪", font=("Arial", 9))
        self.progress_label.pack(pady=(0, 10))

        # 日志输出
        log_frame = ttk.LabelFrame(main_frame, text="处理日志", padding="10")
        log_frame.pack(fill=tk.BOTH, expand=True)

        self.log_text = scrolledtext.ScrolledText(
            log_frame,
            height=15,
            wrap=tk.WORD,
            font=("Consolas", 9)
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # 配置标签
        self.log_text.tag_config("INFO", foreground="black")
        self.log_text.tag_config("SUCCESS", foreground="green")
        self.log_text.tag_config("ERROR", foreground="red")
        self.log_text.tag_config("WARNING", foreground="orange")

        # 设置列权重
        input_frame.columnconfigure(1, weight=1)

    def browse_las_file(self):
        """浏览LAS文件"""
        filename = filedialog.askopenfilename(
            title="选择LAS点云文件",
            filetypes=[("LAS文件", "*.las"), ("所有文件", "*.*")]
        )
        if filename:
            self.las_file.set(filename)

    def browse_building_shp(self):
        """浏览建筑面Shapefile"""
        filename = filedialog.askopenfilename(
            title="选择建筑面Shapefile",
            filetypes=[("Shapefile", "*.shp"), ("所有文件", "*.*")]
        )
        if filename:
            self.building_shp.set(filename)

    def browse_output_dir(self):
        """浏览输出目录"""
        directory = filedialog.askdirectory(title="选择输出目录")
        if directory:
            self.output_dir.set(directory)

    def log_message(self, message, tag="INFO"):
        """添加日志消息"""
        self.log_text.insert(tk.END, f"{message}\n", tag)
        self.log_text.see(tk.END)
        self.root.update_idletasks()

    def clear_log(self):
        """清除日志"""
        self.log_text.delete(1.0, tk.END)

    def update_progress(self, percent, message):
        """更新进度"""
        self.progress_bar['value'] = percent
        self.progress_label.config(text=message)
        self.log_message(message)
        self.root.update_idletasks()

    def start_processing(self):
        """开始处理"""
        # 检查输入
        if not self.las_file.get():
            messagebox.showerror("错误", "请选择LAS点云文件")
            return

        if not self.building_shp.get():
            messagebox.showerror("错误", "请选择建筑面Shapefile")
            return

        if not self.output_dir.get():
            messagebox.showerror("错误", "请选择输出目录")
            return

        # 检查文件是否存在
        if not os.path.exists(self.las_file.get()):
            messagebox.showerror("错误", f"LAS文件不存在:\n{self.las_file.get()}")
            return

        if not os.path.exists(self.building_shp.get()):
            messagebox.showerror("错误", f"建筑面文件不存在:\n{self.building_shp.get()}")
            return

        # 防止重复运行
        if self.is_running:
            messagebox.showwarning("警告", "处理已在运行中")
            return

        # 重置进度
        self.progress_bar['value'] = 0
        self.progress_label.config(text="开始处理...")
        self.clear_log()

        # 禁用按钮
        self.is_running = True
        self.root.config(cursor="watch")

        # 在新线程中运行处理
        thread = threading.Thread(target=self.run_processing, daemon=True)
        thread.start()

    def run_processing(self):
        """运行处理函数"""
        try:
            # 调用处理函数
            success, result = process_building_height(
                las_file=self.las_file.get(),
                building_shp=self.building_shp.get(),
                output_dir=self.output_dir.get(),
                cell_size=self.cell_size.get(),
                progress_callback=self.update_progress,
                log_callback=self.log_message
            )

            # 处理完成
            self.root.after(0, self.processing_finished, success, result)

        except Exception as e:
            error_msg = f"运行处理时发生错误:\n{str(e)}"
            self.root.after(0, self.processing_finished, False, error_msg)

    def processing_finished(self, success, result):
        """处理完成回调"""
        # 恢复界面
        self.is_running = False
        self.root.config(cursor="")

        # 显示结果
        if success:
            self.log_message(f"✓ 处理成功！结果保存到: {result}", "SUCCESS")
            messagebox.showinfo("成功", f"处理完成！\n\n结果保存到:\n{result}")
        else:
            self.log_message(f"✗ 处理失败: {result}", "ERROR")
            messagebox.showerror("错误", f"处理失败:\n\n{result}")

    def show_about(self):
        """显示关于对话框"""
        about_text = """建筑高度计算工具 v1.0

使用ArcPy处理LAS点云和建筑面数据，计算建筑高度（P95百分位数）。

功能：
• 读取LAS点云数据和建筑面Shapefile
• 自动分类地面和建筑点
• 生成DSM、DTM和nDSM
• 计算每个建筑面的高度（P95）
• 中间结果保存在输出目录下的临时地理数据库(temp_results.gdb)
• 最终结果输出到指定目录

作者: Claude Code
依赖: ArcGIS Desktop/Pro with ArcPy
        """
        messagebox.showinfo("关于", about_text)

# ============================================================================
# 主程序
# ============================================================================
def main():
    # 检查ArcPy可用性
    try:
        import arcpy
    except ImportError:
        messagebox.showerror("错误", "无法导入ArcPy。请确保已安装ArcGIS Desktop或ArcGIS Pro。")
        return

    # 创建GUI
    root = tk.Tk()

    # 设置主题（如果可用）
    try:
        root.tk.call('source', 'azure.tcl')
        root.tk.call('set_theme', 'dark')
    except:
        pass

    app = BuildingHeightApp(root)

    # 启动主循环
    root.mainloop()

if __name__ == "__main__":
    main()