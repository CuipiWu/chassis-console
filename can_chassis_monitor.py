#!/usr/bin/env python3
"""
终端 1：实训小车 CAN 线控统一网关与 B 类状态实时监听
- 唯一直接打开 CANalyst-II 的进程（通道 1，500 kbps）
- 实时解析并打印 B 类反馈报文：0x20B(整车)、0x21B(转向)、0x22B(驱动)、0x23B(制动)、0x24B(灯光)
- 10 ms 独立发送线程：持续发送 0x10A 自动驾驶心跳（Byte6 0~255 滚动），
  并接收来自控制终端 / Qt6 UI（UDP 127.0.0.1:8765）的指令，经平滑斜坡缓冲与安全限幅后
  周期发送 0x11A(转向)、0x12A(驱动)、0x13A(制动)、0x14A(灯光喇叭)。
- 以 20 Hz 向 127.0.0.1:8766 推送 JSON 遥测数据，供 Qt6 可视化座舱实时展示。
"""

import collections
import json
import socket
import threading
import time
from datetime import datetime

import can


# ==================== CAN 基础配置 ====================
CAN_INTERFACE = "canalystii"
CAN_CHANNEL = 1
CAN_BITRATE = 500000

# B 类状态监听 ID
STATUS_IDS = {0x20B, 0x21B, 0x22B, 0x23B, 0x24B}

# A 类控制 ID
VEH_CTRL_ID = 0x10A
STEER_CTRL_ID = 0x11A
DRIVE_CTRL_ID = 0x12A
BRAKE_CTRL_ID = 0x13A
LIGHT_CTRL_ID = 0x14A

SEND_PERIOD_S = 0.010  # 10 ms 周期

# ==================== 默认安全软限幅与斜坡缓冲 ====================
MAX_BRAKE_BAR = 30
BRAKE_RAMP_BAR_PER_S = 20.0

MAX_STEER_DEG = 200
STEER_GEAR_RATIO = 12.0
MIN_STEER_RATE_DEG_S = 50
MAX_STEER_RATE_DEG_S = 180
DEFAULT_STEER_RATE_DEG_S = 100
STEER_RAMP_DEG_PER_S = 60.0

MAX_DRIVE_RPM = 500
DRIVE_RAMP_UP_RPM_PER_S = 150.0
DRIVE_RAMP_DOWN_RPM_PER_S = 400.0
RPM_TO_KMH = 0.004282
RPM_TO_MPS = RPM_TO_KMH / 3.6

# 协议硬上限（动态调整安全参数时不可突破）
HARD_MAX_BRAKE_BAR = 50
HARD_MAX_STEER_DEG = 200
HARD_MAX_STEER_RATE = 360
HARD_MAX_DRIVE_RPM = 1500

# 本机 UDP 通信端口
UDP_HOST = "127.0.0.1"
UDP_CMD_PORT = 8765
UDP_TELEMETRY_PORT = 8766
TELEMETRY_PERIOD_S = 0.050  # 20 Hz 推送给 Qt6 UI

DISPLAY_INTERVAL_S = 0.5
SUMMARY_INTERVAL_S = 2.0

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

GEAR_NAMES = {0: "N档", 1: "D档", 2: "R档", 3: "P档"}


def format_data(data):
    return " ".join(f"{b:02X}" for b in data)


def ramp_value(current, target, up_rate, down_rate, dt):
    """按上升/下降斜率对标量值做平滑缓冲。"""
    diff = target - current
    if abs(diff) < 1e-6:
        return float(target)
    if diff > 0:
        return min(float(target), current + up_rate * dt)
    return max(float(target), current - down_rate * dt)


def decode_steer_angle(raw_u16):
    """按协议解码方向盘转角：左转 0~200(中位0)，右转 65535~65335(中位65535)。"""
    if raw_u16 <= 32767:
        return raw_u16
    return -(65535 - raw_u16)


def encode_steer_angle(angle_deg, max_deg=MAX_STEER_DEG):
    """按协议编码方向盘转角：左转 0~200(中位0)，右转 65535~65335(中位65535)。"""
    angle_clamped = max(-max_deg, min(max_deg, int(round(angle_deg))))
    if angle_clamped >= 0:
        return angle_clamped
    return 65535 - abs(angle_clamped)


# ==================== B 类反馈报文解析 ====================

def parse_0x20b_dict(data):
    if len(data) < 7:
        return None
    mode_raw = data[0] & 0x03
    gear_raw = (data[0] >> 2) & 0x03
    fault_raw = data[1]
    batt_v = int.from_bytes(data[2:4], byteorder="big", signed=False)
    batt_soc = int.from_bytes(data[4:6], byteorder="big", signed=False)
    cnt = data[6]
    return {
        "mode": mode_raw,
        "mode_text": {1: "遥控驾驶", 3: "自动驾驶"}.get(mode_raw, f"未知({mode_raw})"),
        "gear": gear_raw,
        "gear_text": GEAR_NAMES.get(gear_raw, f"未知({gear_raw})"),
        "fault": fault_raw,
        "fault_text": VEH_FAULT_MAP.get(fault_raw, f"未知故障({fault_raw})"),
        "batt_v": batt_v,
        "soc": batt_soc,
        "cnt": cnt,
        "raw": format_data(data),
    }


