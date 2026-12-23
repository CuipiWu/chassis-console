#!/usr/bin/env python3
"""连接 CANalyst-II，过滤并实时接收解析 0x22B 报文。"""

import argparse
import time
from datetime import datetime

import can


TARGET_CAN_ID = 0x22B


def format_data(data):
    """将字节数据格式化为十六进制字符串。"""
    return " ".join(f"{b:02X}" for b in data)


def parse_0x22b(data, byteorder="big", signed=True):
    """
    解析 0x22B 报文（8 字节）：
      - Byte 0:     1 为自动驾驶模式
      - Byte 2~3:   车速原始值，* 0.01 转为 m/s
      - Byte 4~5:   电机转速，单位 rpm
      - Byte 6:     滚动计数器
      - Byte 7:     校验和
    """
    if len(data) < 8:
        return None

    mode_raw = data[0]
    if mode_raw == 1:
        mode_text = "自动驾驶模式"
    elif mode_raw == 0:
        mode_text = "手动模式"
    else:
        mode_text = f"其他模式({mode_raw})"

    speed_raw = int.from_bytes(data[2:4], byteorder=byteorder, signed=signed)
    speed_mps = speed_raw * 0.01
    speed_kmh = speed_mps * 3.6

    motor_rpm = int.from_bytes(data[4:6], byteorder=byteorder, signed=signed)
    counter = data[6]
    checksum = data[7]

    return {
        "mode_raw": mode_raw,
        "mode_text": mode_text,
        "speed_raw": speed_raw,
        "speed_mps": speed_mps,
        "speed_kmh": speed_kmh,
        "motor_rpm": motor_rpm,
        "counter": counter,
        "checksum": checksum,
    }


def parse_args():
    parser = argparse.ArgumentParser(description="实时过滤并解析 0x22B CAN 报文")
    parser.add_argument("--interface", default="canalystii", help="CAN 接口类型，默认 canalystii")
    parser.add_argument("--channel", type=int, default=1, help="CAN 通道号，默认 1")
    parser.add_argument("--bitrate", type=int, default=500000, help="波特率，默认 500000")
    parser.add_argument(
        "--byteorder",
        choices=["big", "little"],
        default="big",
        help="多字节字段字节序，默认 big（大端，与 0x21B 保持一致）",
    )
    parser.add_argument(
        "--unsigned",
        action="store_true",
        help="将车速和电机转速按无符号 16 位整数解析（默认有符号）",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.0,
        help="打印节流间隔（秒），0 表示每帧实时打印",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    signed = not args.unsigned

    can_filters = [
        {
            "can_id": TARGET_CAN_ID,
            "can_mask": 0x7FF,
            "extended": False,
        }
    ]

    bus = None
    last_print_time = 0.0
    rx_count = 0

    try:
        bus = can.Bus(
            interface=args.interface,
            channel=args.channel,
            bitrate=args.bitrate,
            can_filters=can_filters,
        )

        print(
            f"CAN 设备已打开 | interface={args.interface} | "
            f"channel={args.channel} | bitrate={args.bitrate}"
        )
        print(
            f"过滤监听 ID=0x{TARGET_CAN_ID:03X} | "
            f"字节序={args.byteorder} | 有符号={signed} | 按 Ctrl+C 退出\n"
        )

        while True:
            msg = bus.recv(timeout=0.5)
            if msg is None:
                continue

            # 软件层二次过滤，防止部分驱动忽略硬件过滤器
            if msg.arbitration_id != TARGET_CAN_ID or msg.is_extended_id:
                continue

            rx_count += 1
            now = time.monotonic()
            if args.interval > 0 and (now - last_print_time) < args.interval:
                continue
            last_print_time = now

            timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            raw_hex = format_data(msg.data)
            parsed = parse_0x22b(msg.data, byteorder=args.byteorder, signed=signed)

            if parsed is None:
                print(
                    f"[{timestamp}] ID=0x{msg.arbitration_id:03X} "
                    f"DLC={msg.dlc} DATA=[{raw_hex}] | 数据长度不足 8 字节"
                )
                continue

            print(
                f"[{timestamp}] ID=0x{msg.arbitration_id:03X} "
                f"DATA=[{raw_hex}] | "
                f"模式={parsed['mode_text']}({parsed['mode_raw']}) | "
                f"车速={parsed['speed_mps']:.2f} m/s ({parsed['speed_kmh']:.2f} km/h) | "
                f"电机转速={parsed['motor_rpm']} rpm | "
                f"计数器={parsed['counter']} | "
                f"校验和=0x{parsed['checksum']:02X}"
            )

    except KeyboardInterrupt:
        print(f"\n收到退出信号，累计接收 0x{TARGET_CAN_ID:03X} 共 {rx_count} 帧。")
    except can.CanError as exc:
        print(f"CAN 通信错误：{exc}")
    finally:
        if bus is not None:
            bus.shutdown()
            print("CAN 设备已关闭。")


if __name__ == "__main__":
    main()
