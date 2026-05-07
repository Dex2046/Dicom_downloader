"""
main_window.py
==============
DICOM PACS 批量下载工具主窗口 v1.1

新增功能：
  - 导入 / 导出下载任务列表（CSV / JSON）
  - 查询结果树状展开：Study → Series（双击展开，可选序列下载）
  - 全局颜色修复（配合 main.py Fusion 样式）
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import (
    Qt, QThreadPool, QRunnable, QObject,
    pyqtSignal, pyqtSlot, QRectF,
)
from PyQt6.QtGui import QFont, QColor, QBrush, QIcon, QPixmap, QPainter
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QLabel, QLineEdit, QPushButton,
    QComboBox, QSplitter, QHeaderView, QProgressBar,
    QTableWidget, QTableWidgetItem, QFileDialog,
    QMessageBox, QStatusBar, QApplication,
    QAbstractItemView, QSizePolicy, QTreeWidget, QTreeWidgetItem,
    QMenu,
)

from core.node_store import load_nodes, get_default_node_id
from core.dicom_query import query_studies, query_series
from core.dicom_retrieve import retrieve_study, retrieve_series
from core.task_io import (
    import_tasks, export_tasks, resolve_tasks_by_accession, TASK_FIELDS,
)
from ui.node_manager import NodeManagerDialog

logger = logging.getLogger(__name__)

# ── 工作线程信号 ───────────────────────────────────────────────────────────
class WorkerSignals(QObject):
    finished = pyqtSignal(int, int, list)   # total, received, errors
    progress = pyqtSignal(int, int, str)    # total, received, path
    error    = pyqtSignal(str)
    results  = pyqtSignal(list)             # 查询结果


class QueryWorker(QRunnable):
    def __init__(self, node: Dict, kwargs: Dict):
        super().__init__()
        self._node   = node
        self._kwargs = kwargs
        self.signals = WorkerSignals()

    @pyqtSlot()
    def run(self):
        try:
            results = query_studies(self._node, **self._kwargs)
            self.signals.results.emit(results)
        except Exception as exc:
            self.signals.error.emit(str(exc))


class SeriesQueryWorker(QRunnable):
    """后台查询指定 Study 下的序列列表。"""

    def __init__(self, node: Dict, study_uid: str, tree_item: QTreeWidgetItem):
        super().__init__()
        self._node      = node
        self._study_uid = study_uid
        self._item      = tree_item
        self.signals    = WorkerSignals()

    @pyqtSlot()
    def run(self):
        try:
            series = query_series(self._node, self._study_uid)
            self.signals.results.emit(series)
        except Exception as exc:
            self.signals.error.emit(str(exc))


class DownloadWorker(QRunnable):
    """后台下载一个 Study 或 Series。"""

    def __init__(self, row_id: int, node: Dict, study_uid: str,
                 save_dir: str, mode: str,
                 series_uid: str = ""):
        super().__init__()
        self._row_id    = row_id
        self._node      = node
        self._study_uid = study_uid
        self._series_uid= series_uid
        self._save_dir  = save_dir
        self._mode      = mode
        self.signals    = WorkerSignals()
        self._cancel    = threading.Event()

    def cancel(self):
        """请求取消下载。"""
        self._cancel.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    @pyqtSlot()
    def run(self):
        def cb(total, received, path):
            self.signals.progress.emit(total, received, path)
        try:
            if self._series_uid:
                total, received, errors = retrieve_series(
                    self._node, self._study_uid, self._series_uid,
                    self._save_dir, mode=self._mode, progress_cb=cb,
                    cancel_event=self._cancel,
                )
            else:
                total, received, errors = retrieve_study(
                    self._node, self._study_uid,
                    self._save_dir, mode=self._mode, progress_cb=cb,
                    cancel_event=self._cancel,
                )
            if self._cancel.is_set():
                errors = errors or []
                errors.append("用户取消下载")
            self.signals.finished.emit(total, received, errors)
        except Exception as exc:
            self.signals.error.emit(str(exc))


# ── 下载队列状态 ───────────────────────────────────────────────────────────
_S_WAIT = "等待"
_S_RUN  = "下载中"
_S_DONE = "完成"
_S_FAIL = "失败"
_S_STOP = "已停止"

DL_COLS = ["患者 ID", "检查日期", "类型", "描述", "图像数", "进度", "状态"]

# ── Study 树节点数据键 ─────────────────────────────────────────────────────
_KEY_TYPE  = Qt.ItemDataRole.UserRole
_KEY_META  = Qt.ItemDataRole.UserRole + 1   # type: ignore[operator]


# ── 主窗口 ────────────────────────────────────────────────────────────────
class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle("DICOM PACS 批量下载工具 v1.7")
        self.setMinimumSize(1200, 780)

        self._nodes:          List[Dict] = []
        self._current_node:   Optional[Dict] = None
        self._save_dir:       str = str(Path.home() / "PACS_Downloads")
        self._thread_pool     = QThreadPool()
        self._thread_pool.setMaxThreadCount(1)   # 串行下载，避免 C-MOVE SCP 端口冲突
        self._dl_rows:        List[Dict[str, Any]] = []
        self._active_dl       = 0
        self._current_worker: Optional[DownloadWorker] = None

        # Study UID → tree item（用于回填序列子节点）
        self._study_items:    Dict[str, QTreeWidgetItem] = {}

        self._build_ui()
        self._refresh_nodes()

    # ══════════════════════════════════════════════════════════════════════
    #  UI 构建
    # ══════════════════════════════════════════════════════════════════════
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(4)
        root.setContentsMargins(8, 8, 8, 8)

        # ── ① 顶部工具栏 ──────────────────────────────────────────────────
        root.addLayout(self._build_toolbar())

        # ── ② 中部：查询区 + 结果树 ─────────────────────────────────────
        # 查询条件面板宽度与工具栏节点区域（标签+下拉框+按钮）右边缘对齐
        # 结果面板左边缘 = 保存路径标签左边缘
        mid_hl = QHBoxLayout()
        mid_hl.setSpacing(6)
        mid_hl.setContentsMargins(0, 0, 0, 0)

        self._query_panel = self._build_query_panel()
        self._result_panel = self._build_result_panel()

        # 让查询面板宽度跟随 node_combo + 按钮
        self._query_panel.setMinimumWidth(200)
        self.node_combo.currentIndexChanged.connect(self._sync_query_panel_width)

        mid_hl.addWidget(self._query_panel, 0)
        mid_hl.addWidget(self._result_panel, 1)
        root.addLayout(mid_hl, stretch=4)

        # 初始同步一次宽度（需等控件 layout 完成后）
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, self._sync_query_panel_width)

        # ── ③ 下载队列 ────────────────────────────────────────────────────
        root.addWidget(self._build_download_panel(), stretch=2)

        # 状态栏
        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("就绪")

    # ── 工具栏 ─────────────────────────────────────────────────────────────
    def _build_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        _ROW_H = 32  # 工具栏统一行高

        node_lbl = QLabel("PACS 节点:")
        node_lbl.setFixedHeight(_ROW_H)
        node_lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.node_combo = QComboBox()
        self.node_combo.setFixedHeight(_ROW_H)
        self.node_combo.setMinimumWidth(220)
        self.node_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.node_combo.currentIndexChanged.connect(self._on_node_changed)

        self._manage_btn = QPushButton()
        self._manage_btn.setObjectName("secondary")
        self._manage_btn.setFixedSize(_ROW_H, _ROW_H)
        self._manage_btn.setToolTip("管理 PACS 节点")
        # 用 SVG 绘制齿轮图标，确保跨平台可用
        gear_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24">'
            '<path fill="#37474F" d="M12,15.5A3.5,3.5 0 0,1 8.5,12A3.5,3.5 0 0,1 12,8.5'
            'A3.5,3.5 0 0,1 15.5,12A3.5,3.5 0 0,1 12,15.5M19.43,12.97C19.47,12.65 19.5,12.33'
            ' 19.5,12C19.5,11.67 19.47,11.34 19.43,11L21.54,9.37C21.73,9.22 21.78,8.95 21.66,'
            '8.73L19.66,5.27C19.54,5.05 19.27,4.96 19.05,5.05L16.56,6.05C16.04,5.66 15.5,5.32'
            ' 14.87,5.07L14.5,2.42C14.46,2.18 14.25,2 14,2H10C9.75,2 9.54,2.18 9.5,2.42L9.13,'
            '5.07C8.5,5.32 7.96,5.66 7.44,6.05L4.95,5.05C4.73,4.96 4.46,5.05 4.34,5.27L2.34,'
            '8.73C2.21,8.95 2.27,9.22 2.46,9.37L4.57,11C4.53,11.34 4.5,11.67 4.5,12C4.5,12.33'
            ' 4.53,12.65 4.57,13L2.46,14.63C2.27,14.78 2.21,15.05 2.34,15.27L4.34,18.73C4.46,'
            '18.95 4.73,19.04 4.95,18.95L7.44,17.94C7.96,18.34 8.5,18.68 9.13,18.93L9.5,21.58'
            'C9.54,21.82 9.75,22 10,22H14C14.25,22 14.46,21.82 14.5,21.58L14.87,18.93C15.5,18.67'
            ' 16.04,18.34 16.56,17.94L19.05,18.95C19.27,19.04 19.54,18.95 19.66,18.73L21.66,'
            '15.27C21.78,15.05 21.73,14.78 21.54,14.63L19.43,12.97Z"/>'
            '</svg>'
        )
        from PyQt6.QtSvg import QSvgRenderer
        from PyQt6.QtGui import QImage
        renderer = QSvgRenderer(gear_svg.encode())
        img = QImage(20, 20, QImage.Format.Format_ARGB32)
        img.fill(0)
        painter = QPainter(img)
        renderer.render(painter)
        painter.end()
        gear_pixmap = QPixmap.fromImage(img)
        self._manage_btn.setIcon(QIcon(gear_pixmap))
        self._manage_btn.clicked.connect(self._open_node_manager)

        path_lbl = QLabel("保存路径:")
        path_lbl.setFixedHeight(_ROW_H)
        path_lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.path_edit = QLineEdit(self._save_dir)
        self.path_edit.setFixedHeight(_ROW_H)
        self.path_edit.setMinimumWidth(200)
        self.path_edit.textChanged.connect(lambda t: setattr(self, "_save_dir", t.strip()))
        browse_btn = QPushButton("浏览…")
        browse_btn.setObjectName("secondary")
        browse_btn.setFixedSize(70, _ROW_H)
        browse_btn.clicked.connect(self._browse_dir)

        row.addWidget(node_lbl)
        row.addWidget(self.node_combo)
        row.addWidget(self._manage_btn)
        row.addSpacing(16)
        row.addWidget(path_lbl)
        row.addWidget(self.path_edit, 1)
        row.addWidget(browse_btn)
        return row

    # ── 查询区 ─────────────────────────────────────────────────────────────
    def _build_query_panel(self) -> QGroupBox:
        box = QGroupBox("查询条件")
        vl = QVBoxLayout(box)
        vl.setSpacing(4)
        vl.setContentsMargins(8, 14, 8, 6)

        def _r(lbl_txt: str, widget: QWidget):
            hl = QHBoxLayout()
            lbl = QLabel(lbl_txt)
            lbl.setFixedWidth(60)
            lbl.setStyleSheet("color:#37474F; background:transparent;")
            hl.addWidget(lbl)
            hl.addWidget(widget)
            return hl

        self.q_pid   = QLineEdit(); self.q_pid.setPlaceholderText("患者 ID")
        self.q_name  = QLineEdit(); self.q_name.setPlaceholderText("姓名（支持 * 通配）")
        self.q_df    = QLineEdit(); self.q_df.setPlaceholderText("YYYYMMDD")
        self.q_dt    = QLineEdit(); self.q_dt.setPlaceholderText("YYYYMMDD（可空）")
        self.q_mod   = QLineEdit(); self.q_mod.setPlaceholderText("CT / MR / PT …")
        self.q_acc   = QLineEdit(); self.q_acc.setPlaceholderText("流水号")
        self.q_desc  = QLineEdit(); self.q_desc.setPlaceholderText("检查描述")

        vl.addLayout(_r("患者 ID",  self.q_pid))
        vl.addLayout(_r("患者姓名", self.q_name))

        date_hl = QHBoxLayout()
        lbl_d = QLabel("检查日期")
        lbl_d.setFixedWidth(60)
        lbl_d.setStyleSheet("color:#37474F; background:transparent;")
        date_hl.addWidget(lbl_d)
        date_hl.addWidget(self.q_df)
        date_hl.addWidget(QLabel("→"))
        date_hl.addWidget(self.q_dt)
        vl.addLayout(date_hl)

        vl.addLayout(_r("设备类型", self.q_mod))
        vl.addLayout(_r("流水号",   self.q_acc))
        vl.addLayout(_r("检查描述", self.q_desc))

        vl.addSpacing(4)

        # 查询 + 清空 按钮
        _BTN_H = 30
        btn_hl = QHBoxLayout()
        q_btn = QPushButton("🔍  查询")
        q_btn.setFixedHeight(_BTN_H)
        cl_btn = QPushButton("清空")
        cl_btn.setObjectName("secondary")
        cl_btn.setFixedHeight(_BTN_H)
        cl_btn.setFixedWidth(60)
        btn_hl.addWidget(q_btn, 1)
        btn_hl.addWidget(cl_btn)
        vl.addLayout(btn_hl)

        # 导入 / 导出 按钮（放在查询条件下方）
        io_hl = QHBoxLayout()
        self.imp_btn = QPushButton("📂 导入列表")
        self.imp_btn.setObjectName("secondary")
        self.exp_btn = QPushButton("💾 导出列表")
        self.exp_btn.setObjectName("secondary")
        for b in (self.imp_btn, self.exp_btn):
            b.setFixedHeight(28)
        io_hl.addWidget(self.imp_btn, 1)
        io_hl.addWidget(self.exp_btn, 1)
        vl.addLayout(io_hl)

        q_btn.clicked.connect(self._do_query)
        cl_btn.clicked.connect(self._clear_query_form)
        self.imp_btn.clicked.connect(self._import_list)
        self.exp_btn.clicked.connect(self._export_list)

        return box

    # ── 结果树 ─────────────────────────────────────────────────────────────
    def _build_result_panel(self) -> QGroupBox:
        box = QGroupBox("查询结果  （双击 Study 行展开序列；可多选后下载）")
        vl = QVBoxLayout(box)

        self.result_tree = QTreeWidget()
        self.result_tree.setColumnCount(8)
        self.result_tree.setHeaderLabels([
            "患者 ID", "患者姓名", "检查日期", "设备",
            "检查/序列描述", "图像数", "流水号", "Study / Series UID",
        ])
        self.result_tree.setAlternatingRowColors(True)
        self.result_tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.result_tree.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.result_tree.setUniformRowHeights(True)

        # 列宽
        for i, w in enumerate([100, 110, 90, 55, 200, 60, 100, 0]):
            self.result_tree.setColumnWidth(i, w)
        self.result_tree.header().setStretchLastSection(True)

        # 双击展开序列
        self.result_tree.itemDoubleClicked.connect(self._on_tree_double_click)
        # 右键菜单
        self.result_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.result_tree.customContextMenuRequested.connect(self._tree_context_menu)

        ctrl_hl = QHBoxLayout()
        _BTN_H = 30
        self.result_count_lbl = QLabel("共 0 个 Study")
        self.result_count_lbl.setStyleSheet("color:#1565C0; background:transparent;")
        self.result_count_lbl.setFixedHeight(_BTN_H)
        self.result_count_lbl.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        sel_all = QPushButton("全选")
        sel_all.setObjectName("secondary")
        sel_all.setFixedHeight(_BTN_H)
        sel_none = QPushButton("取消")
        sel_none.setObjectName("secondary")
        sel_none.setFixedHeight(_BTN_H)

        self.dl_sel_btn  = QPushButton("⬇ 下载选中")
        self.dl_sel_btn.setFixedHeight(_BTN_H)
        self.dl_all_btn  = QPushButton("⬇ 全部下载")
        self.dl_all_btn.setFixedHeight(_BTN_H)

        sel_all.clicked.connect(self.result_tree.selectAll)
        sel_none.clicked.connect(self.result_tree.clearSelection)
        self.dl_sel_btn.clicked.connect(self._download_selected)
        self.dl_all_btn.clicked.connect(self._download_all)

        ctrl_hl.addWidget(self.result_count_lbl)
        ctrl_hl.addStretch()
        ctrl_hl.addWidget(sel_all)
        ctrl_hl.addWidget(sel_none)
        ctrl_hl.addWidget(self.dl_sel_btn)
        ctrl_hl.addWidget(self.dl_all_btn)

        vl.addWidget(self.result_tree)
        vl.addLayout(ctrl_hl)
        return box

    # ── 下载队列面板 ───────────────────────────────────────────────────────
    def _build_download_panel(self) -> QGroupBox:
        box = QGroupBox("下载队列")
        vl = QVBoxLayout(box)

        _BTN_H = 30
        btn_hl = QHBoxLayout()

        # ── 停止按钮（带 SVG 圆形停止图标） ──
        self.stop_btn    = QPushButton("停止")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setFixedHeight(_BTN_H)
        stop_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
            '<circle cx="8" cy="8" r="7.5" fill="none" stroke="#FFFFFF" stroke-width="1.5"/>'
            '<rect x="5" y="5" width="6" height="6" rx="1" fill="#FFFFFF"/>'
            '</svg>'
        )
        from PyQt6.QtSvg import QSvgRenderer as _SR
        from PyQt6.QtGui import QImage as _I
        _sr = _SR(stop_svg.encode())
        _img = _I(16, 16, _I.Format.Format_ARGB32)
        _img.fill(0)
        _p = QPainter(_img)
        _sr.render(_p)
        _p.end()
        self.stop_btn.setIcon(QIcon(QPixmap.fromImage(_img)))

        # ── 全部停止按钮（同样带停止图标） ──
        self.stop_all_btn = QPushButton("全部停止")
        self.stop_all_btn.setObjectName("danger")
        self.stop_all_btn.setFixedHeight(_BTN_H)
        # 复用同一 SVG，重新渲染一份图标
        _sr2 = _SR(stop_svg.encode())
        _img2 = _I(16, 16, _I.Format.Format_ARGB32)
        _img2.fill(0)
        _p2 = QPainter(_img2)
        _sr2.render(_p2)
        _p2.end()
        self.stop_all_btn.setIcon(QIcon(QPixmap.fromImage(_img2)))

        # ── 重新下载按钮（重下选中的任务） ──
        self.retry_sel_btn = QPushButton("重新下载")
        self.retry_sel_btn.setObjectName("secondary")
        self.retry_sel_btn.setFixedHeight(_BTN_H)
        self.retry_sel_btn.setToolTip("重新下载选中的队列任务")
        # 循环箭头 SVG 图标（深色，secondary 背景）
        retry_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24">'
            '<path fill="#37474F" d="M12,4V1L8,5L12,9V6A6,6 0 0,1 18,12A6,6 0 0,1 12,18'
            'A6,6 0 0,1 6,12H4A8,8 0 0,0 12,20A8,8 0 0,0 20,12A8,8 0 0,0 12,4Z"/>'
            '</svg>'
        )
        _sr_retry = _SR(retry_svg.encode())
        _img_retry = _I(16, 16, _I.Format.Format_ARGB32)
        _img_retry.fill(0)
        _p_retry = QPainter(_img_retry)
        _sr_retry.render(_p_retry)
        _p_retry.end()
        self.retry_sel_btn.setIcon(QIcon(QPixmap.fromImage(_img_retry)))

        # ── 重试失败按钮（重下所有失败任务） ──
        self.retry_fail_btn = QPushButton("重试失败")
        self.retry_fail_btn.setObjectName("secondary")
        self.retry_fail_btn.setFixedHeight(_BTN_H)
        self.retry_fail_btn.setToolTip("重新下载所有失败的任务")
        # 警告三角 + 循环箭头 SVG（深色）
        warn_retry_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24">'
            '<path fill="#E65100" d="M1,21H23L12,2L1,21M13,18H11V16H13V18M13,14H11V10H13V14Z"/>'
            '</svg>'
        )
        _sr_warn = _SR(warn_retry_svg.encode())
        _img_warn = _I(16, 16, _I.Format.Format_ARGB32)
        _img_warn.fill(0)
        _p_warn = QPainter(_img_warn)
        _sr_warn.render(_p_warn)
        _p_warn.end()
        self.retry_fail_btn.setIcon(QIcon(QPixmap.fromImage(_img_warn)))

        # ── 删除按钮（删除选中的队列任务） ──
        self.del_sel_btn = QPushButton("删除")
        self.del_sel_btn.setObjectName("danger")
        self.del_sel_btn.setFixedHeight(_BTN_H)
        self.del_sel_btn.setToolTip("删除选中的队列任务")
        # 垃圾桶 SVG 图标（白色，danger 背景）
        trash_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24">'
            '<path fill="#FFFFFF" d="M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16'
            'A2,2 0 0,0 18,19V7H6V19Z"/>'
            '</svg>'
        )
        _sr_trash = _SR(trash_svg.encode())
        _img_trash = _I(16, 16, _I.Format.Format_ARGB32)
        _img_trash.fill(0)
        _p_trash = QPainter(_img_trash)
        _sr_trash.render(_p_trash)
        _p_trash.end()
        self.del_sel_btn.setIcon(QIcon(QPixmap.fromImage(_img_trash)))

        # ── 清除已完成按钮 ──
        self.cl_done_btn = QPushButton("清除已完成")
        self.cl_done_btn.setObjectName("secondary")
        self.cl_done_btn.setFixedHeight(_BTN_H)

        btn_hl.addWidget(self.stop_btn)
        btn_hl.addWidget(self.stop_all_btn)
        btn_hl.addWidget(self.retry_sel_btn)
        btn_hl.addWidget(self.retry_fail_btn)
        btn_hl.addWidget(self.del_sel_btn)
        btn_hl.addWidget(self.cl_done_btn)
        btn_hl.addStretch()
        self.dl_status_lbl = QLabel("空闲")
        self.dl_status_lbl.setStyleSheet("color:#1565C0; background:transparent;")
        self.dl_status_lbl.setFixedHeight(_BTN_H)
        self.dl_status_lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        btn_hl.addWidget(self.dl_status_lbl)

        self.stop_btn.clicked.connect(self._stop_download)
        self.stop_all_btn.clicked.connect(self._stop_all_downloads)
        self.retry_sel_btn.clicked.connect(self._retry_selected_downloads)
        self.retry_fail_btn.clicked.connect(self._retry_failed_downloads)
        self.del_sel_btn.clicked.connect(self._delete_selected_rows)
        self.cl_done_btn.clicked.connect(self._clear_completed)

        self.dl_table = QTableWidget()
        self.dl_table.setColumnCount(len(DL_COLS))
        self.dl_table.setHorizontalHeaderLabels(DL_COLS)
        hdr = self.dl_table.horizontalHeader()
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.dl_table.setFixedHeight(170)
        self.dl_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.dl_table.setAlternatingRowColors(True)
        self.dl_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.dl_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        # 右键菜单：重新下载 / 删除
        self.dl_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dl_table.customContextMenuRequested.connect(self._dl_table_context_menu)

        vl.addLayout(btn_hl)
        vl.addWidget(self.dl_table)
        return box

    # ══════════════════════════════════════════════════════════════════════
    #  节点管理
    # ══════════════════════════════════════════════════════════════════════
    def _sync_query_panel_width(self):
        """查询条件面板宽度 = 工具栏「PACS 节点:」标签 + 下拉框 + 管理按钮 右边缘对齐。"""
        lbl_w = self.node_combo.pos().x()  # combo 左边缘 = 标签宽度 + spacing
        combo_w = self.node_combo.width()
        btn_w = self._manage_btn.width()
        # GroupBox 有 border(1) + padding(8) = 左右各 9px
        target = lbl_w + combo_w + btn_w + 10
        self._query_panel.setFixedWidth(max(target, 200))

    def _refresh_nodes(self):
        self._nodes = load_nodes()
        # 优先选择默认节点，其次保持当前选择
        default_id = get_default_node_id()
        cur_id = default_id or (self._current_node or {}).get("id")
        self.node_combo.blockSignals(True)
        self.node_combo.clear()
        sel = 0
        for i, n in enumerate(self._nodes):
            default_marker = "⭐ " if n.get("id") == default_id else ""
            self.node_combo.addItem(
                f"{default_marker}{n['name']}  [{n['ae_title']}]", n["id"])
            if n["id"] == cur_id:
                sel = i
        self.node_combo.setCurrentIndex(sel)
        self.node_combo.blockSignals(False)
        self._on_node_changed(sel)

    def _on_node_changed(self, idx: int):
        self._current_node = self._nodes[idx] if 0 <= idx < len(self._nodes) else None

    def _open_node_manager(self):
        dlg = NodeManagerDialog(parent=self)
        dlg.nodes_changed.connect(self._refresh_nodes)
        dlg.exec()

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(
            self, "选择保存目录", self._save_dir or str(Path.home()))
        if d:
            self._save_dir = d
            self.path_edit.setText(d)

    # ══════════════════════════════════════════════════════════════════════
    #  查询
    # ══════════════════════════════════════════════════════════════════════
    def _clear_query_form(self):
        for w in (self.q_pid, self.q_name, self.q_df,
                  self.q_dt, self.q_mod, self.q_acc, self.q_desc):
            w.clear()

    def _build_date_str(self) -> str:
        frm = self.q_df.text().strip().replace("-", "")
        to  = self.q_dt.text().strip().replace("-", "")
        if frm and to:
            return f"{frm}-{to}"
        return frm or to

    def _do_query(self):
        if not self._current_node:
            QMessageBox.warning(self, "提示", "请先选择 PACS 节点")
            return
        self.statusBar().showMessage("查询中…")
        self.result_tree.clear()
        self._study_items.clear()

        kwargs = dict(
            patient_id        = self.q_pid.text().strip(),
            patient_name      = self.q_name.text().strip(),
            study_date        = self._build_date_str(),
            modality          = self.q_mod.text().strip(),
            accession_number  = self.q_acc.text().strip(),
            study_description = self.q_desc.text().strip(),
        )
        worker = QueryWorker(self._current_node, kwargs)
        worker.signals.results.connect(self._on_query_done)
        worker.signals.error.connect(self._on_query_error)
        self._thread_pool.start(worker)

    def _on_query_done(self, results: list):
        self.result_tree.clear()
        self._study_items.clear()

        for row in results:
            item = QTreeWidgetItem()
            study_uid = row.get("StudyInstanceUID", "")
            item.setData(0, _KEY_TYPE, "STUDY")
            item.setData(0, _KEY_META, row)

            date = row.get("StudyDate", "")
            if len(date) == 8:
                date = f"{date[:4]}-{date[4:6]}-{date[6:]}"

            item.setText(0, row.get("PatientID", ""))
            item.setText(1, row.get("PatientName", ""))
            item.setText(2, date)
            item.setText(3, row.get("ModalitiesInStudy", ""))
            item.setText(4, row.get("StudyDescription", ""))
            item.setText(5, row.get("NumberOfStudyRelatedInstances", ""))
            item.setText(6, row.get("AccessionNumber", ""))
            item.setText(7, study_uid)

            # 未展开时加占位子节点
            if row.get("NumberOfStudyRelatedSeries", "0") not in ("0", ""):
                placeholder = QTreeWidgetItem(["  双击展开序列…"])
                placeholder.setData(0, _KEY_TYPE, "PLACEHOLDER")
                placeholder.setForeground(0, QBrush(QColor("#90A4AE")))
                item.addChild(placeholder)

            # 设置 Study 行背景色（浅蓝提示）
            for c in range(item.columnCount()):
                item.setBackground(c, QBrush(QColor("#EEF6FD")))
                item.setForeground(c, QBrush(QColor("#1565C0")))

            self.result_tree.addTopLevelItem(item)
            if study_uid:
                self._study_items[study_uid] = item

        n = self.result_tree.topLevelItemCount()
        self.result_count_lbl.setText(f"共 {n} 个 Study")
        self.statusBar().showMessage(f"查询完成，共 {n} 条")

    def _on_query_error(self, msg: str):
        self.statusBar().showMessage(f"查询失败: {msg}")
        QMessageBox.critical(self, "查询错误", msg)

    # ── 双击展开序列 ───────────────────────────────────────────────────────
    def _on_tree_double_click(self, item: QTreeWidgetItem, col: int):
        item_type = item.data(0, _KEY_TYPE)
        if item_type != "STUDY":
            return
        if not self._current_node:
            return

        # 已展开（子节点不是 PLACEHOLDER）则跳过
        if item.childCount() > 0:
            child0_type = item.child(0).data(0, _KEY_TYPE)
            if child0_type != "PLACEHOLDER":
                return  # 已经加载

        # 清除占位
        item.takeChildren()

        meta = item.data(0, _KEY_META) or {}
        study_uid = meta.get("StudyInstanceUID", "")
        if not study_uid:
            return

        self.statusBar().showMessage(f"正在加载序列…  Study={study_uid[:20]}…")

        worker = SeriesQueryWorker(self._current_node, study_uid, item)
        worker.signals.results.connect(
            lambda series, it=item: self._on_series_loaded(it, series))
        worker.signals.error.connect(
            lambda msg: self.statusBar().showMessage(f"序列查询失败: {msg}"))
        self._thread_pool.start(worker)

    def _on_series_loaded(self, study_item: QTreeWidgetItem, series: list):
        study_item.takeChildren()
        meta = study_item.data(0, _KEY_META) or {}

        for s in series:
            si = QTreeWidgetItem()
            si.setData(0, _KEY_TYPE, "SERIES")
            si.setData(0, _KEY_META, {**meta, **s})  # 合并 Study + Series 信息

            inst = s.get("NumberOfSeriesRelatedInstances", "")

            si.setText(0, "")
            si.setText(1, "")
            si.setText(2, s.get("SeriesDate", meta.get("StudyDate", "")))
            si.setText(3, s.get("Modality", ""))
            si.setText(4, s.get("SeriesDescription", ""))
            si.setText(5, inst)
            si.setText(6, "")
            si.setText(7, s.get("SeriesInstanceUID", ""))

            for c in range(si.columnCount()):
                si.setForeground(c, QBrush(QColor("#212121")))

            study_item.addChild(si)

        study_item.setExpanded(True)
        self.statusBar().showMessage(
            f"已加载 {len(series)} 个序列  Study={meta.get('StudyInstanceUID','')[:20]}…")

    # ── 右键菜单 ───────────────────────────────────────────────────────────
    def _tree_context_menu(self, pos):
        items = self.result_tree.selectedItems()
        if not items:
            return
        menu = QMenu(self)
        act_dl = menu.addAction("⬇ 下载选中")
        act_exp = menu.addAction("展开序列（双击）")
        act_dl.triggered.connect(self._download_selected)
        act_exp.triggered.connect(
            lambda: self._on_tree_double_click(items[0], 0)
            if len(items) == 1 else None
        )
        menu.exec(self.result_tree.viewport().mapToGlobal(pos))

    # ══════════════════════════════════════════════════════════════════════
    #  导入 / 导出
    # ══════════════════════════════════════════════════════════════════════
    def _import_list(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入任务列表", str(Path.home()),
            "任务文件 (*.csv *.json *.xlsx);;CSV (*.csv);;JSON (*.json);;Excel (*.xlsx)")
        if not path:
            return

        if not self._current_node:
            QMessageBox.warning(self, "提示", "请先选择目标 PACS 节点")
            return

        try:
            tasks = import_tasks(path)
        except Exception as exc:
            QMessageBox.critical(self, "导入失败", str(exc))
            return

        if not tasks:
            QMessageBox.information(self, "提示", "文件中没有有效任务")
            return

        # 如果有任务缺少 study_instance_uid 但有 accession_number，需要查询 PACS
        needs_query = [
            t for t in tasks
            if not t.get("study_instance_uid") and (t.get("accession_number") or t.get("patient_id"))
        ]
        has_uid = [t for t in tasks if t.get("study_instance_uid")]

        if needs_query:
            self.statusBar().showMessage(f"正在查询 PACS 解析检查号… ({len(needs_query)} 条)")
            QApplication.processEvents()

            resolved, failed = resolve_tasks_by_accession(
                needs_query, self._current_node,
                progress_cb=lambda c, t, m: self.statusBar().showMessage(f"查询中 {c}/{t}: {m}"),
            )
            all_tasks = has_uid + resolved

            if failed:
                failed_accs = ", ".join(
                    f.get("accession_number", "") or f.get("patient_id", "?") for f in failed
                )
                QMessageBox.warning(
                    self, "部分任务查询失败",
                    f"共 {len(needs_query)} 条需要查询，成功 {len(resolved)} 条，"
                    f"失败 {len(failed)} 条。\n\n"
                    f"失败项：{failed_accs}\n\n"
                    f"将下载已成功的 {len(all_tasks)} 条任务。"
                )
        else:
            all_tasks = has_uid

        if not all_tasks:
            QMessageBox.information(self, "提示", "没有可下载的任务")
            return

        # 确认对话框
        ret = QMessageBox.question(
            self, "确认导入",
            f"共 {len(all_tasks)} 条任务，将加入下载队列并立即下载。\n"
            f"保存路径：{self._save_dir}\n\n继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        if not self._validate_download():
            return

        added = 0
        for task in all_tasks:
            study_uid  = task.get("study_instance_uid", "")
            series_uid = task.get("series_instance_uid", "")
            level      = task.get("level", "STUDY").upper()
            meta = {
                "PatientID":         task.get("patient_id", ""),
                "PatientName":       task.get("patient_name", ""),
                "StudyDate":         task.get("study_date", ""),
                "StudyDescription":  task.get("study_description", ""),
                "AccessionNumber":   task.get("accession_number", ""),
                "StudyInstanceUID":  study_uid,
                "SeriesInstanceUID": series_uid,
                "NumberOfStudyRelatedInstances": "",
            }
            if not study_uid:
                continue
            self._add_dl_row(meta, level=level, series_uid=series_uid)
            added += 1

        self.statusBar().showMessage(f"导入完成，添加 {added} 条任务")
        self._dispatch_downloads()

    def _export_list(self):
        """导出检查号模板 CSV 文件（A1=patient，下方供填写检查号）。"""
        path, _ = QFileDialog.getSaveFileName(
            self, "导出检查号模板", str(Path.home() / "patient.csv"),
            "CSV (*.csv)")
        if not path:
            return

        import csv
        from pathlib import Path as _P
        _P(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["patient"])
        QMessageBox.information(self, "导出成功", f"已导出检查号模板到：\n{path}\n\n请在 patient 列下方填写检查号后导入。")

    # ══════════════════════════════════════════════════════════════════════
    #  下载队列
    # ══════════════════════════════════════════════════════════════════════
    def _validate_download(self) -> bool:
        if not self._current_node:
            QMessageBox.warning(self, "提示", "请先选择 PACS 节点")
            return False
        if not self._save_dir:
            QMessageBox.warning(self, "提示", "请设置保存路径")
            return False
        Path(self._save_dir).mkdir(parents=True, exist_ok=True)
        return True

    def _download_selected(self):
        if not self._validate_download():
            return
        items = self.result_tree.selectedItems()
        if not items:
            QMessageBox.information(self, "提示", "请先在查询结果中选择要下载的 Study 或 Series")
            return

        for item in items:
            itype = item.data(0, _KEY_TYPE)
            meta  = item.data(0, _KEY_META) or {}
            if itype == "PLACEHOLDER":
                continue
            if itype == "STUDY":
                study_uid = meta.get("StudyInstanceUID", "")
                if study_uid:
                    self._add_dl_row(meta, level="STUDY")
            elif itype == "SERIES":
                study_uid  = meta.get("StudyInstanceUID", "")
                series_uid = meta.get("SeriesInstanceUID", "")
                if study_uid and series_uid:
                    self._add_dl_row(meta, level="SERIES", series_uid=series_uid)

        self._dispatch_downloads()

    def _download_all(self):
        if not self._validate_download():
            return
        n = self.result_tree.topLevelItemCount()
        if n == 0:
            QMessageBox.information(self, "提示", "查询结果为空")
            return
        for i in range(n):
            item = self.result_tree.topLevelItem(i)
            meta = item.data(0, _KEY_META) or {}
            uid  = meta.get("StudyInstanceUID", "")
            if uid:
                self._add_dl_row(meta, level="STUDY")
        self._dispatch_downloads()

    def _add_dl_row(self, meta: Dict[str, Any],
                    level: str = "STUDY", series_uid: str = ""):
        row_idx = self.dl_table.rowCount()
        self.dl_table.insertRow(row_idx)

        def _it(txt: str, align=Qt.AlignmentFlag.AlignCenter) -> QTableWidgetItem:
            it = QTableWidgetItem(str(txt))
            it.setTextAlignment(align)
            it.setForeground(QBrush(QColor("#212121")))
            return it

        type_txt = "序列" if level == "SERIES" else "Study"
        desc_txt = meta.get("SeriesDescription") or meta.get("StudyDescription", "")

        self.dl_table.setItem(row_idx, 0, _it(meta.get("PatientID", "")))
        self.dl_table.setItem(row_idx, 1, _it(meta.get("StudyDate", "")))
        self.dl_table.setItem(row_idx, 2, _it(type_txt))
        self.dl_table.setItem(row_idx, 3, _it(desc_txt,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
        self.dl_table.setItem(row_idx, 4, _it(
            meta.get("NumberOfSeriesRelatedInstances")
            or meta.get("NumberOfStudyRelatedInstances", "")
        ))

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(True)
        bar.setFormat("等待")
        self.dl_table.setCellWidget(row_idx, 5, bar)
        self.dl_table.setItem(row_idx, 6, _it(_S_WAIT))

        entry = {
            "meta":       {**meta, "SeriesInstanceUID": series_uid},
            "row_idx":    row_idx,
            "bar":        bar,
            "status":     _S_WAIT,
            "level":      level,
            "series_uid": series_uid,
        }
        self._dl_rows.append(entry)

    def _dispatch_downloads(self):
        for entry in self._dl_rows:
            if entry["status"] == _S_WAIT:
                self._start_download(entry)

    def _start_download(self, entry: Dict):
        meta       = entry["meta"]
        study_uid  = meta.get("StudyInstanceUID", "")
        series_uid = entry.get("series_uid", "")
        if not study_uid:
            return

        entry["status"] = _S_RUN
        ri = entry["row_idx"]
        self.dl_table.item(ri, 6).setText(_S_RUN)
        self._active_dl += 1
        self._update_dl_status()

        mode = (self._current_node or {}).get("retrieve", "AUTO")
        worker = DownloadWorker(
            row_id    = ri,
            node      = self._current_node,
            study_uid = study_uid,
            save_dir  = self._save_dir,
            mode      = mode,
            series_uid= series_uid,
        )
        self._current_worker = worker
        worker.signals.progress.connect(
            lambda t, r, p, _ri=ri: self._on_dl_progress(_ri, t, r, p))
        worker.signals.finished.connect(
            lambda t, r, e, _ri=ri: self._on_dl_finished(_ri, t, r, e))
        worker.signals.error.connect(
            lambda msg, _ri=ri: self._on_dl_error(_ri, msg))
        self._thread_pool.start(worker)

    def _on_dl_progress(self, ri: int, total: int, received: int, _: str):
        entry = next((e for e in self._dl_rows if e["row_idx"] == ri), None)
        if not entry:
            return
        bar: QProgressBar = entry["bar"]
        if total > 0:
            pct = min(int(received / total * 100), 100)
            bar.setRange(0, 100)
            bar.setValue(pct)
            bar.setFormat(f"{received}/{total}  {pct}%")
        else:
            bar.setRange(0, 0)
            bar.setFormat(f"已收 {received}")

    def _on_dl_finished(self, ri: int, total: int, received: int, errors: list):
        entry = next((e for e in self._dl_rows if e["row_idx"] == ri), None)
        if not entry:
            return
        # 判断是否为用户停止
        is_stopped = any("用户取消" in str(e) for e in errors) if errors else False
        if is_stopped:
            entry["status"] = _S_STOP
        else:
            entry["status"] = _S_DONE if not errors else _S_FAIL
        self._current_worker = None
        txt = f"完成 {received}" + (f"/{total}" if total else "")
        if is_stopped:
            txt = f"已停止 ({received})"
        elif errors:
            txt = f"失败({len(errors)})"
        self.dl_table.item(ri, 6).setText(txt)
        bar: QProgressBar = entry["bar"]
        if is_stopped:
            bar.setRange(0, 100)
            bar.setValue(received / total * 100 if total > 0 else 0)
            bar.setFormat(f"⏹ 已停止 {received}/{total}" if total else "⏹ 已停止")
        else:
            bar.setRange(0, 100)
            bar.setValue(100 if not errors else 0)
            bar.setFormat("✓ 100%" if not errors else "✗ 失败")
        self._active_dl = max(0, self._active_dl - 1)
        self._update_dl_status()

    def _on_dl_error(self, ri: int, msg: str):
        self._on_dl_finished(ri, 0, 0, [msg])

    def _update_dl_status(self):
        self.dl_status_lbl.setText(
            f"进行中: {self._active_dl} 个" if self._active_dl else "空闲")

    def _stop_download(self):
        """停止当前正在进行的下载任务。"""
        if self._current_worker and not self._current_worker.is_cancelled:
            self._current_worker.cancel()
            self.statusBar().showMessage("正在停止下载…")

        # 将所有等待中的任务标记为已停止
        for entry in self._dl_rows:
            if entry["status"] == _S_WAIT:
                entry["status"] = _S_STOP
                ri = entry["row_idx"]
                self.dl_table.item(ri, 6).setText(_S_STOP)
                bar: QProgressBar = entry["bar"]
                bar.setRange(0, 100)
                bar.setValue(0)
                bar.setFormat("⏹ 已停止")

    def _stop_all_downloads(self):
        """停止当前下载及所有等待中的任务。"""
        # 停止当前正在下载的任务
        if self._current_worker and not self._current_worker.is_cancelled:
            self._current_worker.cancel()

        # 将所有非完成状态的任务标记为已停止
        for entry in self._dl_rows:
            if entry["status"] in (_S_WAIT, _S_RUN):
                if entry["status"] == _S_WAIT:
                    entry["status"] = _S_STOP
                    ri = entry["row_idx"]
                    self.dl_table.item(ri, 6).setText(_S_STOP)
                    bar: QProgressBar = entry["bar"]
                    bar.setRange(0, 100)
                    bar.setValue(0)
                    bar.setFormat("⏹ 已停止")
        self.statusBar().showMessage("已停止所有下载任务")

    def _clear_completed(self):
        done = [e for e in self._dl_rows
                if e["status"] in (_S_DONE, _S_FAIL, _S_STOP)]
        for e in sorted(done, key=lambda x: x["row_idx"], reverse=True):
            self.dl_table.removeRow(e["row_idx"])
        self._dl_rows = [e for e in self._dl_rows if e not in done]
        # 重新编号
        for i, e in enumerate(self._dl_rows):
            e["row_idx"] = i

    # ── 下载表格右键菜单 ─────────────────────────────────────────────────
    def _dl_table_context_menu(self, pos):
        rows = set(idx.row() for idx in self.dl_table.selectedItems())
        if not rows:
            return

        menu = QMenu(self)

        # 检查选中行中是否有可重试的任务
        has_retryable = False
        has_running = False
        for ri in rows:
            entry = next((e for e in self._dl_rows if e["row_idx"] == ri), None)
            if not entry:
                continue
            if entry["status"] in (_S_DONE, _S_FAIL, _S_WAIT, _S_STOP):
                has_retryable = True
            if entry["status"] == _S_RUN:
                has_running = True

        if has_retryable:
            act_redl = menu.addAction("🔄 重新下载")
            act_redl.triggered.connect(self._retry_selected_downloads)

        act_del = menu.addAction("🗑 删除")
        act_del.triggered.connect(self._delete_selected_rows)

        menu.addSeparator()

        # 重试所有失败任务
        failed_count = sum(1 for e in self._dl_rows if e["status"] == _S_FAIL)
        if failed_count > 0:
            act_retry_fail = menu.addAction(f"⚠ 重试所有失败 ({failed_count})")
            act_retry_fail.triggered.connect(self._retry_failed_downloads)

        menu.exec(self.dl_table.viewport().mapToGlobal(pos))

    def _retry_download(self, row_idx: int):
        """重新下载指定行的任务。"""
        entry = next((e for e in self._dl_rows if e["row_idx"] == row_idx), None)
        if not entry:
            return
        if not self._validate_download():
            return

        # 重置状态
        entry["status"] = _S_WAIT
        bar: QProgressBar = entry["bar"]
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setFormat("等待")
        self.dl_table.item(row_idx, 6).setText(_S_WAIT)

        self._start_download(entry)

    def _delete_dl_row(self, row_idx: int):
        """删除指定行的下载记录。"""
        entry = next((e for e in self._dl_rows if e["row_idx"] == row_idx), None)
        if not entry:
            return

        # 如果正在下载中，先停止再删除
        if entry["status"] == _S_RUN:
            if self._current_worker and not self._current_worker.is_cancelled:
                self._current_worker.cancel()
            entry["status"] = _S_STOP

        self.dl_table.removeRow(row_idx)
        self._dl_rows = [e for e in self._dl_rows if e is not entry]
        # 重新编号
        for i, e in enumerate(self._dl_rows):
            e["row_idx"] = i

    # ── 重新下载选中的队列任务 ────────────────────────────────────────────
    def _retry_selected_downloads(self):
        """重新下载下载表格中选中的行。"""
        if not self._validate_download():
            return
        rows = set(idx.row() for idx in self.dl_table.selectedItems())
        if not rows:
            QMessageBox.information(self, "提示", "请先在下载队列中选择要重新下载的任务")
            return

        retried = 0
        for ri in sorted(rows):
            entry = next((e for e in self._dl_rows if e["row_idx"] == ri), None)
            if not entry:
                continue
            # 仅允许重试非进行中的任务
            if entry["status"] == _S_RUN:
                continue
            # 重置状态
            entry["status"] = _S_WAIT
            bar: QProgressBar = entry["bar"]
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setFormat("等待")
            self.dl_table.item(ri, 6).setText(_S_WAIT)
            retried += 1

        if retried > 0:
            self._dispatch_downloads()
            self.statusBar().showMessage(f"已重新排队 {retried} 个任务")
        else:
            QMessageBox.information(self, "提示", "选中的任务正在下载中，无法重新下载")

    # ── 重试所有失败的任务 ────────────────────────────────────────────────
    def _retry_failed_downloads(self):
        """重新下载所有失败的任务。"""
        if not self._validate_download():
            return
        failed = [e for e in self._dl_rows if e["status"] == _S_FAIL]
        if not failed:
            QMessageBox.information(self, "提示", "没有失败的任务需要重试")
            return

        for entry in failed:
            entry["status"] = _S_WAIT
            ri = entry["row_idx"]
            bar: QProgressBar = entry["bar"]
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setFormat("等待")
            self.dl_table.item(ri, 6).setText(_S_WAIT)

        self._dispatch_downloads()
        self.statusBar().showMessage(f"已重新排队 {len(failed)} 个失败任务")

    # ── 删除选中的队列任务 ────────────────────────────────────────────────
    def _delete_selected_rows(self):
        """删除下载表格中选中的行。"""
        rows = set(idx.row() for idx in self.dl_table.selectedItems())
        if not rows:
            QMessageBox.information(self, "提示", "请先在下载队列中选择要删除的任务")
            return

        # 找出要删除的 entry
        to_delete = []
        has_running = False
        for ri in sorted(rows):
            entry = next((e for e in self._dl_rows if e["row_idx"] == ri), None)
            if not entry:
                continue
            if entry["status"] == _S_RUN:
                has_running = True
            to_delete.append(entry)

        if not to_delete:
            return

        # 确认删除
        msg = f"确定删除选中的 {len(to_delete)} 个任务？"
        if has_running:
            msg += "\n（正在下载的任务将先停止再删除）"
        ret = QMessageBox.question(
            self, "确认删除", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        # 停止正在下载的任务
        if has_running and self._current_worker and not self._current_worker.is_cancelled:
            self._current_worker.cancel()

        # 从后往前删除行（避免索引变化）
        for entry in sorted(to_delete, key=lambda x: x["row_idx"], reverse=True):
            self.dl_table.removeRow(entry["row_idx"])
        self._dl_rows = [e for e in self._dl_rows if e not in to_delete]
        # 重新编号
        for i, e in enumerate(self._dl_rows):
            e["row_idx"] = i

        self.statusBar().showMessage(f"已删除 {len(to_delete)} 个任务")