def parse_0x20b_veh(data):
    d = parse_0x20b_dict(data)
    if d is None:
        return None
    return (
        f"[整车0x20B] 模式={d['mode_text']}({d['mode']}) | 档位={d['gear_text']} | "
        f"故障={d['fault_text']}({d['fault']}) | 电压={d['batt_v']}V | SOC={d['soc']}% | cnt={d['cnt']}"
    )


def parse_0x21b_dict(data, gear_ratio=STEER_GEAR_RATIO):
    if len(data) < 7:
        return None
    raw_u16 = int.from_bytes(data[0:2], byteorder="big", signed=False)
    angle_deg = decode_steer_angle(raw_u16)
    wheel_deg = angle_deg / gear_ratio
    rate_deg_s = (data[2] << 4) | ((data[3] >> 4) & 0x0F)
    mode_raw = data[4] & 0x03
    fault_raw = (data[4] >> 2) & 0x0F
    cnt = data[6]
    return {
        "mode": mode_raw,
        "mode_text": {0: "手动", 1: "自动"}.get(mode_raw, f"未知({mode_raw})"),
        "angle_deg": angle_deg,
        "raw_u16": raw_u16,
        "wheel_deg": round(wheel_deg, 2),
        "rate_deg_s": rate_deg_s,
        "fault": fault_raw,
        "cnt": cnt,
        "raw": format_data(data),
    }


def parse_0x21b_steer(data, gear_ratio=STEER_GEAR_RATIO):
    d = parse_0x21b_dict(data, gear_ratio)
    if d is None:
        return None
    direction = "左" if d["angle_deg"] > 0 else ("右" if d["angle_deg"] < 0 else "中")
    fault_text = {0: "无故障", 1: "故障"}.get(d["fault"], f"未知({d['fault']})")
    return (
        f"[转向0x21B] 模式={d['mode_text']}({d['mode']}) | 方向盘={d['angle_deg']:+d}°({direction}, raw={d['raw_u16']}) | "
        f"估算前轮≈{d['wheel_deg']:+.1f}° | 角速度={d['rate_deg_s']}°/s | 故障={fault_text} | cnt={d['cnt']}"
    )


def parse_0x22b_dict(data):
    if len(data) < 7:
        return None
    mode_raw = data[0] & 0x03
    fault_raw = (data[0] >> 2) & 0x03
    speed_mps = int.from_bytes(data[2:4], byteorder="big", signed=False) * 0.01
    motor_rpm = int.from_bytes(data[4:6], byteorder="big", signed=False)
    cnt = data[6]
    return {
        "mode": mode_raw,
        "mode_text": {0: "手动", 1: "自动"}.get(mode_raw, f"未知({mode_raw})"),
        "fault": fault_raw,
        "speed_mps": round(speed_mps, 3),
        "speed_kmh": round(speed_mps * 3.6, 2),
        "motor_rpm": motor_rpm,
        "cnt": cnt,
        "raw": format_data(data),
    }


def parse_0x22b_drive(data):
    d = parse_0x22b_dict(data)
    if d is None:
        return None
    fault_text = {0: "无故障", 1: "故障"}.get(d["fault"], f"未知({d['fault']})")
    return (
        f"[驱动0x22B] 模式={d['mode_text']}({d['mode']}) | 实际车速={d['speed_mps']:.2f} m/s ({d['speed_kmh']:.2f} km/h) | "
        f"电机转速={d['motor_rpm']} rpm | 故障={fault_text} | cnt={d['cnt']}"
    )


def parse_0x23b_dict(data):
    if len(data) < 7:
        return None
    mode_raw = data[0] & 0x03
    pressure_bar = data[2]
    fault_raw = data[3] & 0x0F
    brake_light = data[4] & 0x01
    cnt = data[6]
    return {
        "mode": mode_raw,
        "mode_text": {0: "手动", 1: "自动"}.get(mode_raw, f"状态({mode_raw})"),
        "pressure_bar": pressure_bar,
        "fault": fault_raw,
        "light": brake_light,
        "cnt": cnt,
        "raw": format_data(data),
    }


def parse_0x23b_brake(data):
    d = parse_0x23b_dict(data)
    if d is None:
        return None
    fault_text = {0: "无故障", 1: "故障"}.get(d["fault"], f"未知({d['fault']})")
    light_text = "点亮" if d["light"] else "熄灭"
    return (
        f"[制动0x23B] 模式={d['mode_text']}({d['mode']}) | 实际压力={d['pressure_bar']} bar | "
        f"故障={fault_text} | 制动灯={light_text} | cnt={d['cnt']}"
    )


def parse_0x24b_dict(data):
    if len(data) < 7:
        return None
    turn_raw = data[0] & 0x03
    beam_raw = (data[0] >> 2) & 0x03
    horn_raw = (data[0] >> 5) & 0x01
    cnt = data[6]
    return {
        "turn": turn_raw,
        "beam": beam_raw,
        "horn": horn_raw,
        "cnt": cnt,
        "raw": format_data(data),
    }


# ==================== A 类控制报文组装 ====================

def build_0x10a_veh(mode, gear, counter, turn_light_epb_mode=0):
    data = bytearray(8)
    data[0] = (mode & 0x03) | ((gear & 0x03) << 2)
    data[2] = turn_light_epb_mode & 0x01
    data[6] = counter & 0xFF
    data[7] = 0x00
    return bytes(data)


