"""
node_manager.py
===============
PACS 节点管理对话框。
功能：
  - 列出所有已保存节点
  - 新建 / 编辑节点（名称、AE Title、Host、Port、协议、本机 AE、本机端口）
  - 删除节点
  - C-ECHO 连通性测试
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QComboBox, QVBoxLayout, QWidget,
    QCheckBox,
)

from core.node_store import (
    load_nodes, save_nodes, add_node, delete_node, update_node,
    get_default_node_id, set_default_node_id,
)
from core.dicom_query import echo_node


# ── C-ECHO 工作线程 ───────────────────────────────────────────────────────
class EchoWorker(QThread):
    finished = pyqtSignal(bool, str)

    def __init__(self, node: Dict, parent=None):
        super().__init__(parent)
        self._node = node

    def run(self):
        try:
            ok = echo_node(self._node)
            self.finished.emit(ok, "" if ok else "C-ECHO 无响应")
        except Exception as exc:
            self.finished.emit(False, str(exc))


# ── 单节点编辑对话框 ──────────────────────────────────────────────────────
class NodeEditDialog(QDialog):
    def __init__(self, node: Optional[Dict] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑节点" if node else "添加节点")
        self.setMinimumWidth(400)
        self._init = node or {}
        self._build_ui()
        if node:
            self._fill(node)

    def _build_ui(self):
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.ae_edit = QLineEdit()
        self.host_edit = QLineEdit()
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(104)

        self.retrieve_combo = QComboBox()
        self.retrieve_combo.addItems(["AUTO", "C-MOVE", "C-GET"])

        self.local_ae_edit = QLineEdit()
        self.local_ae_edit.setText("DICOM_DL")
        self.local_port_spin = QSpinBox()
        self.local_port_spin.setRange(0, 65535)
        self.local_port_spin.setValue(0)
        self.local_port_spin.setToolTip("0 = 自动分配")

        self.move_dest_edit = QLineEdit()
        self.move_dest_edit.setToolTip(
            "C-MOVE 模式下，PACS 已注册的本机 SCP AE Title。\n"
            "留空则使用本机 AE Title。"
        )

        self.patient_root_chk = QCheckBox("使用 PatientRoot 查询/检索")
        self.patient_root_chk.setToolTip(
            "默认使用 StudyRoot。某些 PACS 需要 PatientRoot 模式。"
        )

        form.addRow("节点名称 *", self.name_edit)
        form.addRow("远端 AE Title *", self.ae_edit)
        form.addRow("主机 / IP *", self.host_edit)
        form.addRow("端口 *", self.port_spin)
        form.addRow("检索方式", self.retrieve_combo)
        form.addRow("本机 AE Title", self.local_ae_edit)
        form.addRow("本机监听端口", self.local_port_spin)
        form.addRow("Move Destination", self.move_dest_edit)
        form.addRow("", self.patient_root_chk)

        layout.addLayout(form)

        # 测试连接
        test_row = QHBoxLayout()
        self.test_btn = QPushButton("测试连接 (C-ECHO)")
        self.test_result = QLabel("")
        test_row.addWidget(self.test_btn)
        test_row.addWidget(self.test_result)
        test_row.addStretch()
        layout.addLayout(test_row)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        self.test_btn.clicked.connect(self._do_echo)
        self._echo_worker: Optional[EchoWorker] = None

    def _fill(self, node: Dict):
        self.name_edit.setText(node.get("name", ""))
        self.ae_edit.setText(node.get("ae_title", ""))
        self.host_edit.setText(node.get("host", ""))
        self.port_spin.setValue(node.get("port", 104))
        idx = self.retrieve_combo.findText(node.get("retrieve", "AUTO"))
        if idx >= 0:
            self.retrieve_combo.setCurrentIndex(idx)
        self.local_ae_edit.setText(node.get("local_ae", "DICOM_DL"))
        self.local_port_spin.setValue(node.get("local_port", 0))
        self.move_dest_edit.setText(node.get("move_destination", ""))
        self.patient_root_chk.setChecked(node.get("use_patient_root", False))

    def get_data(self) -> Dict[str, Any]:
        return {
            "name":        self.name_edit.text().strip(),
            "ae_title":    self.ae_edit.text().strip().upper(),
            "host":        self.host_edit.text().strip(),
            "port":        self.port_spin.value(),
            "retrieve":    self.retrieve_combo.currentText(),
            "local_ae":    self.local_ae_edit.text().strip().upper() or "DICOM_DL",
            "local_port":  self.local_port_spin.value(),
            "move_destination": self.move_dest_edit.text().strip().upper(),
            "use_patient_root": self.patient_root_chk.isChecked(),
        }

    def accept(self):
        d = self.get_data()
        if not d["name"]:
            QMessageBox.warning(self, "验证", "请填写节点名称")
            return
        if not d["ae_title"]:
            QMessageBox.warning(self, "验证", "请填写远端 AE Title")
            return
        if not d["host"]:
            QMessageBox.warning(self, "验证", "请填写主机 / IP")
            return
        super().accept()

    def _do_echo(self):
        d = self.get_data()
        if not d["host"] or not d["ae_title"]:
            self.test_result.setText("⚠ 请先填写主机和 AE Title")
            return
        self.test_btn.setEnabled(False)
        self.test_result.setText("测试中…")
        self._echo_worker = EchoWorker(d, parent=self)
        self._echo_worker.finished.connect(self._on_echo_done)
        self._echo_worker.start()

    def _on_echo_done(self, ok: bool, msg: str):
        self.test_btn.setEnabled(True)
        if ok:
            self.test_result.setText("✅ 连接成功")
            self.test_result.setStyleSheet("color: green;")
        else:
            self.test_result.setText(f"❌ {msg or '连接失败'}")
            self.test_result.setStyleSheet("color: red;")


# ── 节点管理主对话框 ──────────────────────────────────────────────────────
class NodeManagerDialog(QDialog):
    nodes_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("管理 PACS 节点")
        self.setMinimumSize(520, 380)
        self._build_ui()
        self._refresh_list()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(
            QListWidget.SelectionMode.SingleSelection)
        layout.addWidget(self.list_widget)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("➕ 添加")
        self.edit_btn = QPushButton("✏️ 编辑")
        self.del_btn = QPushButton("🗑️ 删除")
        self.default_btn = QPushButton("⭐ 设为默认")
        self.echo_btn = QPushButton("📡 测试连接")
        for b in (self.add_btn, self.edit_btn, self.del_btn,
                  self.default_btn, self.echo_btn):
            btn_row.addWidget(b)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        close_btn = QPushButton("关闭")
        layout.addWidget(close_btn)

        self.add_btn.clicked.connect(self._add_node)
        self.edit_btn.clicked.connect(self._edit_node)
        self.del_btn.clicked.connect(self._del_node)
        self.default_btn.clicked.connect(self._set_default)
        self.echo_btn.clicked.connect(self._echo_node)
        close_btn.clicked.connect(self.accept)

        self._echo_worker: Optional[EchoWorker] = None

    def _refresh_list(self):
        self.list_widget.clear()
        default_id = get_default_node_id()
        for n in load_nodes():
            prefix = "⭐ " if n.get("id") == default_id else "    "
            item = QListWidgetItem(
                f"{prefix}[{n.get('retrieve','AUTO')}]  {n['name']}  "
                f"—  {n['ae_title']}@{n['host']}:{n['port']}"
            )
            item.setData(Qt.ItemDataRole.UserRole, n)
            self.list_widget.addItem(item)

    def _selected_node(self) -> Optional[Dict]:
        items = self.list_widget.selectedItems()
        if items:
            return items[0].data(Qt.ItemDataRole.UserRole)
        return None

    def _add_node(self):
        dlg = NodeEditDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            d = dlg.get_data()
            add_node(**d)
            self._refresh_list()
            self.nodes_changed.emit()

    def _edit_node(self):
        node = self._selected_node()
        if not node:
            QMessageBox.information(self, "提示", "请先选择一个节点")
            return
        dlg = NodeEditDialog(node=node, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            d = dlg.get_data()
            update_node(node["id"], **d)
            self._refresh_list()
            self.nodes_changed.emit()

    def _del_node(self):
        node = self._selected_node()
        if not node:
            QMessageBox.information(self, "提示", "请先选择一个节点")
            return
        ret = QMessageBox.question(
            self, "确认删除",
            f"确定要删除节点 [{node['name']}] 吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret == QMessageBox.StandardButton.Yes:
            # 如果删除的是默认节点，清除默认
            if get_default_node_id() == node["id"]:
                set_default_node_id(None)
            delete_node(node["id"])
            self._refresh_list()
            self.nodes_changed.emit()

    def _set_default(self):
        node = self._selected_node()
        if not node:
            QMessageBox.information(self, "提示", "请先选择一个节点")
            return
        # 如果已经是默认，则取消默认
        if get_default_node_id() == node["id"]:
            set_default_node_id(None)
            self.default_btn.setText("⭐ 设为默认")
        else:
            set_default_node_id(node["id"])
            self.default_btn.setText("⭐ 取消默认")
        self._refresh_list()
        self.nodes_changed.emit()

    def _echo_node(self):
        node = self._selected_node()
        if not node:
            QMessageBox.information(self, "提示", "请先选择一个节点")
            return
        self.echo_btn.setEnabled(False)
        self.echo_btn.setText("测试中…")
        self._echo_worker = EchoWorker(node, parent=self)
        self._echo_worker.finished.connect(self._on_echo_done)
        self._echo_worker.start()

    def _on_echo_done(self, ok: bool, msg: str):
        self.echo_btn.setEnabled(True)
        self.echo_btn.setText("📡 测试连接")
        if ok:
            QMessageBox.information(self, "C-ECHO", "✅ 连接成功！")
        else:
            QMessageBox.warning(self, "C-ECHO", f"❌ 连接失败：{msg or '无响应'}")
