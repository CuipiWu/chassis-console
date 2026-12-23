#!/usr/bin/env python3
"""CAN 0x13A 制动控制与监听网关：持续周期发送 0x10A(自动驾驶心跳) 与 0x13A(制动控制)。"""

import json
import socket
import threading
import time
from datetime import datetime

import can


# CAN 配置
CAN_INTERFACE = "canalystii"
CAN_CHANNEL = 1
CAN_BITRATE = 500000

TARGET_IDS = {0x20B, 0x21B, 0x22B, 0x23B}
VEH_CTRL_ID = 0x10A
BRAKE_COMMAND_ID = 0x13A

# 0x10A 整车模式控制默认值：3=自动驾驶，0=N档
DEFAULT_VEH_MODE = 3
DEFAULT_GEAR = 0

MAX_PRESSURE_BAR = 30
SEND_PERIOD_S = 0.010

# 本机 UDP 通信配置
UDP_HOST = "127.0.0.1"
UDP_PORT = 8765

DISPLAY_INTERVAL = 1.0
SUMMARY_INTERVAL = 1.0

VEH_FAULT_MAP = {
    0: "无故障",
    1: "CAN通讯故障",
    2: "EPS转向故障",
    3: "MCU驱动故障",
    4: "EHB制动故障",
    5: "急停状态(遥控或车身急停)",
    6: "BMS电池故障",
    7: "EPS通讯故障",
    8: "EHB通讯故障",
    9: "遥控器数值故障",
    10: "遥控器CAN通讯故障",
    11: "遥控器未打开",
}


def format_data(data):
    """将字节数据转换成十六进制字符串。"""
    return " ".join(f"{byte:02X}" for byte in data)


def parse_vehicle_status(data):
    """解析 0x20B (DCU_IDS_VehStat)：整车模式、档位、故障码、电压、SOC。"""
    if len(data) < 7:
        return None

    mode_raw = data[0] & 0x03
    gear_raw = (data[0] >> 2) & 0x03
    fault_raw = data[1]
    batt_v = int.from_bytes(data[2:4], byteorder="big", signed=False)
    batt_soc = int.from_bytes(data[4:6], byteorder="big", signed=False)
    counter = data[6]

    mode_names = {1: "遥控驾驶", 3: "自动驾驶"}
    gear_names = {0: "N档", 1: "D档", 2: "R档", 3: "P档"}

    mode_text = mode_names.get(mode_raw, f"未知模式({mode_raw})")
    gear_text = gear_names.get(gear_raw, f"未知档位({gear_raw})")
    fault_text = VEH_FAULT_MAP.get(fault_raw, f"未知故障({fault_raw})")

    return (
        f"整车模式={mode_text}({mode_raw}) | "
        f"档位={gear_text} | "
        f"整车故障={fault_text}({fault_raw}) | "
        f"电压={batt_v}V | "
        f"SOC={batt_soc}% | "
        f"计数器={counter}"
    )


def parse_steering_feedback(data):
    """解析 0x21B：前两个字节，大端有符号整数。"""
    if len(data) < 2:
        return None
    return int.from_bytes(data[0:2], byteorder="big", signed=True)


def parse_speed_feedback(data):
    """解析 0x22B：模式、车速(m/s)、电机转速(rpm)、计数器、校验和。"""
    if len(data) < 8:
        return None

    mode_raw = data[0]
    if mode_raw == 1:
        mode_text = "自动驾驶模式"
    elif mode_raw == 0:
        mode_text = "手动模式"
    else:
        mode_text = f"其他模式({mode_raw})"

    speed_mps = int.from_bytes(data[2:4], byteorder="big", signed=True) * 0.01
    motor_rpm = int.from_bytes(data[4:6], byteorder="big", signed=True)
    counter = data[6]
    checksum = data[7]

    return (
        f"模式={mode_text}({mode_raw}) | "
        f"车速={speed_mps:.2f} m/s | "
        f"电机转速={motor_rpm} rpm | "
        f"计数器={counter} | "
        f"校验和=0x{checksum:02X}"
    )


