# 第 18 题 · 共享存储上的训练检查点错峰与故障恢复

**梁家聪（Jiacong Liang） · 双语技术报告及软件复现包 · v1.0.0 · 2026-12-03。** 英文题名为 *Checkpoint Staggering for Concurrent Training Jobs under a Bounded Recovery Age*。本文以预印本形式公开。作者给出研究目标与交付要求，OpenAI Codex 协助实现、实测、证明、双语撰写与审计。[科研终审](AUDIT.md) · [引用信息](CITATION.cff) · [逐文件校验清单](SHA256SUMS)

两个独立的 CPU 训练进程共用本地 NVMe 写通道，各自必须实际提交第 96 步。恢复年龄硬上限是每作业 18 个已完成更新。下表为原始 84 轮完整测试，共有 252 次冷恢复。终审在干净环境重新执行相同故障日历，有 20 轮完成、64 轮因故障目标未就绪而中止。该复测无法重新估计两组完整主要配对差，全部中止记录均已保留。另一组使用新种子并延长故障间隔的诊断单独报告。[复测逐轮证据](validation/rerun/raw) · [拉开故障间隔的诊断](validation/spacing) · [独立复核结果](validation/review.json)

| 共享写带宽 | 策略 | 总资源时间（槽秒） | 累计保存停顿（槽秒） | 每轮 p99 均值（ms） | 每轮重算步数 |
|---|---|---:|---:|---:|---:|
| 4 MiB/s | 同步周期 | 4.483 | 1.944 | 136.6 | 18.3 |
| 4 MiB/s | 协调错峰 | 3.603 | 0.874 | 163.5 | 41.2 |
| 16 MiB/s | 同步周期 | 3.381 | 0.767 | 70.3 | 21.3 |
| 16 MiB/s | 协调错峰 | 2.820 | 0.151 | 56.0 | 29.3 |

4 MiB/s 时，协调策略相对预定强对照周期 FIFO 的配对差为 −0.145 槽秒，95% 区间 [−0.463, +0.174]。16 MiB/s 时，相对预定强对照局部调频的差为 −0.011 槽秒，区间 [−0.115, +0.093]。两处均未达到 5% 最小收益门槛。仅改变阻塞保存首相位的随机错峰，相对同步的资源时间在这两个带宽点分别增加 0.236 和 0.038 槽秒。低带宽下协调策略的累计停顿减少，单次长停顿的点估计却增大。

## 交付入口

| 内容 | 本项目内的文件 |
|---|---|
| 中文 IEEE 会议论文 | [PDF](paper/zh.pdf) · [LaTeX](paper/zh.tex) |
| English IEEE conference paper | [PDF](paper/en.pdf) · [LaTeX](paper/en.tex) |
| 引文、数字及共同图表 | [共享 BibTeX](paper/references.bib) · [图表源](paper/common.tex) · [数据生成脚本](src/paper_data.py) · [矢量配对图](paper/generated/effects.pdf) |
| 独立训练、存储和调度 | [训练与状态定义](src/training.py) · [提交和恢复](src/storage.py) · [进程与七种策略](src/bench.py) |
| 开发、冻结、测试 | [开发配置](config/dev.json) · [预定判据](config/protocol.md) · [测试及故障日历](config/test.json) · [测试前 SHA-256](config/freeze.json) |
| 保留的原始数据 | [14 轮开发集逐事件日志](results/dev) · [84 轮测试逐事件日志](results/test) · [原始日志指纹](validation/evidence.sha256) |
| 全部统计 | [逐轮原始单位](results/tables/runs.csv) · [按策略汇总](results/tables/summary.csv) · [配对差及 95% 区间](results/tables/paired.csv) · [252 次恢复明细](results/tables/faults.csv) · [预定判据结果](results/tables/verdict.json) · [失败或缺失清单](results/tables/failures.json) |
| 恢复正确性 | [故障注入代码](src/verify.py) · [强制终止后的分项轨迹与反例](validation/recovery.json) · [连续训练核对与统计](src/analyze.py) |
| 形式化 | [Lean 源码](proof/Recovery.lean) · [实现对应与假设](proof/README.md) · [lake build](validation/lake-build.log) · [公理检查](validation/axioms.log) · [磁盘与 Lean 差分](validation/lean-differential.json) |
| 环境、查新和版式 | [机器与版本](validation/environment.json) · [BLAS 构建参数](validation/numpy-build.txt) · [原论文及作者代码提交](SOURCES.md) · [双语引用、图表和公式编号](validation/tex/parity.json) · [PDF 逐页验证](validation/pdf-layout.json) |
| 归档复现 | [一键审计运行日志](validation/archive-audit.log)，包含逐步重新核对、真实故障测试、新目录 Lean 构建、双语编译和退出码。 |

## 最小复现

在有 Python 3.13、Lean 4.19.0 和 Tectonic 的环境中，先安装锁定的 Python 依赖。复算论文数字、重建配对图和双语 PDF、重做强杀及 Lean 核验的命令如下。

~~~sh
python -m pip install -r requirements.txt
python reproduce.py --audit
~~~

