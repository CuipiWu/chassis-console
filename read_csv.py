
import re
import pandas as pd
import matplotlib.pyplot as plt

# ==================== 配置区 ====================

import argparse
import re
import pandas as pd
import matplotlib.pyplot as plt


parser = argparse.ArgumentParser(description="绘制 CAN 转向数据曲线")

parser.add_argument(
    "--input",
    required=True,
    help="CSV 文件路径"
)

args = parser.parse_args()

csv_file = args.input
target_id = "0x021B"

# 前两个字节按大端、有符号 16 位整数解码
# 暂时不乘系数、不加偏移

# =================================================

# 1. 读取 CSV
# 该文件使用 GBK 编码，因此不能直接按 UTF-8 读取
df = pd.read_csv(csv_file, encoding="gbk")

# 2. 筛选指定 CAN 报文 ID
df["ID号"] = df["ID号"].astype(str).str.strip().str.upper()
target_id = target_id.upper()

df = df[df["ID号"] == target_id].copy()

if df.empty:
    raise ValueError(f"没有找到报文 ID：{target_id}")

# 按原始记录顺序排列
df = df.sort_values("序号").reset_index(drop=True)


# 3. 从数据列提取前两个字节
def decode_steering(data):
    # 提取十六进制字节，例如：
    # "x| FF 77 00 00 01 00 0B 00"
    byte_list = re.findall(
        r"\b[0-9A-Fa-f]{2}\b",
        str(data)
    )

    if len(byte_list) < 2:
        return None

    # 取前两个字节
    byte_0 = int(byte_list[0], 16)
    byte_1 = int(byte_list[1], 16)

    # 大端：第一个字节作为高 8 位
    raw_value = (byte_0 << 8) | byte_1

    # 转换成有符号 16 位整数
    if raw_value >= 0x8000:
        raw_value -= 0x10000

    return raw_value


df["steering_raw"] = df["数据"].apply(decode_steering)

# 删除无法解码的记录
df = df.dropna(subset=["steering_raw"]).copy()

# 4. 提取时间
# 原始格式类似：="16:04:25.724"
df["time_text"] = df["系统时间"].astype(str).str.extract(
    r'(\d{2}:\d{2}:\d{2}\.\d+)'
)[0]

df["time"] = pd.to_timedelta(df["time_text"])

# 转换成相对于第一条记录的秒数
df["time_s"] = (
    df["time"] - df["time"].iloc[0]
).dt.total_seconds()

# 5. 绘制转向原始值随时间的变化曲线
plt.figure(figsize=(12, 5))

plt.plot(
    df["time_s"],
    df["steering_raw"],
    linewidth=1
)

plt.xlabel("Time (s)")
plt.ylabel("Steering Raw Value")
plt.title(f"Steering Data - CAN ID {target_id}")
plt.grid(True, alpha=0.3)
plt.tight_layout()

# 保存图片
plt.savefig("steering_curve.png", dpi=200)

# 显示图片
plt.show()

# 6. 打印解码结果，方便检查
print(f"报文 ID：{target_id}")
print(f"有效数据条数：{len(df)}")
print(f"原始值范围：{df['steering_raw'].min()} "
      f"到 {df['steering_raw'].max()}")

print("\n前 10 条解码结果：")
print(df[["系统时间", "数据", "steering_raw"]].head(10).to_string(index=False))

print("\n曲线已保存为 steering_curve.png")