def build_0x11a_steer(enable, angle_deg, rate_deg_s, counter, max_deg=MAX_STEER_DEG, max_rate=MAX_STEER_RATE_DEG_S):
    raw_u16 = encode_steer_angle(angle_deg, max_deg=max_deg)
    rate_clamped = max(MIN_STEER_RATE_DEG_S, min(max_rate, int(round(rate_deg_s))))
    data = bytearray(8)
    data[0] = 0x01 if enable else 0x00
    data[1:3] = raw_u16.to_bytes(2, byteorder="big", signed=False)
    data[4] = (rate_clamped >> 8) & 0x0F
    data[5] = rate_clamped & 0xFF
    data[6] = counter & 0x0F
    data[7] = 0x00
    return bytes(data)


def build_0x12a_drive(enable, motor_rpm, counter, max_rpm=MAX_DRIVE_RPM):
    rpm_clamped = max(0, min(max_rpm, int(round(motor_rpm))))
    data = bytearray(8)
    data[0] = 0x04 if enable else 0x00
    data[4:6] = rpm_clamped.to_bytes(2, byteorder="big", signed=False)
    data[6] = counter & 0x0F
    data[7] = 0x00
    return bytes(data)


def build_0x13a_brake(enable, pressure_bar, counter, max_bar=MAX_BRAKE_BAR):
    bar_clamped = max(0, min(max_bar, int(round(pressure_bar))))
    data = bytearray(8)
    data[0] = 0x01 if enable else 0x00
    data[5] = bar_clamped
    data[6] = counter & 0x0F
    data[7] = 0x00
    return bytes(data)


def build_0x14a_light(turn_light, beam_light, horn, counter):
    data = bytearray(8)
    data[0] = (turn_light & 0x03) | ((beam_light & 0x03) << 2) | ((horn & 0x01) << 5)
    data[6] = counter & 0x0F
    data[7] = 0x00
    return bytes(data)


# ==================== UDP 指令路由与安全互锁 ====================

def send_udp_reply(udp_sock, address, payload):
    try:
        udp_sock.sendto(json.dumps(payload, ensure_ascii=False).encode("utf-8"), address)
    except OSError as exc:
        print(f"[UDP] 回复失败：{exc}")


