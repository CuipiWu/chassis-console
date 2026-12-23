#!/usr/bin/env python3
"""终端 3：转向控制客户端（仅发送 0x11A 转向指令到 can_chassis_monitor.py）。"""

import json
import socket


UDP_SERVER = ("127.0.0.1", 8765)
MAX_STEER_DEG = 400
STEER_GEAR_RATIO = 12.0
MAX_WHEEL_DEG = MAX_STEER_DEG / STEER_GEAR_RATIO
MIN_RATE_DEG_S = 50
MAX_RATE_DEG_S = 180
REQUEST_TIMEOUT_S = 2.0


def send_request(sock, payload):
    payload["module"] = "steer"
    try:
        sock.sendto(json.dumps(payload, ensure_ascii=False).encode("utf-8"), UDP_SERVER)
        raw, _ = sock.recvfrom(2048)
        return json.loads(raw.decode("utf-8"))
    except socket.timeout:
        return {"ok": False, "message": "等待 can_chassis_monitor.py 回复超时，请确认终端 1 正在运行"}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "message": f"UDP 通信失败：{exc}"}


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(REQUEST_TIMEOUT_S)

    print("=" * 64)
    print("终端 3：转向控制终端 (仅发送 0x11A)")
    print(f"网关地址：{UDP_SERVER[0]}:{UDP_SERVER[1]} | 方向盘限幅：-{MAX_STEER_DEG}~+{MAX_STEER_DEG}°（前轮约 ±{MAX_WHEEL_DEG:.1f}°，正左负右）")
    print("指令说明：")
    print(f"  <-{MAX_STEER_DEG}~+{MAX_STEER_DEG}>  直接设置方向盘转角 (deg)，如 120(左), -120(右)")
    print(f"  w <角度>     按前轮转角换算发送（传动比 {STEER_GEAR_RATIO:.0f}:1），如 w 10(前轮左10°), w -10(前轮右10°)")
    print("  center       平滑回中 (0 deg)")
    print(f"  rate <值>    设置轻缓角速度 ({MIN_RATE_DEG_S}~{MAX_RATE_DEG_S} deg/s，默认 100)")
    print("  disable      禁用转向控制")
    print("  status       查询当前转向发送状态")
    print("  q            退出（自动禁用转向）")
    print("=" * 64)

    try:
        while True:
            try:
                cmd = input("steer(0x11A)> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                cmd = "q"

            if not cmd:
                continue

            if cmd in {"q", "quit", "exit"}:
                res = send_request(sock, {"action": "disable"})
                print(res.get("message", res))
                print("转向控制终端已退出。")
                break

            if cmd == "disable":
                res = send_request(sock, {"action": "disable"})
                print(res.get("message", res))
                continue

            if cmd == "center":
                res = send_request(sock, {"action": "set_angle", "angle_deg": 0})
                print(res.get("message", res))
                continue

            if cmd == "status":
                res = send_request(sock, {"action": "status"})
                if res.get("ok"):
                    print(
                        f"使能={res['enabled']} | 目标转角={res['target_deg']:+.1f} deg | "
                        f"当前斜坡输出={res['current_deg']:+.1f} deg | "
                        f"角速度={res['rate_deg_s']} deg/s | 累计发送={res['tx_count']} 帧"
                    )
                else:
                    print(res.get("message", res))
                continue

            if cmd.startswith("w "):
                try:
                    wheel_deg = float(cmd.split()[1])
                except (IndexError, ValueError):
                    print(f"用法：w <-{MAX_WHEEL_DEG:.1f}~+{MAX_WHEEL_DEG:.1f}>（前轮转角 deg）")
                    continue
                if not -MAX_WHEEL_DEG - 0.1 <= wheel_deg <= MAX_WHEEL_DEG + 0.1:
                    print(f"超出前轮转角限幅，请输入 -{MAX_WHEEL_DEG:.1f}~+{MAX_WHEEL_DEG:.1f} deg。")
                    continue
                steer_deg = max(-MAX_STEER_DEG, min(MAX_STEER_DEG, int(round(wheel_deg * STEER_GEAR_RATIO))))
                res = send_request(sock, {"action": "set_angle", "angle_deg": steer_deg})
                print(f"(前轮 {wheel_deg:+.1f}° -> 方向盘 {steer_deg:+d}°) {res.get('message', res)}")
                continue

            if cmd.startswith("rate "):
                try:
                    rate = int(cmd.split()[1])
                except (IndexError, ValueError):
                    print(f"用法：rate <{MIN_RATE_DEG_S}~{MAX_RATE_DEG_S}>")
                    continue
                if not MIN_RATE_DEG_S <= rate <= MAX_RATE_DEG_S:
                    print(f"角速度安全限幅为 {MIN_RATE_DEG_S}~{MAX_RATE_DEG_S} deg/s。")
                    continue
                res = send_request(sock, {"action": "set_rate", "rate_deg_s": rate})
                print(res.get("message", res))
                continue

            try:
                angle = int(cmd)
            except ValueError:
                print(f"请输入 -{MAX_STEER_DEG}~+{MAX_STEER_DEG} 整数转角，或 center / rate / disable / status / q。")
                continue

            if not -MAX_STEER_DEG <= angle <= MAX_STEER_DEG:
                print(f"超出安全限幅，请输入 -{MAX_STEER_DEG}~+{MAX_STEER_DEG} deg。")
                continue

            res = send_request(sock, {"action": "set_angle", "angle_deg": angle})
            print(res.get("message", res))
    finally:
        sock.close()


if __name__ == "__main__":
    main()
