#!/usr/bin/env python3
"""终端 4：驱动控制客户端（仅发送 0x12A 驱动与档位指令到 can_chassis_monitor.py）。"""

import json
import socket


UDP_SERVER = ("127.0.0.1", 8765)
MAX_DRIVE_RPM = 500
RPM_TO_MPS = 0.004282 / 3.6
MAX_SPEED_MPS = MAX_DRIVE_RPM * RPM_TO_MPS
REQUEST_TIMEOUT_S = 2.0

GEAR_MAP = {"n": 0, "d": 1, "r": 2}


def send_request(sock, payload):
    payload["module"] = "drive"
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

    print("=" * 68)
    print("终端 4：驱动控制终端 (仅发送 0x12A + 档位切换)")
    print(f"网关地址：{UDP_SERVER[0]}:{UDP_SERVER[1]}")
    print(f"安全软限幅：0~{MAX_DRIVE_RPM} rpm（约 0~{MAX_SPEED_MPS:.2f} m/s），平滑斜坡 +150/-400 rpm/s")
    print("指令说明：")
    print("  gear d / gear r / gear n   切换档位（默认 N 档，需在 0 rpm 时切换）")
    print(f"  <0~{MAX_DRIVE_RPM}>                    设置目标电机转速 (rpm)，例如 150")
    print(f"  v <0~{MAX_SPEED_MPS:.2f}>               按目标车速 (m/s) 自动换算 rpm，例如 v 0.2")
    print("  stop                       平滑减速至 0 rpm")
    print("  disable                    立即归零禁用驱动并切回 N 档")
    print("  status                     查询当前驱动发送状态")
    print("  q                          退出（自动归零禁用并切回 N 档）")
    print("=" * 68)

    try:
        while True:
            try:
                cmd = input("drive(0x12A)> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                cmd = "q"

            if not cmd:
                continue

            if cmd in {"q", "quit", "exit"}:
                res = send_request(sock, {"action": "disable"})
                print(res.get("message", res))
                print("驱动控制终端已退出。")
                break

            if cmd == "disable":
                res = send_request(sock, {"action": "disable"})
                print(res.get("message", res))
                continue

            if cmd == "stop":
                res = send_request(sock, {"action": "set_rpm", "rpm": 0})
                print(res.get("message", res))
                continue

            if cmd == "status":
                res = send_request(sock, {"action": "status"})
                if res.get("ok"):
                    print(
                        f"使能={res['enabled']} | 档位={res['gear']} | "
                        f"目标转速={res['target_rpm']} rpm | 当前斜坡输出={res['current_rpm']} rpm "
                        f"(约 {res['est_speed_mps']:.2f} m/s) | 累计发送={res['tx_count']} 帧"
                    )
                else:
                    print(res.get("message", res))
                continue

            if cmd.startswith("gear "):
                parts = cmd.split()
                if len(parts) != 2 or parts[1] not in GEAR_MAP:
                    print("用法：gear n / gear d / gear r")
                    continue
                res = send_request(sock, {"action": "set_gear", "gear": GEAR_MAP[parts[1]]})
                print(res.get("message", res))
                continue

            if cmd.startswith("v "):
                parts = cmd.split()
                try:
                    speed_mps = float(parts[1])
                except (IndexError, ValueError):
                    print(f"用法：v <0~{MAX_SPEED_MPS:.2f}>（单位 m/s）")
                    continue
                if not 0.0 <= speed_mps <= MAX_SPEED_MPS + 1e-6:
                    print(f"超出安全限幅，请输入 0~{MAX_SPEED_MPS:.2f} m/s。")
                    continue
                rpm = min(MAX_DRIVE_RPM, int(round(speed_mps / RPM_TO_MPS)))
                res = send_request(sock, {"action": "set_rpm", "rpm": rpm})
                print(res.get("message", res))
                continue

            try:
                rpm = int(cmd)
            except ValueError:
                print(f"请输入 0~{MAX_DRIVE_RPM} 整数 rpm，或 gear d/r/n / v <m/s> / stop / disable / status / q。")
                continue

            if not 0 <= rpm <= MAX_DRIVE_RPM:
                print(f"超出安全限幅，请输入 0~{MAX_DRIVE_RPM} rpm（约 0~{MAX_SPEED_MPS:.2f} m/s）。")
                continue

            res = send_request(sock, {"action": "set_rpm", "rpm": rpm})
            print(res.get("message", res))
    finally:
        sock.close()


if __name__ == "__main__":
    main()
