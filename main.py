"""
main.py
=======
DICOM PACS 批量下载工具 — 程序入口。
v1.1 - 修复全局样式白色字体问题，统一颜色配置
"""

import sys
import os
import logging

_BASE = os.path.dirname(os.path.abspath(__file__))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QPalette, QColor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

__version__ = "1.7.0"

# ── 全局调色板（确保所有控件文字可见）─────────────────────────────────────
APP_STYLESHEET = """
/* ===== 全局基础 ===== */
* {
    color: #212121;
    font-family: "Microsoft YaHei UI", "PingFang SC", "Segoe UI", sans-serif;
    font-size: 10pt;
}

QMainWindow, QDialog {
    background-color: #F0F2F5;
}

QWidget {
    background-color: #F0F2F5;
    color: #212121;
}

/* ===== GroupBox ===== */
QGroupBox {
    background-color: #FFFFFF;
    font-weight: bold;
    font-size: 10pt;
    color: #1565C0;
    border: 1px solid #CFD8DC;
    border-radius: 6px;
    margin-top: 10px;
    padding: 8px 4px 4px 4px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    top: -1px;
    padding: 0 6px;
    background-color: #FFFFFF;
    color: #1565C0;
}

/* ===== 标签 ===== */
QLabel {
    color: #212121;
    background-color: transparent;
}

/* ===== 输入框 ===== */
QLineEdit {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    border-radius: 4px;
    padding: 4px 8px;
    selection-background-color: #1976D2;
    selection-color: #FFFFFF;
}
QLineEdit:focus {
    border: 2px solid #1976D2;
    padding: 3px 7px;
}
QLineEdit:disabled {
    background-color: #ECEFF1;
    color: #90A4AE;
    border-color: #CFD8DC;
}
QLineEdit::placeholder {
    color: #90A4AE;
}

/* ===== 下拉框 ===== */
QComboBox {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    border-radius: 4px;
    padding: 4px 8px;
    min-height: 26px;
}
QComboBox:focus {
    border: 2px solid #1976D2;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox::down-arrow {
    width: 10px;
    height: 10px;
}
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    selection-background-color: #BBDEFB;
    selection-color: #0D47A1;
    outline: none;
}

/* ===== SpinBox ===== */
QSpinBox {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    border-radius: 4px;
    padding: 4px 6px;
}
QSpinBox:focus {
    border: 2px solid #1976D2;
}

/* ===== 按钮 ===== */
QPushButton {
    background-color: #1976D2;
    color: #FFFFFF;
    border: none;
    border-radius: 4px;
    padding: 5px 14px;
    min-height: 28px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #1565C0;
}
QPushButton:pressed {
    background-color: #0D47A1;
}
QPushButton:disabled {
    background-color: #CFD8DC;
    color: #90A4AE;
}
QPushButton#secondary {
    background-color: #ECEFF1;
    color: #37474F;
    border: 1px solid #CFD8DC;
}
QPushButton#secondary:hover {
    background-color: #E0E7EA;
}
QPushButton#danger {
    background-color: #E53935;
    color: #FFFFFF;
}
QPushButton#danger:hover {
    background-color: #C62828;
}

/* ===== 表格 ===== */
QTableView, QTableWidget {
    background-color: #FFFFFF;
    color: #212121;
    gridline-color: #E0E0E0;
    border: 1px solid #CFD8DC;
    border-radius: 4px;
    alternate-background-color: #F5F7FA;
    selection-background-color: #BBDEFB;
    selection-color: #0D47A1;
}
QTableView::item, QTableWidget::item {
    color: #212121;
    padding: 2px 4px;
}
QTableView::item:selected, QTableWidget::item:selected {
    background-color: #BBDEFB;
    color: #0D47A1;
}
QHeaderView::section {
    background-color: #E3F2FD;
    color: #1565C0;
    font-weight: bold;
    padding: 5px 4px;
    border: none;
    border-right: 1px solid #CFD8DC;
    border-bottom: 1px solid #CFD8DC;
}
QHeaderView::section:checked {
    background-color: #BBDEFB;
}

/* ===== TreeWidget ===== */
QTreeWidget {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #CFD8DC;
    border-radius: 4px;
    alternate-background-color: #F5F7FA;
}
QTreeWidget::item {
    color: #212121;
    min-height: 24px;
    padding: 1px 2px;
}
QTreeWidget::item:selected {
    background-color: #BBDEFB;
    color: #0D47A1;
}
QTreeWidget::item:hover {
    background-color: #E3F2FD;
}
QTreeWidget::branch:has-children:closed {
    border-image: none;
}

/* ===== 滚动条 ===== */
QScrollBar:vertical {
    background: #F0F2F5;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #90A4AE;
    border-radius: 5px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: #607D8B;
}
QScrollBar:horizontal {
    background: #F0F2F5;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #90A4AE;
    border-radius: 5px;
    min-width: 30px;
}

/* ===== 进度条 ===== */
QProgressBar {
    background-color: #E0E0E0;
    color: #212121;
    border: none;
    border-radius: 4px;
    text-align: center;
    min-height: 18px;
}
QProgressBar::chunk {
    background-color: #42A5F5;
    border-radius: 4px;
}

/* ===== 状态栏 ===== */
QStatusBar {
    background-color: #E3F2FD;
    color: #1565C0;
    border-top: 1px solid #CFD8DC;
}

/* ===== 对话框 ===== */
QDialog {
    background-color: #FFFFFF;
}
QDialog QLabel {
    color: #212121;
    background-color: transparent;
}
QDialog QLineEdit {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    border-radius: 4px;
    padding: 4px 8px;
}
QDialog QSpinBox {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    border-radius: 4px;
    padding: 4px 6px;
}
QDialog QComboBox {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #90A4AE;
    border-radius: 4px;
    padding: 4px 8px;
}
QDialog QCheckBox {
    color: #212121;
    background-color: transparent;
}
QDialog QPushButton {
    background-color: #1976D2;
    color: #FFFFFF;
    border: none;
    border-radius: 4px;
    padding: 5px 14px;
    min-height: 28px;
    font-weight: 500;
}
QDialog QPushButton:hover {
    background-color: #1565C0;
}
QDialog QPushButton:pressed {
    background-color: #0D47A1;
}
QDialog QPushButton:disabled {
    background-color: #CFD8DC;
    color: #90A4AE;
}
QDialog QListWidget {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #CFD8DC;
    border-radius: 4px;
}
QDialog QListWidget::item {
    color: #212121;
    padding: 4px 8px;
}
QDialog QListWidget::item:selected {
    background-color: #BBDEFB;
    color: #0D47A1;
}
QDialogButtonBox QPushButton {
    background-color: #1976D2;
    color: #FFFFFF;
    border: none;
    border-radius: 4px;
    padding: 6px 20px;
    min-height: 28px;
    min-width: 80px;
    font-weight: 500;
}
QDialogButtonBox QPushButton:hover {
    background-color: #1565C0;
}
QDialog QGroupBox {
    background-color: #F5F7FA;
}

/* ===== 列表 ===== */
QListWidget {
    background-color: #FFFFFF;
    color: #212121;
    border: 1px solid #CFD8DC;
    border-radius: 4px;
}
QListWidget::item {
    color: #212121;
    padding: 4px 8px;
    min-height: 24px;
}
QListWidget::item:selected {
    background-color: #BBDEFB;
    color: #0D47A1;
}
QListWidget::item:hover {
    background-color: #E3F2FD;
}

/* ===== 工具提示 ===== */
QToolTip {
    background-color: #37474F;
    color: #FFFFFF;
    border: none;
    padding: 4px 8px;
    border-radius: 4px;
}

/* ===== 分隔器 ===== */
QSplitter::handle {
    background-color: transparent;
    width: 1px;
    height: 1px;
}

/* ===== 消息框 ===== */
QMessageBox {
    background-color: #FFFFFF;
}
QMessageBox QLabel {
    color: #212121;
    background-color: transparent;
}
QMessageBox QPushButton {
    background-color: #1976D2;
    color: #FFFFFF;
    border: none;
    border-radius: 4px;
    padding: 6px 20px;
    min-height: 28px;
    min-width: 80px;
    font-weight: 500;
}
QMessageBox QPushButton:hover {
    background-color: #1565C0;
}
QMessageBox QPushButton:pressed {
    background-color: #0D47A1;
}
QMessageBox QPushButton:disabled {
    background-color: #CFD8DC;
    color: #90A4AE;
}
"""


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("DICOM PACS 批量下载工具")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("医学影像科")

    # 强制使用 Fusion 风格，避免系统主题覆盖颜色
    app.setStyle("Fusion")

    # 设置基础调色板（确保 Fusion 默认颜色正确）
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window,          QColor("#F0F2F5"))
    palette.setColor(QPalette.ColorRole.WindowText,      QColor("#212121"))
    palette.setColor(QPalette.ColorRole.Base,            QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.AlternateBase,   QColor("#F5F7FA"))
    palette.setColor(QPalette.ColorRole.Text,            QColor("#212121"))
    palette.setColor(QPalette.ColorRole.Button,          QColor("#1976D2"))
    palette.setColor(QPalette.ColorRole.ButtonText,      QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.Highlight,       QColor("#1976D2"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#90A4AE"))
    app.setPalette(palette)

    app.setStyleSheet(APP_STYLESHEET)

    try:
        from ui.main_window import MainWindow
        win = MainWindow()
        win.show()
    except ImportError as exc:
        QMessageBox.critical(
            None, "启动失败",
            f"缺少依赖库，请先安装：\n\n{exc}\n\n"
            "运行命令：pip install pydicom pynetdicom PyQt6"
        )
        return 1

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