使用发行包运行 `python verify_release.py` 可核对每个文件的 SHA-256。用 `python src/independent_audit.py --out review-local.json` 可从所有批次的原始事件再次核对主指标和状态轨迹。以下命令另行进行全套计时实测。

在项目根目录运行下列命令。使用 Python 3.13、[依赖锁定表](requirements.txt)、Tectonic（含 IEEEtran、XeCJK 和 BibTeX 样式）以及 Lean 4.19.0 的 lake。本机已具备这些工具。Linux/macOS 可让 XeLaTeX 使用 TeX Gyre Termes 与 Fandol，数值位级比较在同一软件与处理器环境内进行。

```powershell
python reproduce.py
```

该命令在新建的 `reproductions/<时间戳>/` 下实际运行 14 轮开发、84 轮测试、进程强杀矩阵、磁盘差分和 Lean 构建，重建配对统计，并从归档观测编译中英文论文。新测时间表和图单独保存在本次目录中。论文中的解释始终对应本次交付的归档样本。在已有本机缓存上，可运行 `python reproduce.py --audit --cached`，直接从 98 份原始日志重建并逐字节核对结果表，同时重做故障边界、Lean 和论文编译。运行不需要外部训练数据、预训练权重或 GPU。新环境先运行 `python -m pip install -r requirements.txt`，通过 elan 安装 `leanprover/lean4:v4.19.0`，并使 Tectonic 可执行文件处于 PATH。

## 数据、状态与计费

- 每块使用两个数据种子 `101 * block_seed + job_index`。开发块是 7，独立测试块是 101、203、307、409、503、607。每个作业由固定 PCG64 流生成 1,024 行 float32 特征和确定教师标签；另一个 PCG64 流控制初始化和 dropout。输入 SHA-256、终态 SHA-256 在逐轮表中，具体数据生成见 `training.dataset`。这里按系统实验运行块划分开发与测试，分类器训练不使用额外的质量测试集。
- 每份 JSONL 以完整配置开头，依次记录起点、冻结、提交、训练步与损失、故障计划和实际退出、重载版本、停顿起止、终点、所有快照文件长度。每步同时保存恢复所需状态的 SHA-256 和二进制浮点损失的十六进制表示。实验完成后清理临时快照，保留版本名、逐步轨迹、提交或残留字节及全部核验记录。可从生成器重建模型和每一版本。
- 主指标是从共同起点到每个作业终态提交的墙钟时间之和。实际存储读取、哈希、内存重建和进程冷启动均记录。按进程槽计费，不能换算为 GPU 卡时。模型每步真实执行，计算与哈希不足 8 ms 时补时。共享 16 KiB 分块写通道限速为 4 或 16 MiB/s，读校验和恢复受操作系统缓存影响。每作业 12 MiB 容量，未提交写入也计入。日志中的字节数是文件逻辑字节。
- 前台停顿从冻结或等待年龄保护、终态提交开始，到下一步发出、退出或完成为止。异步后台与训练重叠的时间无需单独叠加。p99 是单轮连续停顿的最近秩统计，再对独立块取均值。每轮仅有 16–37 次停顿，因此此处的 p99 等于当轮最大值。配对区间的独立单位是块，未把各步或停顿当作独立样本。
- 账本中的 `train_s - replay_s` 是对各步号的首次执行时间，`replay_s` 是重做时间，二者与 `pause_s + read_s + boot_s + other_s` 相加得到 `slot_s`。另记 `lost_s` 作为回滚丢弃的原执行时间。补充指标 `slot_with_setup_s` 将建立初始版本和进程的整段时间按两个槽计入。存储分片、作业数、硬年龄和故障日历对所有策略相同，政策决定写入次数和对应字节。

## 验证边界

留出测试共比对 18,822 次更新的完整状态和损失。在独立故障矩阵中，已提交第 4 步，候选冻结于第 8 步。分片途中、发布前、发布后及后台复用四个边界都分别由父进程强杀一个或两个子进程；12 次全新进程恢复后的 96 步逐项匹配。缓冲复用时，活模型先行更新到第 13 步，再允许后台使用冻结的字节。实际磁盘上的 32 种状态与 Lean 逐项一致，另有 7 项边界反例。

全部运行满足 18 步上限。1.30 s 墙钟筛选有 1 轮未通过，为 4 MiB/s 下的 Freq、种子 409，最大暴露 2.066 s。完整原始记录保留在汇总中。两组预定强对照都通过年龄和每作业非劣筛选。单机 NTFS 上的进程退出不能验证断电、磁盘丢失、远端清单可见性或 GPU 重算。可扩展验证的未运行预算为两 GPU、两个独立作业、共享并行文件系统、两种负载与两种策略、六个配对块、每配置十分钟，约八 GPU 小时，另计准备成本。

## 许可

原创代码、Lean 证明、实验数据和合成参数采用 MIT，双语论文及原创图表采用 CC BY 4.0。PDF 中的字体子集及第三方材料保留原有权利。引用本软件包时，请使用版本对应的归档 DOI；两种语言的论文属于同一技术报告。[许可范围及全文](LICENSING.md) · [软件版本](https://github.com/111jc/18-checkpoint-stagger/releases/tag/v1.0.0)