def handle_udp_command(udp_sock, state, state_lock):
    while True:
        try:
            raw, address = udp_sock.recvfrom(4096)
        except BlockingIOError:
            return

        try:
            cmd = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            send_udp_reply(udp_sock, address, {"ok": False, "message": "指令不是有效 JSON"})
            continue

        module = cmd.get("module")
        action = cmd.get("action")

        # ---------- 1. 制动控制 (0x13A) ----------
        if module == "brake":
            if action == "set_pressure":
                pressure = cmd.get("pressure_bar")
                if isinstance(pressure, bool) or not isinstance(pressure, (int, float)):
                    send_udp_reply(udp_sock, address, {"ok": False, "message": "压力必须是数字"})
                    continue
                with state_lock:
                    max_bar = state["limits"]["max_brake_bar"]
                    ramp_bar = state["limits"]["brake_ramp"]
                pressure = int(round(pressure))
                if not 0 <= pressure <= max_bar:
                    send_udp_reply(udp_sock, address, {"ok": False, "message": f"制动压力限幅为 0~{max_bar} bar"})
                    continue

                with state_lock:
                    state["brake_enabled"] = True
                    state["brake_target_bar"] = float(pressure)
                    state["brake_disable_pending"] = False
                    if pressure > 0 and (state["drive_enabled"] or state["drive_target_rpm"] > 0):
                        state["drive_target_rpm"] = 0.0
                        state["drive_current_rpm"] = 0.0
                        state["drive_enabled"] = False
                        state["drive_disable_pending"] = True

                send_udp_reply(
                    udp_sock, address,
                    {"ok": True, "message": f"[制动] 目标压力={pressure} bar（斜坡 {ramp_bar:.0f} bar/s）"},
                )

            elif action == "disable":
                with state_lock:
                    state["brake_target_bar"] = 0.0
                    state["brake_current_bar"] = 0.0
                    state["brake_enabled"] = False
                    state["brake_disable_pending"] = True
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[制动] 已禁用并泄压归零"})

            elif action == "status":
                with state_lock:
                    reply = {
                        "ok": True,
                        "enabled": state["brake_enabled"],
                        "target_bar": round(state["brake_target_bar"], 1),
                        "current_bar": round(state["brake_current_bar"], 1),
                        "tx_count": state["brake_tx_count"],
                    }
                send_udp_reply(udp_sock, address, reply)
            else:
                send_udp_reply(udp_sock, address, {"ok": False, "message": "未知制动指令"})
            continue

        # ---------- 2. 转向控制 (0x11A) ----------
        if module == "steer":
            if action == "set_angle":
                angle = cmd.get("angle_deg")
                if isinstance(angle, bool) or not isinstance(angle, (int, float)):
                    send_udp_reply(udp_sock, address, {"ok": False, "message": "转角必须是数字"})
                    continue
                with state_lock:
                    max_deg = state["limits"]["max_steer_deg"]
                    ramp_deg = state["limits"]["steer_ramp"]
                angle = int(round(angle))
                if not -max_deg <= angle <= max_deg:
                    send_udp_reply(udp_sock, address, {"ok": False, "message": f"转角限幅为 -{max_deg}~+{max_deg} deg"})
                    continue

                with state_lock:
                    if state["gear"] == 3:
                        send_udp_reply(udp_sock, address, {"ok": False, "message": "[P档锁止] 当前为 P 驻车档，禁止控制转向"})
                        continue
                    if not state["steer_enabled"]:
                        state["steer_current_deg"] = float(state["actual_steer_deg"])
                    state["steer_enabled"] = True
                    state["steer_target_deg"] = float(angle)
                    state["steer_disable_pending"] = False
                    rate = state["steer_rate_deg_s"]

                send_udp_reply(
                    udp_sock, address,
                    {"ok": True, "message": f"[转向] 目标转角={angle:+d}°，角速度={rate}°/s（斜坡 {ramp_deg:.0f}°/s）"},
                )

            elif action == "set_rate":
                rate = cmd.get("rate_deg_s")
                if isinstance(rate, bool) or not isinstance(rate, (int, float)):
                    send_udp_reply(udp_sock, address, {"ok": False, "message": "角速度必须是数字"})
                    continue
                with state_lock:
                    max_rate = state["limits"]["max_steer_rate"]
                rate = int(round(rate))
                if not MIN_STEER_RATE_DEG_S <= rate <= max_rate:
                    send_udp_reply(udp_sock, address, {"ok": False, "message": f"角速度限幅为 {MIN_STEER_RATE_DEG_S}~{max_rate} deg/s"})
                    continue
                with state_lock:
                    state["steer_rate_deg_s"] = rate
                    state["limits"]["steer_ramp"] = float(rate)
                send_udp_reply(udp_sock, address, {"ok": True, "message": f"[转向] 角速度已设为 {rate} deg/s"})

            elif action == "disable":
                with state_lock:
                    state["steer_enabled"] = False
                    state["steer_disable_pending"] = True
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[转向] 已禁用转向控制"})

            elif action == "status":
                with state_lock:
                    reply = {
                        "ok": True,
                        "enabled": state["steer_enabled"],
                        "target_deg": round(state["steer_target_deg"], 1),
                        "current_deg": round(state["steer_current_deg"], 1),
                        "rate_deg_s": state["steer_rate_deg_s"],
                        "tx_count": state["steer_tx_count"],
                    }
                send_udp_reply(udp_sock, address, reply)
            else:
                send_udp_reply(udp_sock, address, {"ok": False, "message": "未知转向指令"})
            continue

        # ---------- 3. 驱动控制 (0x12A + 0x10A 档位) ----------
        if module == "drive":
            if action == "set_gear":
                gear = cmd.get("gear")
                if gear not in (0, 1, 2, 3):
                    send_udp_reply(udp_sock, address, {"ok": False, "message": "档位仅支持 0(N) / 1(D) / 2(R) / 3(P)"})
                    continue
                with state_lock:
                    # 换档优先级高于 D/R 驱动：换档时立即切断当前驱动输出并切换档位
                    if state["gear"] != gear or gear in (0, 3):
                        state["drive_target_rpm"] = 0.0
                        state["drive_current_rpm"] = 0.0
                        if state["drive_enabled"]:
                            state["drive_enabled"] = False
                            state["drive_disable_pending"] = True
                    # P 档锁止：同时禁用转向控制
                    if gear == 3 and state["steer_enabled"]:
                        state["steer_enabled"] = False
                        state["steer_disable_pending"] = True
                    state["gear"] = gear
                send_udp_reply(udp_sock, address, {"ok": True, "message": f"[换档优先] 已切换为 {GEAR_NAMES[gear]}"})

            elif action == "set_rpm":
                rpm = cmd.get("rpm")
                if isinstance(rpm, bool) or not isinstance(rpm, (int, float)):
                    send_udp_reply(udp_sock, address, {"ok": False, "message": "转速必须是数字"})
                    continue
                with state_lock:
                    max_rpm = state["limits"]["max_drive_rpm"]
                    ramp_up = state["limits"]["drive_ramp_up"]
                    ramp_dn = state["limits"]["drive_ramp_down"]
                rpm = int(round(rpm))
                if not 0 <= rpm <= max_rpm:
                    send_udp_reply(
                        udp_sock, address,
                        {"ok": False, "message": f"安全限幅：转速必须在 0~{max_rpm} rpm（约 0~{max_rpm * RPM_TO_MPS:.2f} m/s）"},
                    )
                    continue

                with state_lock:
                    if state["gear"] == 3 and rpm > 0:
                        send_udp_reply(udp_sock, address, {"ok": False, "message": "[P档锁止] 当前为 P 驻车档，禁止控制驱动和转向"})
                        continue
                    if state["gear"] == 0 and rpm > 0:
                        send_udp_reply(udp_sock, address, {"ok": False, "message": "[N档禁驱] 当前为 N 空档，不可控制驱动（请先挂 D 或 R 档）"})
                        continue
                    if rpm > 0 and (state["brake_enabled"] and state["brake_target_bar"] > 0):
                        send_udp_reply(udp_sock, address, {"ok": False, "message": "制动正在施加压力，请先释放制动后再加速"})
                        continue
                    state["drive_enabled"] = True
                    state["drive_target_rpm"] = float(rpm)
                    state["drive_disable_pending"] = False
                    gear_name = GEAR_NAMES[state["gear"]]

                send_udp_reply(
                    udp_sock, address,
                    {"ok": True, "message": f"[驱动] {gear_name} 目标={rpm} rpm ({rpm * RPM_TO_MPS:.2f} m/s)，斜坡 +{ramp_up:.0f}/-{ramp_dn:.0f}"},
                )

            elif action == "disable":
                with state_lock:
                    state["drive_target_rpm"] = 0.0
                    state["drive_current_rpm"] = 0.0
                    state["drive_enabled"] = False
                    state["drive_disable_pending"] = True
                    state["gear"] = 0
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[驱动] 已归零禁用驱动并切回 N 档"})

            elif action == "status":
                with state_lock:
                    reply = {
                        "ok": True,
                        "enabled": state["drive_enabled"],
                        "gear": GEAR_NAMES[state["gear"]],
                        "target_rpm": round(state["drive_target_rpm"], 1),
                        "current_rpm": round(state["drive_current_rpm"], 1),
                        "est_speed_mps": round(state["drive_current_rpm"] * RPM_TO_MPS, 3),
                        "tx_count": state["drive_tx_count"],
                    }
                send_udp_reply(udp_sock, address, reply)
            else:
                send_udp_reply(udp_sock, address, {"ok": False, "message": "未知驱动指令"})
            continue

        # ---------- 4. 灯光与喇叭控制 (0x14A) ----------
        if module == "light":
            if action == "set":
                with state_lock:
                    if "turn_light" in cmd and cmd["turn_light"] in (0, 1, 2, 3):
                        state["light_turn"] = int(cmd["turn_light"])
                    if "beam_light" in cmd and cmd["beam_light"] in (0, 1, 2):
                        state["light_beam"] = int(cmd["beam_light"])
                    if "horn" in cmd and cmd["horn"] in (0, 1):
                        state["light_horn"] = int(cmd["horn"])
                    state["light_enabled"] = True
                    state["turn_light_epb_mode"] = 1
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[灯光] 控制状态已更新"})
            elif action == "disable":
                with state_lock:
                    state["light_turn"] = 0
                    state["light_beam"] = 0
                    state["light_horn"] = 0
                    state["turn_light_epb_mode"] = 0
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[灯光] 已关闭全部灯光与喇叭"})
            else:
                send_udp_reply(udp_sock, address, {"ok": False, "message": "未知灯光指令"})
            continue

        # ---------- 5. 系统急停 / 全释放 / 动态安全限幅 ----------
        if module == "system":
            if action == "estop":
                estop_bar = int(cmd.get("brake_bar", 20))
                with state_lock:
                    estop_bar = max(0, min(state["limits"]["max_brake_bar"], estop_bar))
                    state["drive_target_rpm"] = 0.0
                    state["drive_current_rpm"] = 0.0
                    state["drive_enabled"] = False
                    state["drive_disable_pending"] = True
                    state["gear"] = 0
                    state["steer_enabled"] = False
                    state["steer_disable_pending"] = True
                    if estop_bar > 0:
                        state["brake_enabled"] = True
                        state["brake_target_bar"] = float(estop_bar)
                        state["brake_current_bar"] = float(estop_bar)
                        state["brake_disable_pending"] = False
                send_udp_reply(
                    udp_sock, address,
                    {"ok": True, "message": f"[急停 E-STOP] 已切断驱动并切回 N 档，制动施加 {estop_bar} bar！"},
                )
                print(f"\n[!!! 急停 E-STOP !!!] 驱动已归零切 N 档，制动={estop_bar} bar")

            elif action == "release_all":
                with state_lock:
                    state["drive_target_rpm"] = 0.0
                    state["drive_current_rpm"] = 0.0
                    state["drive_enabled"] = False
                    state["drive_disable_pending"] = True
                    state["gear"] = 0
                    state["steer_enabled"] = False
                    state["steer_disable_pending"] = True
                    state["brake_target_bar"] = 0.0
                    state["brake_current_bar"] = 0.0
                    state["brake_enabled"] = False
                    state["brake_disable_pending"] = True
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[系统] 已释放全部控制（转向/驱动/制动归零，N 档）"})
                print("\n[UDP-系统] 已释放全部控制")

            elif action == "set_limits":
                with state_lock:
                    lim = state["limits"]
                    if "max_drive_rpm" in cmd:
                        lim["max_drive_rpm"] = max(50, min(HARD_MAX_DRIVE_RPM, int(cmd["max_drive_rpm"])))
                    if "max_brake_bar" in cmd:
                        lim["max_brake_bar"] = max(5, min(HARD_MAX_BRAKE_BAR, int(cmd["max_brake_bar"])))
                    if "max_steer_deg" in cmd:
                        lim["max_steer_deg"] = max(30, min(HARD_MAX_STEER_DEG, int(cmd["max_steer_deg"])))
                    if "max_steer_rate" in cmd:
                        lim["max_steer_rate"] = max(MIN_STEER_RATE_DEG_S, min(HARD_MAX_STEER_RATE, int(cmd["max_steer_rate"])))
                    if "steer_gear_ratio" in cmd:
                        lim["steer_gear_ratio"] = max(1.0, min(30.0, float(cmd["steer_gear_ratio"])))
                    if "drive_ramp_up" in cmd:
                        lim["drive_ramp_up"] = max(20.0, min(600.0, float(cmd["drive_ramp_up"])))
                    if "drive_ramp_down" in cmd:
                        lim["drive_ramp_down"] = max(50.0, min(1000.0, float(cmd["drive_ramp_down"])))
                    if "brake_ramp" in cmd:
                        lim["brake_ramp"] = max(5.0, min(100.0, float(cmd["brake_ramp"])))
                    if "steer_ramp" in cmd:
                        lim["steer_ramp"] = max(10.0, min(300.0, float(cmd["steer_ramp"])))
                    updated = dict(lim)
                send_udp_reply(udp_sock, address, {"ok": True, "message": "[系统] 安全限幅与斜坡参数已更新", "limits": updated})
                print(f"\n[UDP-系统] 参数已更新：{updated}")

            elif action == "get_limits":
                with state_lock:
                    lim = dict(state["limits"])
                send_udp_reply(udp_sock, address, {"ok": True, "limits": lim})
            else:
                send_udp_reply(udp_sock, address, {"ok": False, "message": "未知系统指令"})
            continue

        send_udp_reply(udp_sock, address, {"ok": False, "message": f"未知模块：{module}"})


