"""制动控制客户端：通过本机 UDP 向 can_0x13a_control.py 发送指令。"""

import json
import socket


UDP_SERVER = ("127.0.0.1", 8765)
MAX_PRESSURE_BAR = 30
REQUEST_TIMEOUT_S = 2.0


def send_request(sock, payload):
    """发送 JSON 指令，并等待监听程序回复。"""

    try:

        sock.sendto(
            json.dumps(payload).encode("utf-8"),
            UDP_SERVER
        )

        raw, _ = sock.recvfrom(2048)

        return json.loads(raw.decode("utf-8"))

    except socket.timeout:

        return {
            "ok": False,
            "message": (
                "等待 can_0x13a_control.py 回复超时；"
                "请确认终端1正在运行"
            )
        }

    except (
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError
    ) as exc:

        return {
            "ok": False,
            "message": f"UDP 通信失败：{exc}"
        }


def main():

    sock = socket.socket(
        socket.AF_INET,
        socket.SOCK_DGRAM
    )

    sock.settimeout(REQUEST_TIMEOUT_S)

    print("制动控制终端已启动")
    print("本程序不直接打开 CANalyst-II")

    print(
        f"控制服务器："
        f"{UDP_SERVER[0]}:{UDP_SERVER[1]}"
    )

    print(
        "输入整数压力并按 Enter；"
        "disable=禁用；status=状态；q=退出"
    )

    print(
        f"当前软件压力限制："
        f"0~{MAX_PRESSURE_BAR} bar"
    )

    try:

        while True:

            try:
                command = input("brake> ").strip().lower()

            except (EOFError, KeyboardInterrupt):
                command = "q"

            if not command:
                continue

            # 退出
            if command in {"q", "quit", "exit"}:

                result = send_request(
                    sock,
                    {"action": "disable"}
                )

                print(result.get("message", result))

                print(
                    "制动控制终端退出；"
                    "CAN 监听终端继续运行。"
                )

                break

            # 禁用制动
            if command == "disable":

                result = send_request(
                    sock,
                    {"action": "disable"}
                )

                print(result.get("message", result))

                continue

            # 查询状态
            if command == "status":

                result = send_request(
                    sock,
                    {"action": "status"}
                )

                if result.get("ok"):

                    print(
                        f"控制使能={result.get('enabled')} | "
                        f"目标压力={result.get('pressure_bar')} bar | "
                        f"累计发送={result.get('tx_count')} 帧"
                    )

                else:

                    print(result.get("message", result))

                continue

            # 输入压力
            try:

                pressure = int(command)

            except ValueError:

                print(
                    "请输入整数压力，例如 10；"
                    "或输入 disable、status、q。"
                )

                continue

            if not 0 <= pressure <= MAX_PRESSURE_BAR:

                print(
                    f"请输入 0~{MAX_PRESSURE_BAR} bar。"
                )

                continue

            result = send_request(
                sock,
                {
                    "action": "set_pressure",
                    "pressure_bar": pressure
                }
            )

            print(result.get("message", result))

    finally:

        sock.close()


if __name__ == "__main__":
    main()