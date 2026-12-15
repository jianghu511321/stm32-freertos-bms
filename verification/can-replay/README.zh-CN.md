# BMS 电池信号回放与 CAN 诊断日志

[English](README.md)

这个项目用合成数据复现电池信号打包、收发、解码、校验和日志写入。每个采样周期包含 **12 路单体电压、4 路 NTC 温度和 1 路电池包电流**。本地只需要 Python 3.9 或更高版本，无需安装第三方库。

## 一条命令完成回放和校验

在仓库根目录运行 `cd verification/can-replay`。使用 Python 3.9 或更高版本，无需安装第三方库。macOS 和 Linux 运行 `python3 run.py`，Windows 运行 `py -3 run.py`。程序会先跑正常组，再跑故障组，读回日志并校验，最后显示 PASS。每次运行都在 `runs/` 下创建一个新目录，约占 92 MB。两组结果分别保存在 `clean/summary.json` 和 `faults/summary.json`。

以下分步命令供单独运行某组实验时使用。

## 在终端运行

先解压，在包含 `replay.py` 的文件夹打开终端。Windows 可把 `python3` 换成 `py -3`。

```sh
python3 replay.py
python3 verify.py
```

第一条命令会加速回放 600 秒的模拟数据，在 `runs/clean` 写入约 46 MB 的文件。第二条命令会读回两份日志，逐项对照合成数据源。正常情况下会看到以下结果。

```text
PASS  300,000 frame rows | 60,000 accepted records | 1,020,000 measurements
```

| 输出文件 | 用途 |
| --- | --- |
| `frames.jsonl` | 每收到并解码一帧写一行，保留帧 ID 和模拟时间 |
| `cycles.jsonl` | 每个通过校验的采样周期写一行，包含 17 个测量值、序号、CRC 和模拟时间 |
| `summary.json` | 记录生成、发送、接收、解码、拒收、写入的计数及文件大小 |

重复运行时请使用新的输出目录，已有目录不会被覆盖。也可以先试 1 秒，再做故障注入和单元测试。

```sh
python3 replay.py --seconds 1 --out runs/trial
python3 verify.py runs/trial
python3 replay.py --faults
python3 verify.py runs/faults
python3 -m unittest -v
```

## 17 路信号如何装进 5 帧

本示例设计了一套可查看的 [DBC 报文定义](bms.dbc)。每路测量值占 2 字节，合计 34 字节，再加 4 字节周期序号和 2 字节应用层 CRC，恰好为 5 帧各 8 字节。使用标准 11 位 ID 和小端字节序。

| CAN ID | 有效载荷 | 单位 |
| --- | --- | --- |
| 0x501 | 单体电压 1–4 | mV |
| 0x502 | 单体电压 5–8 | mV |
| 0x503 | 单体电压 9–12 | mV |
| 0x504 | NTC 温度 1–4，有符号 | 0.1 °C |
| 0x505 | 有符号电流、周期序号、CRC-16 | 0.1 A、计数、校验值 |

模拟时钟每 10 ms 产生一组数据。接收端要求同一时间段内按顺序收齐 5 帧，核对前 38 个数据字节的 CRC-16/CCITT-FALSE 和周期序号。只在末帧传输序号，周期边界由回放程序提供。这里假设发送顺序已知，未覆盖任意乱序的异步总线。

## 两组实跑结果

本次测试在 Linux 本地通过 Unix 数据报套接字收发。可以直接查看 [正常组汇总](examples/clean.json)、[C 语言正常组汇总](examples/c_clean.json) 和 [故障组汇总](examples/c_faults.json)。两种编码器在正常组生成的两份日志分别逐字节一致。

| 指标 | 正常回放 | 故障注入 |
| --- | ---: | ---: |
| 生成帧数 | 300,000 | 300,000 |
| 发送前主动省略 | 0 | 600 |
| 实际发送、接收、解码 | 各 300,000 | 各 299,400 |
| 校验前解出的测量值 | 1,020,000 | 1,017,600 |
| 缺帧导致拒收的周期 | 0 | 600 |
| CRC 错误导致拒收的周期 | 0 | 600 |
| 写入的完整记录 | 60,000 | 58,800 |
| 最终保留的测量值 | 1,020,000 | 999,600 |

**日志体积减少 27.43%。** 正常组的[逐帧日志](examples/frames.jsonl)为 26,526,702 字节，[按周期合并的日志](examples/cycles.jsonl)为 19,251,146 字节。两者都采用紧凑、未压缩的 JSONL。合并后每组只写一次模拟时间，字段名称已说明信号来源，省去逐帧 ID。序号、校验值和 102 万个测量值均保留。该结果取决于日志格式，CAN 发帧数量不变。若要分析各帧到达时刻和顺序，还需保留原始抓包。

**故障注入。** 每个模拟秒的第 490 ms，程序在算好 CRC 后翻转第一路温度的最低位。第 990 ms，程序在发送前省略 0x502 帧。两类故障出现在不同周期。故障组保留的有效数据量不同，因此不计算节省比例。主动省略的帧不能算作实际链路丢包。

## 选用 C 编码器或 Linux 虚拟 CAN

在 Linux 电脑上安装 Make 和 C99 编译器后，可以直接调用 [C 打包函数](firmware/bms_pack.c)。先执行 3 组固定测试，再运行 14 项 Python 测试，其中一项会用 2,000 组随机输入比较 C 和 Python。默认未编译 C 时，这一项会跳过。

```sh
make -C firmware check shared
python3 -m unittest -v
python3 replay.py --encoder c --out runs/c_clean
python3 verify.py runs/c_clean
```

如需检查 SocketCAN，请在支持 vcan 和 iproute2 的独立 Linux 测试环境运行。若 vcan0 已创建并启用，可跳过创建命令。程序只接受虚拟接口，检查失败会明确报错。可在另一终端先运行 `candump -L vcan0` 观察报文。

```sh
sudo modprobe vcan
sudo ip link add dev vcan0 type vcan
sudo ip link set dev vcan0 up
python3 replay.py --backend vcan0 --seconds 10 --realtime --out runs/vcan_test
python3 verify.py runs/vcan_test
```

**结果边界。** 这是新建的主机端软件实验。100 Hz 和每模拟秒 500 帧是设定的工作负载。程序逐帧同步收发，使用模拟时间戳，未测吞吐极限、实际丢包率、时延或内核时间戳。本次环境禁止使用 AF_CAN，因此未在 vcan0、STM32、FreeRTOS、QEMU 或实车上运行。若作为简历补充，建议明确写为独立的合成数据回放测试。

[英文说明](README.md) 末尾列出了 foxBMS、Linux SocketCAN、can-utils 和 cantools 的原始参考链接。