# ==================== 10 ms 周期发送线程 ====================

def send_can_safe(bus, arb_id, data, label, frame_ring=None, state_lock=None):
    msg = can.Message(arbitration_id=arb_id, data=data, is_extended_id=False)
    try:
        bus.send(msg, timeout=0.1)
        if frame_ring is not None and state_lock is not None:
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            with state_lock:
                frame_ring.append(f"[{ts}] TX 0x{arb_id:03X} [{format_data(data)}]")
        return True
    except can.CanError as exc:
        print(f"[TX-错误] {label} (0x{arb_id:03X}) 发送失败：{exc}")
        return False


def tx_worker(bus, state, state_lock, stop_event, frame_ring):
    next_tick = time.monotonic()
    last_tick = next_tick
    tick_idx = 0

    while not stop_event.is_set():
        now = time.monotonic()
        if now < next_tick:
            stop_event.wait(min(0.002, next_tick - now))
            continue

        dt = min(0.05, max(0.001, now - last_tick))
        last_tick = now
        tick_idx += 1
        log_this_tick = (tick_idx % 10 == 0)  # 日志按 10Hz 抽样推送给 UI 防止刷屏

        with state_lock:
            lim = state["limits"]

            # 1) 0x10A 整车心跳（必须每 10ms 持续发送）
            veh_data = build_0x10a_veh(
                mode=3,
                gear=state["gear"],
                counter=state["veh_cnt"],
                turn_light_epb_mode=state["turn_light_epb_mode"],
            )
            state["veh_cnt"] = (state["veh_cnt"] + 1) % 256
            state["veh_tx_count"] += 1

            # 2) 0x11A 转向
            steer_send = None
            if state["steer_disable_pending"]:
                steer_send = build_0x11a_steer(
                    False, state["steer_current_deg"], state["steer_rate_deg_s"], state["steer_cnt"],
                    max_deg=lim["max_steer_deg"], max_rate=lim["max_steer_rate"],
                )
                state["steer_cnt"] = (state["steer_cnt"] + 1) % 16
                state["steer_tx_count"] += 1
                state["steer_disable_pending"] = False
            elif state["steer_enabled"]:
                state["steer_current_deg"] = ramp_value(
                    state["steer_current_deg"], state["steer_target_deg"],
                    lim["steer_ramp"], lim["steer_ramp"], dt,
                )
                steer_send = build_0x11a_steer(
                    True, state["steer_current_deg"], state["steer_rate_deg_s"], state["steer_cnt"],
                    max_deg=lim["max_steer_deg"], max_rate=lim["max_steer_rate"],
                )
                state["steer_cnt"] = (state["steer_cnt"] + 1) % 16
                state["steer_tx_count"] += 1

            # 3) 0x12A 驱动
            drive_send = None
            if state["drive_disable_pending"]:
                drive_send = build_0x12a_drive(False, 0, state["drive_cnt"], max_rpm=lim["max_drive_rpm"])
                state["drive_cnt"] = (state["drive_cnt"] + 1) % 16
                state["drive_tx_count"] += 1
                state["drive_disable_pending"] = False
            elif state["drive_enabled"]:
                state["drive_current_rpm"] = ramp_value(
                    state["drive_current_rpm"], state["drive_target_rpm"],
                    lim["drive_ramp_up"], lim["drive_ramp_down"], dt,
                )
                drive_send = build_0x12a_drive(True, state["drive_current_rpm"], state["drive_cnt"], max_rpm=lim["max_drive_rpm"])
                state["drive_cnt"] = (state["drive_cnt"] + 1) % 16
                state["drive_tx_count"] += 1

            # 4) 0x13A 制动
            brake_send = None
            if state["brake_disable_pending"]:
                brake_send = build_0x13a_brake(False, 0, state["brake_cnt"], max_bar=lim["max_brake_bar"])
                state["brake_cnt"] = (state["brake_cnt"] + 1) % 16
                state["brake_tx_count"] += 1
                state["brake_disable_pending"] = False
            elif state["brake_enabled"]:
                state["brake_current_bar"] = ramp_value(
                    state["brake_current_bar"], state["brake_target_bar"],
                    lim["brake_ramp"], lim["brake_ramp"], dt,
                )
                brake_send = build_0x13a_brake(True, state["brake_current_bar"], state["brake_cnt"], max_bar=lim["max_brake_bar"])
                state["brake_cnt"] = (state["brake_cnt"] + 1) % 16
                state["brake_tx_count"] += 1

            # 5) 0x14A 灯光喇叭
            light_send = None
            if state["light_enabled"]:
                light_send = build_0x14a_light(
                    state["light_turn"], state["light_beam"], state["light_horn"], state["light_cnt"]
                )
                state["light_cnt"] = (state["light_cnt"] + 1) % 16

        ring = frame_ring if log_this_tick else None
        send_can_safe(bus, VEH_CTRL_ID, veh_data, "整车心跳", ring, state_lock)
        if steer_send is not None:
            send_can_safe(bus, STEER_CTRL_ID, steer_send, "转向控制", ring, state_lock)
        if drive_send is not None:
            send_can_safe(bus, DRIVE_CTRL_ID, drive_send, "驱动控制", ring, state_lock)
        if brake_send is not None:
            send_can_safe(bus, BRAKE_CTRL_ID, brake_send, "制动控制", ring, state_lock)
        if light_send is not None:
            send_can_safe(bus, LIGHT_CTRL_ID, light_send, "灯光控制", ring, state_lock)

        next_tick += SEND_PERIOD_S
        if next_tick < time.monotonic() - SEND_PERIOD_S:
            next_tick = time.monotonic() + SEND_PERIOD_S