def parse_brake_feedback(data):
    """解析 B2 协议中 0x23B 已明确的字段。"""
    if len(data) < 7:
        return None

    mode_raw = data[0] & 0x03
    pressure_raw = data[2]
    fault_raw = data[3] & 0x0F
    brake_light_raw = (data[4] >> 7) & 0x01
    counter_raw = data[6]

    mode_names = {
        0: "手动",
        1: "自动",
    }
    mode_text = mode_names.get(mode_raw, f"协议未定义值({mode_raw})")

    if fault_raw == 0:
        fault_text = "无故障"
    elif fault_raw == 1:
        fault_text = "故障"
    else:
        fault_text = f"协议未定义值({fault_raw})"

    pressure_text = f"{pressure_raw} bar"
    if pressure_raw > 75:
        pressure_text += "（超出协议标称范围 0~75 bar）"

    light_text = "点亮" if brake_light_raw else "熄灭"

    return (
        f"制动模式={mode_text} | "
        f"实际压力={pressure_text} | "
        f"制动故障={fault_text} | "
        f"制动灯={light_text} | "
        f"滚动计数器={counter_raw}"
    )


def build_vehicle_control(mode, gear, counter, turn_light_epb_mode=0):
    """
    组装 0x10A (IDS_DCU_VehCtrl) 整车模式控制报文（10 ms 周期，必须持续发送）：
      - Byte 0 bit 0~1: VehModeCtrl (1=遥控驾驶, 3=自动驾驶)
      - Byte 0 bit 2~3: GearCtrl (0=N, 1=D, 2=R, 3=P)
      - Byte 2 bit 0:   TurnLightEPBMode (0=VCU控制, 1=线控控制)
      - Byte 6:         VehCtrlCnt (0~255 循环滚动计数，断联>100ms 退出线控)
      - Byte 7:         VehCtrlCks (未启用，置 0x00)
    """
    if not 0 <= counter <= 255:
        raise ValueError("0x10A 滚动计数器范围为 0~255")

    data = bytearray(8)
    data[0] = (mode & 0x03) | ((gear & 0x03) << 2)
    data[2] = turn_light_epb_mode & 0x01
    data[6] = counter
    data[7] = 0x00
    return bytes(data)


def build_brake_command(enable, pressure_bar, counter):
    """组装 0x13A 制动控制报文。"""
    if not 0 <= pressure_bar <= 75:
        raise ValueError("协议压力范围为 0~75 bar")

    if not 0 <= counter <= 15:
        raise ValueError("滚动计数器范围为 0~15")

    data = bytearray(8)

    # Byte 0 bit 0：BrkCtrlEna（0x01 使能，0x00 禁用；与 0x11A StrCtrlEna 一致，实车已验证）
    data[0] = 0x01 if enable else 0x00

    # Byte 5：BrkPreTar，1 bar/bit
    data[5] = pressure_bar

    # Byte 6：BrkCtrlCnt，0~15
    data[6] = counter

    # Byte 7：BrkCtrlCks，未启用，置 0x00
    data[7] = 0x00

    return bytes(data)


def send_vehicle_control_frame(bus, mode, gear, counter):
    """发送一帧 0x10A 整车控制心跳报文。"""
    data = build_vehicle_control(mode=mode, gear=gear, counter=counter)
    msg = can.Message(
        arbitration_id=VEH_CTRL_ID,
        data=data,
        is_extended_id=False,
    )
    bus.send(msg, timeout=0.2)
    return format_data(msg.data)


def send_brake_frame(bus, enable, pressure_bar, counter):
    """发送一帧 0x13A 制动控制报文。"""
    data = build_brake_command(enable, pressure_bar, counter)
    msg = can.Message(
        arbitration_id=BRAKE_COMMAND_ID,
        data=data,
        is_extended_id=False,
    )
    bus.send(msg, timeout=0.2)
    return format_data(msg.data)


