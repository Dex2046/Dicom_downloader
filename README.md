# DICOM PACS 批量下载工具

基于 DICOM 协议（C-FIND + C-MOVE / C-GET）的 PACS 批量图像下载桌面工具。

---

## 功能

| 功能 | 说明 |
|------|------|
| 多节点管理 | 保存多个 PACS 节点（AE Title / Host / Port / 检索方式） |
| C-ECHO 测试 | 一键检测节点连通性 |
| C-FIND 查询 | 按患者ID、姓名、日期范围、设备类型、流水号等任意组合查询 |
| C-MOVE 下载 | 内嵌 Storage SCP，PACS 推送图像到本机 |
| C-GET 下载 | 在同一连接内拉取图像（无需额外端口） |
| AUTO 模式 | 自动尝试 C-GET，失败后切换 C-MOVE |
| 多任务并发 | 最多 3 个 Study 同时下载，实时进度条 |
| 目录自动组织 | `<保存路径>/<PatientID>/<StudyDate>_<StudyDescription>/<SeriesDescription>/` |

---

## 安装

```bash
pip install pydicom pynetdicom PyQt6
```

**已测试版本**：pydicom 3.0.2 · pynetdicom 3.0.4 · PyQt6 6.11.0 · Python 3.14

---

## 运行

```bash
# Windows 双击或命令行
python main.py
# 或
run.bat
```

---

## 节点配置说明

| 字段 | 说明 |
|------|------|
| 节点名称 | 显示用标签（如"PET中心PACS"） |
| 远端 AE Title | PACS 服务的 AE Title（如 `ORTHANC`） |
| 主机 / IP | PACS 服务地址 |
| 端口 | DICOM 端口（默认 104，OsiriX/Orthanc 常用 4242/11112） |
| 检索方式 | AUTO / C-MOVE / C-GET |
| 本机 AE Title | 本工具的 AE Title（C-MOVE SCP 需在 PACS 端注册此 AE） |
| 本机监听端口 | C-MOVE SCP 监听端口（0 = 系统自动分配） |

> ⚠ C-MOVE 模式需要在 PACS 端将本机 AE Title 加入白名单，并配置回传目标 IP。

---

## 目录结构

```
dicom_downloader/
├── main.py               # 程序入口
├── run.bat               # Windows 快速启动
├── requirements.txt
├── core/
│   ├── node_store.py     # 节点配置 JSON 持久化
│   ├── dicom_query.py    # C-FIND 查询
│   ├── dicom_retrieve.py # C-MOVE + C-GET 下载
│   └── file_organizer.py # 文件/目录命名规则
├── models/
│   └── study_model.py    # Qt TableView 数据模型
└── ui/
    ├── main_window.py    # 主窗口
    └── node_manager.py   # 节点管理对话框
```

---

## 下载文件组织示例

```
D:/PACS_Downloads/
└── P001234/
    ├── 20260501_Cardiac_CT/
    │   ├── Axial/
    │   │   ├── 1.2.840.10008.xxx.dcm
    │   │   └── ...
    │   └── Coronal/
    └── 20260502_Brain_MRI/
        └── ...
```

---

## 节点配置文件位置

`~/.dicom_downloader/nodes.json`（跨 session 持久保存）
