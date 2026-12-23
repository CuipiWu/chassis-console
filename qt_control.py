import sys
import socket
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QSlider, QPushButton, QLineEdit, QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt, QTimer


class CanControlGUI(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CAN 0x11A 转向控制器")
        self.resize(460, 450)

        # 1. 初始化 UDP：发往 9999，监听 9998
        self.send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        try:
            self.recv_sock.bind(("127.0.0.1", 9998))
            self.recv_sock.setblocking(False)  # 非阻塞模式，配合 QTimer 读取
        except OSError as e:
            QMessageBox.warning(self, "端口警告", f"绑定 9998 端口失败: {e}\n可能已有实例在运行。")

        self.init_ui()

        # 启动时同步初始值给 CAN 主程序
        self.send_byte_cmd(self.slider.value())
        self.send_speed_cmd(self.speed_slider.value())

        # 定时器：每 20ms 检查一次有没有收到 0x021B 的反馈数据
        self.timer = QTimer()
        self.timer.timeout.connect(self.poll_can_feedback)
        self.timer.start(20)

    def init_ui(self):
        layout = QVBoxLayout()

        # 状态显示区 (0x021B)
        self.lbl_feedback = QLabel("0x021B 转向反馈值: 等待数据...")
        self.lbl_feedback.setStyleSheet("font-size: 18px; font-weight: bold; color: #1565C0; padding: 4px 0;")
        layout.addWidget(self.lbl_feedback)

        # 当前发送值显示区 (0x11A Byte 2)
        self.lbl_current_tx = QLabel("当前发送 0x11A Byte 2 (第3字节 转向角): 0x40 (64)")
        self.lbl_current_tx.setStyleSheet("font-size: 14px; font-weight: 500;")
        layout.addWidget(self.lbl_current_tx)

        # 转向角滑动条控制 (0x00 ~ 0xFF)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 255)
        self.slider.setValue(0x40)
        self.slider.valueChanged.connect(self.on_slider_change)
        layout.addWidget(self.slider)

        # 转向角快捷按钮区
        btn_layout = QHBoxLayout()
        for label, val in [("归零 (0x00)", 0x00), ("默认回中 (0x40)", 0x40), ("中位 (0x80)", 0x80), ("最大 (0xFF)", 0xFF)]:
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked, v=val: self.slider.setValue(v))
            btn_layout.addWidget(btn)
        layout.addLayout(btn_layout)

        # --- 角速度显示与滑动条 ---
        self.lbl_speed_tx = QLabel("当前发送 0x11A Byte 5 (第6字节 角速度): 0x00 (0)")
        self.lbl_speed_tx.setStyleSheet("font-size: 14px; font-weight: 500; margin-top: 10px;")
        layout.addWidget(self.lbl_speed_tx)

        self.speed_slider = QSlider(Qt.Horizontal)
        self.speed_slider.setRange(0, 255)
        self.speed_slider.setValue(0x00)
        self.speed_slider.valueChanged.connect(self.on_speed_slider_change)
        layout.addWidget(self.speed_slider)

        # 角速度快捷按钮
        speed_btn_layout = QHBoxLayout()
        for label, val in [("停止 (0x00)", 0x00), ("低速 (0x20)", 0x20), ("中速 (0x40)", 0x40), ("高速 (0x80)", 0x80)]:
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked, v=val: self.speed_slider.setValue(v))
            speed_btn_layout.addWidget(btn)
        layout.addLayout(speed_btn_layout)

        # --- 手动输入十六进制区 ---
        lbl_manual = QLabel("手动指定发送:")
        lbl_manual.setStyleSheet("font-size: 13px; font-weight: bold; margin-top: 10px;")
        layout.addWidget(lbl_manual)

        input_layout = QHBoxLayout()
        self.target_combo = QComboBox()
        self.target_combo.addItems(["转向角 (Byte 2 / 第3字节)", "角速度 (Byte 5 / 第6字节)"])
        input_layout.addWidget(self.target_combo)

        self.hex_input = QLineEdit()
        self.hex_input.setMaxLength(2)
        self.hex_input.setPlaceholderText("十六进制 (如 40, A5)")
        input_layout.addWidget(self.hex_input)

        btn_send = QPushButton("发送")
        btn_send.clicked.connect(self.on_manual_send)
        input_layout.addWidget(btn_send)
        layout.addLayout(input_layout)

        self.lbl_manual_hint = QLabel("")
        self.lbl_manual_hint.setStyleSheet("font-size: 12px; color: #D32F2F;")
        layout.addWidget(self.lbl_manual_hint)

        self.setLayout(layout)

    def send_byte_cmd(self, val):
        """发送转向角度十六进制字符串到 CAN 主程序的 9999 端口"""
        hex_str = f"{val:02X}"
        try:
            self.send_sock.sendto(hex_str.encode("utf-8"), ("127.0.0.1", 9999))
        except Exception as e:
            print(f"发送转向角 UDP 失败: {e}")
        self.lbl_current_tx.setText(f"当前发送 0x11A Byte 2 (第3字节 转向角): 0x{hex_str} ({val})")

    def send_speed_cmd(self, val):
        """发送角速度十六进制字符串 (带有 'W:' 前缀) 到 CAN 主程序的 9999 端口"""
        hex_str = f"{val:02X}"
        try:
            self.send_sock.sendto(f"W:{hex_str}".encode("utf-8"), ("127.0.0.1", 9999))
        except Exception as e:
            print(f"发送角速度 UDP 失败: {e}")
        self.lbl_speed_tx.setText(f"当前发送 0x11A Byte 5 (第6字节 角速度): 0x{hex_str} ({val})")

    def on_slider_change(self, val):
        self.send_byte_cmd(val)

    def on_speed_slider_change(self, val):
        self.send_speed_cmd(val)

    def on_manual_send(self):
        text = self.hex_input.text().strip()
        try:
            val = int(text, 16)
            if not (0 <= val <= 255):
                raise ValueError("超出 00~FF 范围")
            self.lbl_manual_hint.setText("")

            # 根据选中的通道更新对应的滑块与发送数据
            if self.target_combo.currentIndex() == 0:
                self.slider.setValue(val)
                self.send_byte_cmd(val)  # 保证无论值是否改变都必然发送
            else:
                self.speed_slider.setValue(val)
                self.send_speed_cmd(val)  # 保证无论值是否改变都必然发送
        except ValueError:
            self.lbl_manual_hint.setText("⚠️ 请输入有效的两位十六进制数 (00~FF)")

    def poll_can_feedback(self):
        """非阻塞读取最新的一帧 0x021B 状态，避免队列堆积"""
        latest_data = None
        while True:
            try:
                data, _ = self.recv_sock.recvfrom(1024)
                latest_data = data.decode("utf-8", errors="ignore")
            except (BlockingIOError, socket.error):
                break
            except Exception:
                break
        if latest_data is not None:
            self.lbl_feedback.setText(f"0x021B 转向反馈值: {latest_data}")

    def closeEvent(self, event):
        """关闭窗口时释放定时器与套接字"""
        self.timer.stop()
        try:
            self.recv_sock.close()
            self.send_sock.close()
        except Exception:
            pass
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = CanControlGUI()
    win.show()
    sys.exit(app.exec_())