def send_udp_reply(udp_sock, address, payload):
    """向发送指令的控制终端回复 JSON 数据。"""
    try:
        udp_sock.sendto(
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            address,
        )
    except OSError as exc:
        print(f"[UDP] 回复客户端失败：{exc}")


def handle_udp_command(udp_sock, state, state_lock):
    """接收并处理控制终端发来的指令。"""
    try:
        raw, address = udp_sock.recvfrom(2048)
    except BlockingIOError:
        return

    try:
        command = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        send_udp_reply(udp_sock, address, {"ok": False, "message": "指令不是有效 JSON"})
        return

    action = command.get("action")

    # 设置目标压力并使能制动控制
    if action == "set_pressure":
        pressure = command.get("pressure_bar")

        if isinstance(pressure, bool) or not isinstance(pressure, int):
            send_udp_reply(udp_sock, address, {"ok": False, "message": "压力必须是整数 bar"})
            return

        if not 0 <= pressure <= MAX_PRESSURE_BAR:
            send_udp_reply(
                udp_sock,
                address,
                {"ok": False, "message": f"当前软件限制为 0~{MAX_PRESSURE_BAR} bar"},
            )
            return

        with state_lock:
            state["pressure_bar"] = pressure
            state["enabled"] = True
            state["disable_pending"] = False
            state["last_tx_log_time"] = 0.0

        send_udp_reply(
            udp_sock,
            address,
            {
                "ok": True,
                "message": (
                    f"目标压力已设为 {pressure} bar，"
                    "开始 10 ms 周期发送 0x13A（0x10A 自动驾驶心跳持续运行中）"
                ),
            },
        )
        print(f"\n[UDP控制] 收到目标压力：{pressure} bar；制动控制已使能")

    # 停止周期发送，并请求发送一次禁用帧
    elif action == "disable":
        with state_lock:
            state["enabled"] = False
            state["disable_pending"] = True

        send_udp_reply(
            udp_sock,
            address,
            {"ok": True, "message": "已收到禁用请求，将发送一次 BrkCtrlEna=0 帧"},
        )
        print("\n[UDP控制] 收到禁用请求")

    # 查询状态
    elif action == "status":
        with state_lock:
            reply = {
                "ok": True,
                "enabled": state["enabled"],
                "pressure_bar": state["pressure_bar"],
                "tx_count": state["tx_count"],
                "veh_tx_count": state["veh_tx_count"],
            }
        send_udp_reply(udp_sock, address, reply)

    else:
        send_udp_reply(udp_sock, address, {"ok": False, "message": "未知指令"})


