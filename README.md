# chassis-console

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![C++](https://img.shields.io/badge/C%2B%2B-17-blue)](https://isocpp.org/)
[![Qt](https://img.shields.io/badge/Qt-6.0%2B-green)](https://www.qt.io/)
[![Python](https://img.shields.io/badge/Python-3.12-blue)](https://www.python.org/)

实训小车线控底盘控制系统：Python CAN 网关（CANalyst-II，500 kbps）+ Qt6 / C++ 可视化座舱控制台，实现「键盘驾驶 → UDP 指令 → 安全限幅与斜坡缓冲 → CAN 报文下发 → 实时遥测回显」的完整线控闭环。

![Qt6 座舱控制台](docs/ui_console.png)

## 核心特性

* **单一 CAN 网关进程**：`can_chassis_monitor.py` 独占打开 CANalyst-II（通道 1，500 kbps），避免多进程争抢设备；10 ms 独立发送线程持续发送 `0x10A` 自动驾驶心跳，并将来自 UDP 的控制指令经平滑斜坡与安全限幅后，周期下发 A 类控制报文。
* **A 类控制 / B 类反馈 full-duplex**：
  * 控制帧：`0x10A` 心跳、`0x11A` 转向、`0x12A` 驱动、`0x13A` 制动、`0x14A` 灯光喇叭
  * 反馈帧：`0x20B` 整车、`0x21B` 转向、`0x22B` 驱动、`0x23B` 制动、`0x24B` 灯光
* **UDP 解耦架构**：网关以 20 Hz 向 `127.0.0.1:8766` 广播 JSON 遥测，座舱 UI 通过 `127.0.0.1:8765` 下发控制指令，CAN 硬件与界面进程完全解耦。
* **Qt6 座舱 UI**（`chassis_qt6_ui/`）：方向盘 / 车速 / 制动压力仪表、实时曲线、原始 CAN 报文 HEX 监视、安全限幅与斜坡参数配置、CSV 遥测录制、一键急停。
* **安全设计**：使能开关、档位互锁、目标值斜坡缓冲、急停优先、安全限幅；支持自动驾驶模式与全释放（N 档）快速切换。

## 键盘操作

| 按键 | 功能 |
|---|---|
| `W` / `↑` | 前进（自动从 N 档切入 D 档） |
| `S` / `↓` | 减速 / 制动 |
| `A` / `←`、`D` / `→` | 左转 / 右转 |
| `Space` | 一键急停（全释放 / 制动） |
| `R` / `P` / `F` / `N` | 换挡（倒车 / 驻车 / 前进 / 空档） |

## 技术栈

`C++17` · `Qt6 (Core / Gui / Widgets / Network)` · `CMake` · `Python 3.12` · `python-can` · `CANalyst-II` · `UDP JSON` · `CAN 500 kbps`

## 目录结构

```
chassis_qt6_ui/          Qt6/C++ 座舱控制台
  src/                   main_window / cockpit_widgets / chassis_client / main
  CMakeLists.txt
can_chassis_monitor.py   统一 CAN 网关 + B 类状态监听（主程序）
can_0x13a_control.py     0x13A 制动控制与监听网关（独立版）
can_0x22b_monitor.py     0x22B 驱动状态监听
client_*.py              各控制帧的 UDP 客户端示例（转向/驱动/制动/灯光）
can_bus.py / canusb.py   CAN 总线与 USB-CAN 底层封装
qt_control.py / read_*.py  早期调试与数据读取脚本
docs/                    座舱 UI 截图、转向标定曲线
samples/                 真实 CAN 抓包与遥测 CSV 样本
```

## 快速开始

### 1. 环境依赖

```bash
# Qt6 与 C++ 构建环境
sudo apt install qt6-base-dev cmake build-essential

# Python CAN 依赖
python3 -m venv .venv && source .venv/bin/activate
pip install python-can
```

### 2. 启动 CAN 网关（终端 1）

连接 CANalyst-II 后运行统一网关（独占 CAN 通道 1，500 kbps）：

```bash
python3 can_chassis_monitor.py
```

### 3. 编译并启动 Qt6 座舱（终端 2）

```bash
cd chassis_qt6_ui
cmake -S . -B build && cmake --build build -j
./build/chassis_qt6_ui
```

启动后即可用 WASD 驾驶、空格急停、R/P/F/N 换挡，界面实时显示遥测与原始 CAN 报文；点击「录制 CSV」可保存 B 类遥测数据到 `logs/`。

## 样本数据

* `samples/raw_can_capture.csv`：实车 CAN 抓包原始记录（GBK 编码）
* `samples/chassis_telemetry_sample.csv`：网关遥测 CSV（20 Hz）
* `docs/steering_curve.png`：转向角标定曲线

## 许可证

[MIT](LICENSE)
