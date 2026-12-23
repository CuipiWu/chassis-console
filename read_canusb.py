
import can
import traceback
import time
import threading
import socket

# 全局共享变量：保存 0x11A 中 Byte 2 (转向角, 默认 0x40) 和 Byte 5 (角速度, 默认 0x00) 的值，以及线程锁
target_byte2 = 0x40
target_byte5 = 0x00
data_lock = threading.Lock()
stop_event = threading.Event()

def parse_steering(msg):
    """解析转向报文 0x021B，返回前两个字节的大端有符号整数"""

    if msg.arbitration_id != 0x021B:
        return None

    if len(msg.data) < 2:
        return None

    raw_data = msg.data[0:2]

    steering_raw = int.from_bytes(
        raw_data,
        byteorder="big",
        signed=True
    )

    return steering_raw


def listen_control():
    """监听另一个终端发来的控制字节（UDP 端口 9999）"""
    global target_byte2, target_byte5
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", 9999))
    except OSError as e:
        print(f"端口 9999 绑定失败：{e}")
        return

    sock.settimeout(0.5)  # 500ms 超时，确保响应 stop_event 优雅退出
    print("控制监听已启动，请在另一终端发送两位十六进制（如 40, 80, FF）到端口 9999")

    try:
        while not stop_event.is_set():
            try:
                data, _ = sock.recvfrom(1024)
            except socket.timeout:
                continue
            except Exception as e:
                if not stop_event.is_set():
                    print(f"\n>>> [UDP接收异常] {e}")
                break

            try:
                cmd = data.decode("utf-8", errors="ignore").strip().upper()
                if not cmd:
                    continue

                # 判断是角速度 W 还是转向角度 A
                if cmd.startswith("W:"):
                    val = int(cmd[2:], 16)
                    if 0 <= val <= 0xFF:
                        with data_lock:
                            changed = (target_byte5 != val)
                            target_byte5 = val
                        if changed:
                            print(f"\n>>> [控制更新] 0x11A 角速度(Byte 5 / 第6字节) -> 0x{val:02X}")
                else:
                    # 支持带前缀 'A:40' 或直接发 '40'
                    hex_str = cmd[2:] if cmd.startswith("A:") else cmd
                    val = int(hex_str, 16)
                    if 0 <= val <= 0xFF:
                        with data_lock:
                            changed = (target_byte2 != val)
                            target_byte2 = val
                        if changed:
                            print(f"\n>>> [控制更新] 0x11A 转向角度(Byte 2 / 第3字节) -> 0x{val:02X}")
            except ValueError:
                print(f"\n>>> [格式错误] 无法解析指令 '{data}'，请输入两位十六进制数")
    finally:
        sock.close()


def send_can(bus):
    """发送 CAN 报文"""

    msg1 = can.Message(
        arbitration_id=0x10A,
        data=[0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        is_extended_id=False
    )

    msg2 = can.Message(
        arbitration_id=0x11A,
                        # Byte 2: 转向角   # Byte 5: 角速度
        data=[0x01, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00],
        is_extended_id=False
    )

    try:
        bus.send(msg1)
        print(f"使能报文发送成功 ID={hex(msg1.arbitration_id)} DATA={msg1.data.hex(' ')}")
    except can.CanError as e:
        print(f"使能报文 0x10A 发送失败：{e}")

    while not stop_event.is_set():
        try:
            # 每次发送前，把最新的控制字节填入 Byte 2 和 Byte 5
            with data_lock:
                msg2.data[2] = target_byte2
                msg2.data[5] = target_byte5
            bus.send(msg2)
        except can.CanError as e:
            # 捕获单次发送异常，避免因瞬态错误导致发送线程退出
            print(f"0x11A 发送失败：{e}")
        except Exception as e:
            print(f"0x11A 发送发生未知异常：{e}")

        time.sleep(0.01)


def main():
    bus = None
    ui_sock = None

    try:
        bus = can.Bus(
            interface="canalystii",
            channel=1,
            bitrate=500000
        )

        print("CAN 设备已打开")

        # 创建独立发送线程
        send_thread = threading.Thread(
            target=send_can,
            args=(bus,),
            daemon=True
        )
        send_thread.start()

        # 启动外部控制监听线程
        ctrl_thread = threading.Thread(target=listen_control, daemon=True)
        ctrl_thread.start()
        print("发送与控制监听线程已启动，开始接收……")

        # GUI 反馈 UDP socket
        ui_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        recv_count = 0
        # 主线程专门负责接收
        while not stop_event.is_set():
            msg = bus.recv(timeout=0.2)

            if msg is not None and msg.arbitration_id == 0x021B:
                steering_raw = parse_steering(msg)

                if steering_raw is not None:
                    recv_count += 1
                    # 降频控制台打印（每 20 帧输出一次），避免高频 I/O 阻塞接收线程导致丢帧
                    if recv_count % 20 == 0:
                        print(f"收到 0x021B | 原始数据={msg.data.hex(' ')} | 转向原始值={steering_raw}")
                    # 每次均发给本机 9998 端口供 UI 实时显示
                    try:
                        ui_sock.sendto(f"{steering_raw}".encode("utf-8"), ("127.0.0.1", 9998))
                    except Exception:
                        pass
    except KeyboardInterrupt:
        print("\n收到退出信号，停止收发...")

    except Exception:
        traceback.print_exc()

    finally:
        stop_event.set()
        time.sleep(0.05)  # 等待子线程感知退出信号并退出循环

        if ui_sock is not None:
            ui_sock.close()

        if bus is not None:
            try:
                bus.shutdown()
            except Exception as e:
                print(f"Bus shutdown 异常: {e}")

        print("程序结束")


if __name__ == "__main__":
    main()
