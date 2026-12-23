#!/usr/bin/env python3
"""终端 2：制动控制客户端（仅发送 0x13A 制动指令到 can_chassis_monitor.py）。"""

import json
import socket


UDP_SERVER = ("127.0.0.1", 8765)
MAX_BRAKE_BAR = 30
REQUEST_TIMEOUT_S = 2.0


def send_request(sock, payload):
    payload["module"] = "brake"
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

    print("=" * 60)
    print("终端 2：制动控制终端 (仅发送 0x13A)")
    print(f"网关地址：{UDP_SERVER[0]}:{UDP_SERVER[1]} | 压力软限幅：0~{MAX_BRAKE_BAR} bar（斜坡缓升缓降）")
    print("指令说明：")
    print(f"  <0~{MAX_BRAKE_BAR}>   设置目标制动压力 (bar)，例如输入 10")
    print("  disable  禁用制动并泄压归零")
    print("  status   查询当前制动发送状态")
    print("  q        退出（自动禁用制动）")
    print("=" * 60)

    try:
        while True:
            try:
                cmd = input("brake(0x13A)> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                cmd = "q"

            if not cmd:
                continue

            if cmd in {"q", "quit", "exit"}:
                res = send_request(sock, {"action": "disable"})
                print(res.get("message", res))
                print("制动控制终端已退出。")
                break

            if cmd == "disable":
                res = send_request(sock, {"action": "disable"})
                print(res.get("message", res))
                continue

            if cmd == "status":
                res = send_request(sock, {"action": "status"})
                if res.get("ok"):
                    print(
                        f"使能={res['enabled']} | 目标压力={res['target_bar']} bar | "
                        f"当前斜坡输出={res['current_bar']} bar | 累计发送={res['tx_count']} 帧"
                    )
                else:
                    print(res.get("message", res))
                continue

            try:
                pressure = int(cmd)
            except ValueError:
                print(f"请输入 0~{MAX_BRAKE_BAR} 的整数压力，或输入 disable / status / q。")
                continue

            if not 0 <= pressure <= MAX_BRAKE_BAR:
                print(f"超出安全限幅，请输入 0~{MAX_BRAKE_BAR} bar。")
                continue

            res = send_request(sock, {"action": "set_pressure", "pressure_bar": pressure})
            print(res.get("message", res))
    finally:
        sock.close()


if __name__ == "__main__":
    main()