# ==================== 主循环：接收 B 类状态 + 推送 Qt6 UI ====================

def main():
    bus = None
    udp_sock = None
    tel_sock = None
    tx_thread = None

    state_lock = threading.Lock()
    stop_event = threading.Event()
    frame_ring = collections.deque(maxlen=40)

    state = {
        "gear": 0,
        "turn_light_epb_mode": 0,
        "veh_cnt": 0,
        "veh_tx_count": 0,
        "actual_steer_deg": 0,
        "steer_enabled": False,
        "steer_target_deg": 0.0,
        "steer_current_deg": 0.0,
        "steer_rate_deg_s": DEFAULT_STEER_RATE_DEG_S,
        "steer_disable_pending": False,
        "steer_cnt": 0,
        "steer_tx_count": 0,
        "drive_enabled": False,
        "drive_target_rpm": 0.0,
        "drive_current_rpm": 0.0,
        "drive_disable_pending": False,
        "drive_cnt": 0,
        "drive_tx_count": 0,
        "brake_enabled": False,
        "brake_target_bar": 0.0,
        "brake_current_bar": 0.0,
        "brake_disable_pending": False,
        "brake_cnt": 0,
        "brake_tx_count": 0,
        "light_enabled": False,
        "light_turn": 0,
        "light_beam": 0,
        "light_horn": 0,
        "light_cnt": 0,
        "limits": {
            "max_drive_rpm": MAX_DRIVE_RPM,
            "max_brake_bar": MAX_BRAKE_BAR,
            "max_steer_deg": MAX_STEER_DEG,
            "max_steer_rate": MAX_STEER_RATE_DEG_S,
            "steer_gear_ratio": STEER_GEAR_RATIO,
            "drive_ramp_up": DRIVE_RAMP_UP_RPM_PER_S,
            "drive_ramp_down": DRIVE_RAMP_DOWN_RPM_PER_S,
            "brake_ramp": BRAKE_RAMP_BAR_PER_S,
            "steer_ramp": STEER_RAMP_DEG_PER_S,
        },
    }

    rx_counts = {cid: 0 for cid in STATUS_IDS}
    last_summary_counts = {cid: 0 for cid in STATUS_IDS}
    rx_hz = {f"0x{cid:03X}": 0.0 for cid in STATUS_IDS}
    latest_lines = {cid: None for cid in STATUS_IDS}
    latest_dicts = {cid: None for cid in STATUS_IDS}
    rx_log_div = {cid: 0 for cid in STATUS_IDS}

    last_display_time = time.monotonic()
    last_summary_time = time.monotonic()
    last_tel_time = time.monotonic()

    can_filters = [
        {"can_id": cid, "can_mask": 0x7FF, "extended": False}
        for cid in STATUS_IDS
    ]

    try:
        bus = can.Bus(
            interface=CAN_INTERFACE,
            channel=CAN_CHANNEL,
            bitrate=CAN_BITRATE,
            can_filters=can_filters,
        )

        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.bind((UDP_HOST, UDP_CMD_PORT))
        udp_sock.setblocking(False)

        tel_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        tx_thread = threading.Thread(
            target=tx_worker,
            args=(bus, state, state_lock, stop_event, frame_ring),
            daemon=True,
        )
        tx_thread.start()

        print("=" * 74)
        print("实训小车 CAN 统一网关与 B 类状态实时监听已启动")
        print(f"CAN: {CAN_INTERFACE} | 通道={CAN_CHANNEL} | 波特率={CAN_BITRATE}")
        print(f"UDP 指令端口: {UDP_HOST}:{UDP_CMD_PORT} | Qt6 遥测推送: {UDP_HOST}:{UDP_TELEMETRY_PORT} (20 Hz)")
        print("按 Ctrl+C 安全停止（自动归零驱动、切回 N 档并释放全部控制）")
        print("=" * 74)

        while True:
            msg = bus.recv(timeout=0.005)
            if msg is not None and msg.arbitration_id in STATUS_IDS:
                cid = msg.arbitration_id
                rx_counts[cid] += 1
                rx_log_div[cid] += 1
                if rx_log_div[cid] % 10 == 0:  # 10Hz 抽样进原始报文日志
                    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    with state_lock:
                        frame_ring.append(f"[{ts}] RX 0x{cid:03X} [{format_data(msg.data)}]")

                if cid == 0x20B:
                    latest_dicts[cid] = parse_0x20b_dict(msg.data)
                    latest_lines[cid] = parse_0x20b_veh(msg.data)
                elif cid == 0x21B:
                    with state_lock:
                        ratio = state["limits"]["steer_gear_ratio"]
                    d = parse_0x21b_dict(msg.data, ratio)
                    if d is not None:
                        with state_lock:
                            state["actual_steer_deg"] = d["angle_deg"]
                        latest_dicts[cid] = d
                    latest_lines[cid] = parse_0x21b_steer(msg.data, ratio)
                elif cid == 0x22B:
                    latest_dicts[cid] = parse_0x22b_dict(msg.data)
                    latest_lines[cid] = parse_0x22b_drive(msg.data)
                elif cid == 0x23B:
                    latest_dicts[cid] = parse_0x23b_dict(msg.data)
                    latest_lines[cid] = parse_0x23b_brake(msg.data)
                elif cid == 0x24B:
                    latest_dicts[cid] = parse_0x24b_dict(msg.data)

            handle_udp_command(udp_sock, state, state_lock)

            now = time.monotonic()

            # 20 Hz 推送遥测 JSON 给 Qt6 UI
            if now - last_tel_time >= TELEMETRY_PERIOD_S:
                with state_lock:
                    frames_batch = list(frame_ring)
                    frame_ring.clear()
                    tel_payload = {
                        "ts": round(time.time(), 3),
                        "veh": latest_dicts[0x20B],
                        "steer": latest_dicts[0x21B],
                        "drive": latest_dicts[0x22B],
                        "brake": latest_dicts[0x23B],
                        "light": latest_dicts[0x24B],
                        "cmd": {
                            "gear": state["gear"],
                            "brake_enabled": state["brake_enabled"],
                            "brake_target": round(state["brake_target_bar"], 1),
                            "brake_current": round(state["brake_current_bar"], 1),
                            "steer_enabled": state["steer_enabled"],
                            "steer_target": round(state["steer_target_deg"], 1),
                            "steer_current": round(state["steer_current_deg"], 1),
                            "steer_rate": state["steer_rate_deg_s"],
                            "drive_enabled": state["drive_enabled"],
                            "drive_target": round(state["drive_target_rpm"], 1),
                            "drive_current": round(state["drive_current_rpm"], 1),
                            "light_turn": state["light_turn"],
                            "light_beam": state["light_beam"],
                            "light_horn": state["light_horn"],
                        },
                        "limits": dict(state["limits"]),
                        "rx_hz": dict(rx_hz),
                        "frames": frames_batch[-12:],
                    }
                try:
                    tel_sock.sendto(
                        json.dumps(tel_payload, ensure_ascii=False).encode("utf-8"),
                        (UDP_HOST, UDP_TELEMETRY_PORT),
                    )
                except OSError:
                    pass
                last_tel_time = now

            if now - last_display_time >= DISPLAY_INTERVAL_S:
                ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                print(f"\n--- 实时 B 类状态 [{ts}] ---")
                for cid in (0x20B, 0x21B, 0x22B, 0x23B):
                    print("  " + (latest_lines[cid] or f"[0x{cid:03X}] 等待数据..."))
                last_display_time = now

            if now - last_summary_time >= SUMMARY_INTERVAL_S:
                elapsed = now - last_summary_time
                parts = []
                for cid in sorted(STATUS_IDS):
                    cnt = rx_counts[cid] - last_summary_counts[cid]
                    hz = round(cnt / elapsed, 1)
                    rx_hz[f"0x{cid:03X}"] = hz
                    parts.append(f"0x{cid:03X}:{hz:.0f}Hz")
                    last_summary_counts[cid] = rx_counts[cid]
                print("[接收频率] " + " | ".join(parts))
                last_summary_time = now

    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，正在安全归零并退出...")
    except OSError as exc:
        print(f"UDP/系统错误：{exc}")
    except can.CanError as exc:
        print(f"CAN 设备错误：{exc}")
    finally:
        stop_event.set()
        if tx_thread is not None:
            tx_thread.join(timeout=1.0)

        if bus is not None:
            try:
                send_can_safe(bus, DRIVE_CTRL_ID, build_0x12a_drive(False, 0, 0), "退出禁用驱动")
                send_can_safe(bus, STEER_CTRL_ID, build_0x11a_steer(False, 0, DEFAULT_STEER_RATE_DEG_S, 0), "退出禁用转向")
                send_can_safe(bus, BRAKE_CTRL_ID, build_0x13a_brake(False, 0, 0), "退出禁用制动")
                send_can_safe(bus, LIGHT_CTRL_ID, build_0x14a_light(0, 0, 0, 0), "退出关闭灯光")
                send_can_safe(bus, VEH_CTRL_ID, build_0x10a_veh(mode=3, gear=0, counter=0), "退出切回N档")
            except Exception as exc:
                print(f"退出发送安全帧异常：{exc}")

        if tel_sock is not None:
            tel_sock.close()
        if udp_sock is not None:
            udp_sock.close()
        if bus is not None:
            bus.shutdown()
        print("CAN/UDP 资源已安全关闭。")


if __name__ == "__main__":
    main()
