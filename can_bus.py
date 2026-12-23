import can
import traceback
import time
import threading
import sys


class SteeringController:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        
        # 默认 0x11A 初始报文数据: [0x01, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00]
        self.msg_11a_data = bytearray([0x01, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00])
        
        # 保存最新的 0x021B 状态
        self.latest_steering_raw = None
        self.latest_021b_hex = ""

    def update_angle_bytes(self, angle_val, byte_index=1, byteorder="big", signed=True):
        """
        将有符号整数角度转换为2个字节，更新到 0x11A 报文的指定位置。
        默认修改 Byte 1 和 Byte 2（可根据你的实际CAN协议调整 byte_index 和 byteorder）
        """
        try:
            angle_bytes = int(angle_val).to_bytes(2, byteorder=byteorder, signed=signed)
            with self.lock:
                self.msg_11a_data[byte_index:byte_index + 2] = angle_bytes
                current_hex = self.msg_11a_data.hex(' ')
            print(f"\n[更新成功] 0x11A 发送数据已更改为: {current_hex}")
        except OverflowError:
            print("\n[错误] 输入数值超出2字节有符号整数范围 (-32768 ~ 32767)")

    def update_raw_data(self, data_bytes):
        """直接替换整个 0x11A 的 8 字节数据"""
        if len(data_bytes) != 8:
            print("\n[错误] 报文长度必须为 8 个字节！")
            return
        with self.lock:
            self.msg_11a_data = bytearray(data_bytes)
            current_hex = self.msg_11a_data.hex(' ')
        print(f"\n[更新成功] 0x11A 发送数据已更改为: {current_hex}")


def parse_steering(msg):
    """解析转向报文 0x021B，返回前两个字节的大端有符号整数"""
    if msg.arbitration_id != 0x021B or len(msg.data) < 2:
        return None
    return int.from_bytes(msg.data[0:2], byteorder="big", signed=True)


def send_can(bus, controller: SteeringController):
    """独立发送线程：先发一次 0x10A 激活，随后以 10ms 周期持续发送最新的 0x11A"""
    msg1 = can.Message(
        arbitration_id=0x10A,
        data=[0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        is_extended_id=False
        
    )

    try:
        bus.send(msg1)
        print(f"[初始化] 发送 0x10A 成功: {msg1.data.hex(' ')}")

        while controller.running:
            # 线程安全地读取当前 0x11A 数据
            with controller.lock:
                current_data = list(controller.msg_11a_data)

            msg2 = can.Message(
                arbitration_id=0x11A,
                data=current_data,
                is_extended_id=False
            )
            bus.send(msg2)
            time.sleep(0.01)  # 10ms 周期

    except can.CanError as e:
        print(f"\n[发送异常] CAN 发送失败：{e}")


def recv_can(bus, controller: SteeringController):
    """独立接收线程：接收 0x021B 并实时在同一行刷新状态（避免刷屏打断输入）"""
    last_print_time = 0

    while controller.running:
        msg = bus.recv(timeout=0.5)
        if msg is None:
            continue

        if msg.arbitration_id == 0x021B:
            steering_raw = parse_steering(msg)
            if steering_raw is not None:
                with controller.lock:
                    controller.latest_steering_raw = steering_raw
                    controller.latest_021b_hex = msg.data.hex(' ')
                    tx_hex = controller.msg_11a_data.hex(' ')

                # 限制打印频率为每 0.2 秒刷新一次状态栏，防止控制台卡死
                now = time.time()
                if now - last_print_time >= 0.2:
                    sys.stdout.write(
                        f"\r[实时状态] 发送(0x11A): [{tx_hex}] | "
                        f"接收(0x021B): [{controller.latest_021b_hex}] 转向原始值: {steering_raw:<6d}   "
                    )
                    sys.stdout.flush()
                    last_print_time = now


def main():
    bus = None
    controller = SteeringController()

    try:
        bus = can.Bus(
            interface="canalystii",
            channel=1,
            bitrate=500000
        )
        print("CAN 设备已打开")

        # 1. 启动发送线程
        send_thread = threading.Thread(target=send_can, args=(bus, controller), daemon=True)
        send_thread.start()

        # 2. 启动接收线程
        recv_thread = threading.Thread(target=recv_can, args=(bus, controller), daemon=True)
        recv_thread.start()

        print("=" * 65)
        print("操作说明：")
        print("  1. 直接输入整数 (如 500 或 -300) 回车 -> 修改 0x11A 的角度控制值")
        print("  2. 输入 'hex 01 00 20 00 00 00 00 00' 回车 -> 直接修改 0x11A 完整报文")
        print("  3. 输入 'q' 回车 -> 退出程序")
        print("=" * 65)

        # 3. 主线程负责监听控制台输入，动态修改 0x11A
        while controll76er.running:
            user_input = input().strip()
            if not user_input:
                continue

            if user_input.lower() == 'q':
                controller.running = False
                break

            # 模式A：直接输入 8 字节十六进制（例如：hex 01 00 40 00 00 00 00 00）
            if user_input.lower().startswith("hex "):
                try:
                    hex_str = user_input[4:].strip()
                    raw_bytes = bytes.fromhex(hex_str)
                    controller.update_raw_data(raw_bytes)
                except ValueError:
                    print("\n[格式错误] 请输入合法的8字节十六进制，例如: hex 01 00 40 00 00 00 00 00")

            # 模式B：输入目标角度整数值
            else:
                try:
                    angle_val = int(user_input)
                    # 注意：默认将角度写入 Byte 1~2 (即 0x00, 0x40 所在位置)，可根据协议调整 byte_index
                    controller.update_angle_bytes(angle_val, byte_index=1, byteorder="big", signed=True)
                except ValueError:
                    print("\n[格式错误] 请输入整数角度值，或使用 'hex ...' 格式！")

    except KeyboardInterrupt:
        print("\n检测到 Ctrl+C，停止收发...")
    except Exception:
        traceback.print_exc()
    finally:
        controller.running = False
        time.sleep(0.05)  # 等待子线程安全退出
        if bus is not None:
            bus.shutdown()
        print("\n程序结束")


if __name__ == "__main__":
    main()