def tx_worker(bus, state, state_lock, stop_event):
    """独立发送线程：每 10 ms 持续发送 0x10A(自动驾驶心跳, cnt 0~255)，按需发送 0x13A。"""
    next_send_time = time.monotonic()

    while not stop_event.is_set():
        now = time.monotonic()
        if now < next_send_time:
            stop_event.wait(min(0.002, next_send_time - now))
            continue

        with state_lock:
            veh_mode = state["veh_mode"]
            gear = state["gear"]
            veh_counter = state["veh_counter"]
            disable_pending = state["disable_pending"]
            enabled = state["enabled"]
            pressure_bar = state["pressure_bar"]
            brake_counter = state["counter"]

        # 1. 每 10 ms 必须持续发送 0x10A，且 Byte 6 计数 0~255 滚动，防止 >100ms 断联退出线控
        try:
            veh_data_text = send_vehicle_control_frame(
                bus,
                mode=veh_mode,
                gear=gear,
                counter=veh_counter,
            )
            with state_lock:
                state["veh_counter"] = (state["veh_counter"] + 1) % 256
                state["veh_tx_count"] += 1
                veh_tx_count = state["veh_tx_count"]
                last_veh_log_time = state["last_veh_log_time"]

            if veh_tx_count == 1 or (now - last_veh_log_time >= 2.0):
                print(
                    f"[TX-0x10A心跳] ID=0x{VEH_CTRL_ID:03X} "
                    f"DATA=[{veh_data_text}] | 累计={veh_tx_count} 帧"
                )
                with state_lock:
                    state["last_veh_log_time"] = now
        except can.CanError as exc:
            print(f"[TX-错误] 0x{VEH_CTRL_ID:03X} 发送失败：{exc}")

        # 2. 发送 0x13A 禁用帧或使能帧
        if disable_pending:
            try:
                data_text = send_brake_frame(
                    bus,
                    enable=False,
                    pressure_bar=0,
                    counter=brake_counter,
                )
                with state_lock:
                    state["counter"] = (state["counter"] + 1) % 16
                    state["tx_count"] += 1
                    state["disable_pending"] = False
                print(f"[TX-禁用帧] ID=0x{BRAKE_COMMAND_ID:03X} DATA=[{data_text}]")
            except can.CanError as exc:
                print(f"[TX-错误] 0x{BRAKE_COMMAND_ID:03X} 禁用帧发送失败：{exc}")

        elif enabled:
            try:
                data_text = send_brake_frame(
                    bus,
                    enable=True,
                    pressure_bar=pressure_bar,
                    counter=brake_counter,
                )
                with state_lock:
                    state["counter"] = (state["counter"] + 1) % 16
                    state["tx_count"] += 1
                    tx_count = state["tx_count"]
                    last_tx_log_time = state["last_tx_log_time"]

                if now - last_tx_log_time >= 1.0:
                    print(
                        f"[TX-0x13A制动] ID=0x{BRAKE_COMMAND_ID:03X} "
                        f"DATA=[{data_text}] | 累计={tx_count} 帧"
                    )
                    with state_lock:
                        state["last_tx_log_time"] = now
            except can.CanError as exc:
                print(f"[TX-错误] 0x{BRAKE_COMMAND_ID:03X} 发送失败：{exc}")

        next_send_time += SEND_PERIOD_S
        if next_send_time < time.monotonic() - SEND_PERIOD_S:
            next_send_time = time.monotonic() + SEND_PERIOD_S


def print_can_message(msg, receive_counts, last_display_times):
    """打印接收到的 CAN 反馈报文。"""
    can_id = msg.arbitration_id
    receive_counts[can_id] += 1

    now = time.monotonic()
    if now - last_display_times[can_id] < DISPLAY_INTERVAL:
        return

    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    detail = ""

    if can_id == 0x20B:
        value = parse_vehicle_status(msg.data)
        detail = "整车状态数据长度不足" if value is None else value
    elif can_id == 0x21B:
        value = parse_steering_feedback(msg.data)
        detail = "转向反馈数据长度不足" if value is None else f"转向反馈原始值={value}"
    elif can_id == 0x22B:
        value = parse_speed_feedback(msg.data)
        detail = "车速反馈数据长度不足" if value is None else value
    elif can_id == 0x23B:
        value = parse_brake_feedback(msg.data)
        detail = "制动反馈数据长度不足" if value is None else value

    print(
        f"[{timestamp}] [RX] "
        f"ID=0x{can_id:03X} "
        f"DLC={msg.dlc} "
        f"DATA=[{format_data(msg.data)}] | "
        f"{detail}"
    )
    last_display_times[can_id] = now


