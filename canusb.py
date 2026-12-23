import can
import threading
import traceback
import time


# =========================
# 1. CAN 配置
# =========================

CAN_CHANNEL = 1
CAN_BITRATE = 500000

STEERING_FEEDBACK_ID = 0x023B


# =========================
# 2. 发送配置（自行修改）
# =========================

SEND_CAN_ID = 0x013A          # TODO: 修改为实际控制 ID

SEND_DATA = [0x00, 0x00]     # TODO: 修改为实际控制数据

SEND_INTERVAL = 0.1         # 发送间隔，单位：秒


# =========================
# 3. 转向反馈解析
# =========================

def parse_steering(msg):

    if msg.arbitration_id != STEERING_FEEDBACK_ID:
        return None

    if len(msg.data) < 2:
        return None

    return int.from_bytes(
        msg.data[0:2],
        byteorder="big",
        signed=True
    )


# =========================
# 4. 接收线程
# =========================

def receive_task(bus, stop_event):

    print("接收线程启动")

    while not stop_event.is_set():

        try:
            msg = bus.recv(timeout=0.5)

            if msg is None:
                continue

            print(
                f"[RX] 通道={msg.channel} "
                f"ID={hex(msg.arbitration_id)} "
                f"DATA={msg.data.hex(' ')}"
            )

            # 解析转向反馈
            steering_raw = parse_steering(msg)

            if steering_raw is not None:
                print(f"[转向反馈] 原始值={steering_raw}")

        except Exception as e:

            print(f"[RX] 接收异常：{e}")
            break

    print("接收线程退出")


# =========================
# 5. 发送函数
# =========================

def send_can(bus, can_id, data):

    msg = can.Message(
        arbitration_id=can_id,
        data=data,
        is_extended_id=False
    )

    try:

        bus.send(msg, timeout=0.2)

        print(
            f"[TX] ID={hex(can_id)} "
            f"DATA={msg.data.hex(' ')}"
        )

        return True

    except can.CanError as e:

        print(f"[TX] 发送失败：{e}")
        return False


# =========================
# 6. 发送线程
# =========================

def send_task(bus, stop_event):

    print("发送线程启动")

    while not stop_event.is_set():

        send_can(
            bus,
            SEND_CAN_ID,
            SEND_DATA
        )

        stop_event.wait(SEND_INTERVAL)

    print("发送线程退出")


# =========================
# 7. 主程序
# =========================

def main():

    bus = None

    stop_event = threading.Event()

    rx_thread = None
    tx_thread = None

    try:

        bus = can.Bus(
            interface="canalystii",
            channel=CAN_CHANNEL,
            bitrate=CAN_BITRATE
        )

        print("CAN 设备已打开")

        # 启动接收线程
        rx_thread = threading.Thread(
            target=receive_task,
            args=(bus, stop_event),
            daemon=True
        )

        # 启动发送线程
        tx_thread = threading.Thread(
            target=send_task,
            args=(bus, stop_event),
            daemon=True
        )

        rx_thread.start()
        tx_thread.start()

        print("CAN 双向收发运行中，按 Ctrl+C 停止")

        while True:
            time.sleep(1)

    except KeyboardInterrupt:

        print("\n收到停止指令")

    except Exception:

        traceback.print_exc()

    finally:

        stop_event.set()

        if rx_thread is not None:
            rx_thread.join(timeout=2)

        if tx_thread is not None:
            tx_thread.join(timeout=2)

        if bus is not None:
            bus.shutdown()

        print("CAN 设备已关闭")


if __name__ == "__main__":
    main()
