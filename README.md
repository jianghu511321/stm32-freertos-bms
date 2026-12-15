# STM32 FreeRTOS BMS Telemetry System

[English](#english) · [中文](#中文) · [CAN replay guide](verification/can-replay/README.md) · [CAN 回放指南](verification/can-replay/README.zh-CN.md)

## English

An STM32F103C8 running FreeRTOS samples **17 simulated signals at 100 Hz**. Each cycle supplies 12 cell voltages, one pack current and four NTC temperatures. The firmware filters the samples, evaluates protection rules and sends an eight-frame snapshot. A Linux SocketCAN gateway reconstructs the data as JSON. A kernel module records timestamped frames in a 128-entry ring buffer.

### Verification results

| Experiment | What the host tests measured |
| --- | --- |
| [Fixed-point IIR](verification/firmware/examples/filter_metrics.csv) | Across 30 noise seeds, steady-state cell voltage standard deviation fell from 9.975 to 2.486 mV (**75.1%**). The clean 200 mV rising step reached 90% in **170 ms**. |
| [Protection timing](verification/firmware/examples/fault_events.csv) | In two 30-second simulated cycles, the filtered overvoltage flag tripped after 150 and 160 ms. Both overtemperature events tripped after 170 ms. |
| [Eight-frame gateway](verification/linux/examples/summary.json) | **300,000 frames → 37,500 JSON snapshots**. All 637,500 measurements matched their pre-encoding values. The gateway passed [19 conformance cases](verification/linux/examples/gateway_cases.csv). |
| [Ring buffer](verification/linux/examples/ring_cases.csv) | Eight single-thread tests covered empty, full and wraparound states. After 300 writes the ring held entries 172–299 in order, with 172 overwrites. |
| [Five-frame text replay](verification/replay/examples/summary.json) | **300,000 frames → 60,000 snapshots** preserving 1,020,000 readings. The compact JSONL log took **20.29%** less space than the per-frame candump-style text. |
| [Five-frame DBC replay](verification/can-replay/examples/c_clean.json) | Grouping the same 17 readings per cycle reduced uncompressed JSONL size by **27.43%** versus per-frame JSONL. The [fault run](verification/can-replay/examples/c_faults.json) accepted 58,800 of 60,000 cycles. |

The filter test measures signal response in simulated time. Its default coefficient, 1/8, trades noise reduction for response time. At 1/4 the rising T90 was 80 ms with 63.1% noise reduction. At 1/16 it was 350 ms with 83.1% reduction.

### Three frame layouts

| Path | CAN IDs | How the receiver assembles a snapshot |
| --- | --- | --- |
| [Firmware and Linux](firmware/App/Src/bms_can_protocol.c) | `0x300–0x307` | Eight frames share a 16-bit sequence and carry measurements, limits and diagnostic fields. |
| [Offline text replay](verification/replay/encode.c) | `0x500–0x504` | Five frames share a synthetic timestamp. The C encoder uses the firmware signal generator and filter. Python checks completeness and CRC-16. |
| [DBC and socket replay](verification/can-replay/bms.dbc) | `0x501–0x505` | Five ordered frames per 10 ms slot. The final frame holds current, a 32-bit sequence and CRC-16. C and Python encoders share test vectors. |

The two five-frame formats are independent experiments with overlapping IDs. Run them separately. Each detected 600 omitted frames and 600 single-bit changes in its own fault run. The eight-frame gateway uses sequence and completeness checks. Its two extra behavior probes show that it forwards a modified payload and can emit a fully repeated snapshot twice.

The storage figures compare different uncompressed file formats. They describe log size only. The host tests use synthetic signals, wrapped gateway I/O, a single-thread model of the ring logic and local sockets. Physical CAN timing, MCU execution time and kernel concurrency require separate measurements.

### Reproduce the experiments

Run these commands from the repository root. The [full suite](verification/run_all.py) uses Linux, Python 3.10+, NumPy, Make, a C11 compiler, Linux userspace headers and a linker with `--wrap` support. It runs without a CAN device or elevated privileges.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install "numpy>=1.24"
python verification/run_all.py
```

For a quick Python-only check on Windows, Linux or macOS, run `python verification/can-replay/run.py`. On Windows, `py -3` can replace `python`. Each run writes a fresh directory under `verification/can-replay/runs/` and checks the saved logs against the generated signals.

| Individual command | Output |
| --- | --- |
| `python verification/firmware/run.py` | Noise statistics, step response, fault timing and signal traces |
| `python verification/linux/run.py` | Gateway fixtures, record checks and ring buffer test results |
| `python verification/replay/run.py` | Sample frames, decoded snapshots, fault injection log and stream hashes |

The three scripts write to their own `results/` directories. To keep the full eight-frame and offline five-frame streams, add `--save-all my_run` to the full suite and choose a new directory.

### Simulator and Linux integration

The original integration runs covered the following environments.

| Validation | Result |
|---|---|
| Keil Arm Compiler 6 build | 0 errors |
| Keil CPU Simulator software loopback and fault injection | Passed |
| Host CMake/CTest unit tests | Passed |
| GitHub Actions | Passed |
| WSL SocketCAN `vcan0` userspace gateway | Passed with complete JSON output |
| Buildroot 2025.02 LTS | AArch64 image generated successfully |
| QEMU AArch64 | Linux 6.6.52 booted successfully |
| `bms_can_monitor.ko` | Loaded and monitored IDs `0x300-0x307` |
| debugfs ring buffer | 8 frames received, 0 overwritten, capacity 128 |

Example telemetry output:

```json
{"sequence":1,"uptime_ms":10000,"cells_mv":[3650,3653,3656,3659,3662,3665,3668,3671,3674,3677,3680,3683],"pack_mv":43998,"current_a":-12.50,"ntc_c":[25.0,25.5,26.0,26.5],"min_cell_mv":3650,"max_cell_mv":3683,"faults":0,"dropped":0,"state":0}
```

Kernel module statistics:

```text
received=8
overwritten=0
buffered=8
capacity=128
```

### Implemented Features

- STM32F103C8, CMSIS-RTOS v1, and FreeRTOS `heap_4`
- 10 ms sampling period
- Simulation of 12 cells, pack current, and four NTC channels
- Fixed-point first-order IIR filtering without a floating-point hardware dependency
- Overvoltage, undervoltage, overtemperature, charge overcurrent, and discharge overcurrent protection with debounce and recovery hysteresis
- Priority-based tasks, queues, task notifications, and ISR-safe reception
- Classical CAN 2.0B, a 500 kbit/s configuration, and an eight-frame telemetry protocol
- SocketCAN gateway that assembles complete snapshots by 16-bit sequence number
- Linux 6.6 kernel module subscribing to `0x300-0x307` with a 128-frame ring buffer
- Kernel frame records and statistics exported through debugfs
- Buildroot external tree integrating the gateway, kernel module, can-utils, and startup script

### Repository Layout

```text
.
├── firmware
│   ├── App                 BMS logic and CAN protocol
│   ├── Core                STM32 startup, FreeRTOS tasks, and interrupts
│   ├── Drivers             CMSIS and STM32F1 HAL
│   ├── Middlewares         FreeRTOS and CMSIS-RTOS v1
│   ├── MDK-ARM             Keil Arm Compiler 6 project
│   └── BMS_F103.ioc        STM32CubeMX configuration
├── linux
│   ├── userspace           SocketCAN JSON gateway
│   ├── kernel              CAN monitoring kernel module
│   ├── buildroot-external  QEMU AArch64 Buildroot external tree
│   └── scripts             vcan demonstration frames
├── tests                   Portable core-logic tests
└── verification            Host experiments, DBC, replay tests and examples

```

### Build and run the original system

#### 1. Host Unit Tests

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

#### 2. Keil CPU Simulator

1. Install Keil MDK, Arm Compiler 6, and `Keil::STM32F1xx_DFP` 2.4.1.
2. Open `firmware/MDK-ARM/BMS_F103.uvprojx`.
3. Select `BMS_F103_Keil_Simulator` and rebuild the target.
4. Enter Debug mode, select Simulator, and run.
5. Observe `g_loopback_rx_count`, `g_last_fault_flags`, and `g_dropped_frames`.

The simulation repeats every 30 seconds: cell 5 is driven into overvoltage from 10-12 seconds, and NTC channel 2 is driven into overtemperature from 20-22 seconds.

#### 3. Linux SocketCAN

```sh
make -C linux/userspace
sudo modprobe vcan
sudo ip link add dev vcan0 type vcan
sudo ip link set dev vcan0 up
./linux/userspace/bms-gateway vcan0
```

Send the demonstration frames from another terminal:

```sh
sh linux/scripts/send_demo_frames.sh vcan0
```

#### 4. Buildroot and QEMU

```sh
git clone --depth 1 --branch 2025.02.x \
  https://gitlab.com/buildroot.org/buildroot.git buildroot-2025.02
cd buildroot-2025.02
make BR2_EXTERNAL=/path/to/stm32-freertos-bms/linux/buildroot-external \
  bms_qemu_aarch64_defconfig
make -j"$(nproc)"
```

Start QEMU:

```sh
qemu-system-aarch64 -M virt -cpu cortex-a53 -smp 2 -m 512 -nographic \
  -kernel output/images/Image \
  -append "root=/dev/vda rw rootwait console=ttyAMA0" \
  -drive file=output/images/rootfs.ext2,if=none,format=raw,id=hd0 \
  -device virtio-blk-device,drive=hd0
```

### Design decisions

- **Classical CAN instead of CAN-FD:** STM32F103 bxCAN supports Classical CAN only, so every frame is strictly limited to eight data bytes.
- **Software loopback as the default simulation backend:**  FreeRTOS queues simulate CAN transmission and reception in Keil to verify the software communication flow.
- **Statically bounded resources:** Sample queue length 4, snapshot queue length 1, receive queue length 16, and kernel ring capacity 128.
- **Protection independent of communication:** Protection evaluation never waits for CAN. Communication congestion only increments a drop counter.
- **Sequence-aware protocol:** Every frame contains a 16-bit sample sequence, preventing the Linux gateway from combining data from different periods.

## 中文

### STM32 FreeRTOS 电池管理系统

STM32F103C8 上的 FreeRTOS 任务每 10 ms 生成一组仿真数据，包括 12 路单体电压、1 路电池包电流和 4 路 NTC 温度。固件先做定点 IIR 滤波和保护判断，再用 8 帧经典 CAN 2.0B 报文发送一组快照。Linux 端的 SocketCAN 网关将快照还原为 JSON，内核模块通过 debugfs 提供带时间戳的帧记录和缓冲区统计。

### 验证结果

| 实验 | 主机仿真结果 |
| --- | --- |
| [定点 IIR 滤波](verification/firmware/examples/filter_metrics.csv) | 30 个随机种子下，电芯稳态电压噪声标准差从 9.975 mV 降至 2.486 mV，降低 **75.1%**。对无噪声的 200 mV 上升阶跃，T90 为 **170 ms**。 |
| [保护响应](verification/firmware/examples/fault_events.csv) | 在两个 30 秒仿真周期中，滤波后的过压标志分别延迟 150 和 160 ms 触发，过温标志两次均延迟 170 ms。 |
| [八帧网关](verification/linux/examples/summary.json) | **30 万帧还原为 37,500 条 JSON 快照**，637,500 个测量值逐项匹配编码前的输入。[19 项网关功能用例](verification/linux/examples/gateway_cases.csv)通过。 |
| [环形缓冲区](verification/linux/examples/ring_cases.csv) | 8 项单线程测试覆盖空、满和回绕。写入 300 帧后，按顺序保留编号 172 至 299 的最新 128 帧，记录 172 次覆盖。 |
| [五帧文本回放](verification/replay/examples/summary.json) | **30 万帧合并为 6 万条快照**，保留 102 万个测量值。紧凑 JSONL 相比逐帧 candump 风格文本节省 **20.29%** 的存储空间。 |
| [五帧 DBC 回放](verification/can-replay/examples/c_clean.json) | 按周期合并的 JSONL 相比逐帧 JSONL 节省 **27.43%** 的存储空间。[故障组](verification/can-replay/examples/c_faults.json)在 6 万个周期中写入 58,800 条有效快照。 |

T90 表示从输入发生阶跃到滤波输出完成 90% 变化所需的仿真时间。默认系数 1/8 兼顾降噪与响应速度。改用 1/4 时降噪 63.1%，T90 为 80 ms。改用 1/16 时降噪 83.1%，T90 为 350 ms。

### 三种报文布局

| 实现 | CAN ID | 快照组装方式 |
| --- | --- | --- |
| [固件与 Linux 网关](firmware/App/Src/bms_can_protocol.c) | `0x300–0x307` | 8 帧共享 16 位序号，携带测量值、极值和诊断字段。 |
| [离线文本回放](verification/replay/encode.c) | `0x500–0x504` | C 编码器调用固件中的仿真信号源和滤波器。Python 按时间戳合并 5 帧，检查完整性与 CRC-16。 |
| [DBC 与套接字回放](verification/can-replay/bms.dbc) | `0x501–0x505` | 每 10 ms 按序接收 5 帧，最后一帧包含电流、32 位序号和 CRC-16。C 和 Python 编码器通过同组输入对照。 |

两种五帧格式的 ID 有重叠，需要分别运行。每套实验都检出了各自注入的 600 次缺帧和 600 次单比特翻转。八帧网关按序号和帧完整性组装数据。额外两项测试表明，输入载荷改变一位后网关仍会输出该值，完整重发一组快照也会再次输出。

两项存储结果采用不同的未压缩日志格式作为基准，衡量的是文件大小。主机实验使用合成信号、模拟的网关输入、单线程缓冲区测试和本地套接字。实车 CAN 时序、单片机执行耗时和内核并发需要另行测量。

### 复现实验

在仓库根目录运行。完整验证需要 Linux、Python 3.10 及以上、NumPy、Make、C11 编译器、Linux 用户态头文件和支持 `--wrap` 的链接器。运行时无需 CAN 设备或管理员权限。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install "numpy>=1.24"
python verification/run_all.py
```

Windows、Linux 和 macOS 都可以用 `python verification/can-replay/run.py` 单独运行正常回放和故障注入。Windows 也可以用 `py -3` 启动。每次运行会在 `verification/can-replay/runs/` 下新建目录，并读回日志逐项核对。

| 单项命令 | 输出 |
| --- | --- |
| `python verification/firmware/run.py` | 降噪统计、阶跃响应、保护标志时序和信号轨迹 |
| `python verification/linux/run.py` | 网关用例、逐值核对结果和环形缓冲区测试 |
| `python verification/replay/run.py` | 样例报文、快照、故障注入记录和数据流哈希 |

三个脚本分别写入各自的 `results/` 目录。需要保存八帧和五帧文本回放的完整数据时，运行 `python verification/run_all.py --save-all my_run`，并指定一个尚未创建的目录。

### 运行原项目

[固件](firmware/)包含应用逻辑、STM32 启动代码、FreeRTOS 任务以及 Keil 工程。[Linux 端](linux/)包含用户态网关、内核模块、Buildroot 外部配置和演示脚本。[主机单元测试](tests/)覆盖核心逻辑。

#### 1. 主机单元测试

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

#### 2. Keil CPU 仿真

安装 Keil MDK、Arm Compiler 6 和 `Keil::STM32F1xx_DFP` 2.4.1。打开 `firmware/MDK-ARM/BMS_F103.uvprojx`，选择 `BMS_F103_Keil_Simulator` 并重新编译。进入 Debug 模式，选择 Simulator，观察 `g_loopback_rx_count`、`g_last_fault_flags` 和 `g_dropped_frames`。

默认通过 FreeRTOS 队列做软件回环。每 30 秒重复一次故障注入，第 10 至 12 秒模拟第 5 节电芯过压，第 20 至 22 秒模拟第 2 路 NTC 过温。保护逻辑使用去抖和恢复滞回，覆盖过压、欠压、过温和充放电过流。采样队列、快照队列和接收队列容量分别为 4、1、16。保护任务独立于 CAN 发送，通信拥塞由丢帧计数器记录。

#### 3. SocketCAN 虚拟接口

```sh
make -C linux/userspace
sudo modprobe vcan
sudo ip link add dev vcan0 type vcan
sudo ip link set dev vcan0 up
./linux/userspace/bms-gateway vcan0
```

在另一个终端发送演示帧。

```sh
sh linux/scripts/send_demo_frames.sh vcan0
```

原项目在 WSL 的 `vcan0` 接口输出了完整 JSON。内核模块监测 ID `0x300–0x307`，演示时共收到 8 帧、覆盖 0 帧，缓冲区容量为 128 帧。

#### 4. Buildroot 与 QEMU

将下方路径替换为本地仓库的绝对路径。原项目用 Buildroot 2025.02 LTS 生成 AArch64 镜像，在 QEMU 中启动 Linux 6.6.52 并加载 `bms_can_monitor.ko`。

```sh
git clone --depth 1 --branch 2025.02.x \
  https://gitlab.com/buildroot.org/buildroot.git buildroot-2025.02
cd buildroot-2025.02
make BR2_EXTERNAL=/path/to/stm32-freertos-bms/linux/buildroot-external \
  bms_qemu_aarch64_defconfig
make -j"$(nproc)"
```

```sh
qemu-system-aarch64 -M virt -cpu cortex-a53 -smp 2 -m 512 -nographic \
  -kernel output/images/Image \
  -append "root=/dev/vda rw rootwait console=ttyAMA0" \
  -drive file=output/images/rootfs.ext2,if=none,format=raw,id=hd0 \
  -device virtio-blk-device,drive=hd0
```

[返回英文版](#english)