def main():
    bus = None
    udp_sock = None
    tx_thread = None

    state_lock = threading.Lock()
    stop_event = threading.Event()

    receive_counts = {can_id: 0 for can_id in TARGET_IDS}
    last_display_times = {can_id: 0.0 for can_id in TARGET_IDS}
    last_summary_time = time.monotonic()
    last_summary_counts = {can_id: 0 for can_id in TARGET_IDS}

    state = {
        "veh_mode": DEFAULT_VEH_MODE,
        "gear": DEFAULT_GEAR,
        "veh_counter": 0,
        "veh_tx_count": 0,
        "last_veh_log_time": 0.0,
        "enabled": False,
        "pressure_bar": 0,
        "counter": 0,
        "disable_pending": False,
        "last_tx_log_time": 0.0,
        "tx_count": 0,
    }

    can_filters = [
        {"can_id": can_id, "can_mask": 0x7FF, "extended": False}
        for can_id in TARGET_IDS
    ]

    try:
        bus = can.Bus(
            interface=CAN_INTERFACE,
            channel=CAN_CHANNEL,
            bitrate=CAN_BITRATE,
            can_filters=can_filters,
        )

        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.bind((UDP_HOST, UDP_PORT))
        udp_sock.setblocking(False)

        tx_thread = threading.Thread(
            target=tx_worker,
            args=(bus, state, state_lock, stop_event),
            daemon=True,
        )
        tx_thread.start()

        print("CAN 设备已打开")
        print("本程序是唯一直接访问 CANalyst-II 的进程")
        print(f"CAN：{CAN_INTERFACE} | 通道={CAN_CHANNEL} | 波特率={CAN_BITRATE}")
        print("监听 ID：0x20B(整车状态)、0x21B(转向)、0x22B(车速)、0x23B(制动)")
        print(f"本机 UDP 控制地址：{UDP_HOST}:{UDP_PORT}")
        print(
            f"整车心跳 ID：0x{VEH_CTRL_ID:03X} | 模式=自动驾驶(3) | "
            f"Byte6 计数器=0~255 滚动 | 周期：{SEND_PERIOD_S * 1000:.0f} ms"
        )
        print(
            f"制动命令 ID：0x{BRAKE_COMMAND_ID:03X} | "
            f"使能字节：0x01 | 周期：{SEND_PERIOD_S * 1000:.0f} ms | 限幅：0~{MAX_PRESSURE_BAR} bar"
        )
        print("等待 brake_control.py 指令，按 Ctrl+C 停止。\n")

        while True:
            # 1. 接收 CAN 反馈
            msg = bus.recv(timeout=0.005)
            if msg is not None and msg.arbitration_id in TARGET_IDS:
                print_can_message(msg, receive_counts, last_display_times)

            # 2. 接收控制终端的 UDP 指令
            handle_udp_command(udp_sock, state, state_lock)

            # 3. 每秒输出接收统计
            now = time.monotonic()
            if now - last_summary_time >= SUMMARY_INTERVAL:
                elapsed = now - last_summary_time
                parts = []
                for can_id in sorted(TARGET_IDS):
                    count = receive_counts[can_id] - last_summary_counts[can_id]
                    parts.append(f"0x{can_id:03X}: {count}帧/{count / elapsed:.1f}帧每秒")
                    last_summary_counts[can_id] = receive_counts[can_id]

                print("[接收统计] " + " | ".join(parts))
                last_summary_time = now

    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，停止监听和发送。")
    except OSError as exc:
        print(f"UDP/系统错误：{exc}")
    except can.CanError as exc:
        print(f"CAN 设备错误：{exc}")
    finally:
        stop_event.set()
        if tx_thread is not None:
            tx_thread.join(timeout=1.0)

        # 如果退出时仍处于使能状态，尝试发送一次禁用帧
        with state_lock:
            was_enabled = state["enabled"]
            counter = state["counter"]

        if bus is not None and was_enabled:
            try:
                data_text = send_brake_frame(
                    bus,
                    enable=False,
                    pressure_bar=0,
                    counter=counter,
                )
                print(f"[退出禁用帧] ID=0x{BRAKE_COMMAND_ID:03X} DATA=[{data_text}]")
            except Exception as exc:
                print(f"退出时发送禁用帧失败：{exc}")

        if udp_sock is not None:
            udp_sock.close()

        if bus is not None:
            bus.shutdown()

        print("CAN/UDP 资源已关闭。")


if __name__ == "__main__":
    main()
