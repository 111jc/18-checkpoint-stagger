# 查新与可比性记录

核对日期为 2026-12-02。由题目给出的四个入口出发，检索跨作业写入干扰、共享 HPC 检查点、并发持久化、近期训练遥测，以及 Checkmate 和 CheckFreq 的作者制品。下表列出对本试验设计有直接影响的一手结果。没有在核对的材料中发现完全同时采用相同训练状态、工作年龄护栏、单作业及相关故障、逐位续训核验的同设置结果。

| 已有工作完成了什么 | 本题直接改变或单独观测的变量 | 可推翻本题相应主张的结果 |
|---|---|---|
| Hérault 等联合安排多个 HPC 应用的检查点周期和 I/O，分析共享带宽下的总浪费。Xiang 等在 Xen 上研究分布式争用感知和可靠性。 [Hérault 等，IJNC 2019](https://doi.org/10.15803/ijnc.9.1_28) · [Xiang 等，TNSM 2021](https://doi.org/10.1109/TNSM.2020.3030937) | 保留串行周期 FIFO 对照，改变发放许可的窗口和优先级，实测训练作业的最大回滚和终态提交。本文没有实现前者的理论最优间隔或后者的 CSMA 机制。 | 在冻结的资源时间、公平和年龄门槛下，在线优先级未胜过周期 FIFO，则不能宣称有足够的额外收益。 |
| CheckFreq 按迭代测量、调整频率并保留输入迭代器。PyTorch DCP 暂存状态后可异步保存。PCcheck 支持作业内并发持久化。 [FAST 2021](https://www.usenix.org/conference/fast21/presentation/mohan) · [DCP 版本化接口](https://docs.pytorch.org/docs/2.9/distributed.checkpoint.html) · [ASPLOS 2025](https://doi.org/10.1145/3669940.3707255) | 统一暂存和读写实现，只比较独立异步、局部调频、固定相位、串行仲裁、带宽与年龄联合仲裁。Freq 是本机适配，GPU 原仓的吞吐并未重跑。 | 异步或局部调频在同样护栏和工作量下达到同等资源时间，或者校验到状态偏离，都会否定相应的优势主张。 |
| Checkmate 在网络中复制梯度，由 CPU 影子节点维护检查点。 [NSDI 2026 最终版，339–358 页](https://www.usenix.org/conference/nsdi26/presentation/bhardwaj) | 本题预算为两 CPU 作业槽与一个共享写通道，写入完整状态，无组播交换机或专用影子集群。 | 若宣称资源等价，应把影子节点、网络和复制状态的费用计入两侧。当前实验不支撑这一跨架构主张。 |
| Llama 3 报告生产训练中断。Lockwood 的工作报告使用多个集群遥测估计后台写回与检查点间隔的重叠。 [Llama 3 v3 §3.3.4](https://arxiv.org/html/2407.21783v3) · [PDSW 2025 WIP 原稿](https://pdsw.org/pdsw25/papers/wips/ws_pdswwip108s2-file1.pdf) | 分开测量后台服务和前台停顿，再与确定时刻的回滚及重算配对。训练数据和故障日历均为本项目合成。 | 若固定故障日历改变策略排名，则不能从一次小作业写入速度或生产遥测推断本算法的通用增益。 |

## 原始论文与作者代码版本

以下为核对用的提交。性能试验运行本仓自写的等预算 CPU 实现。代码版本通过 `git ls-remote` 读取，论文版本按出版页面或 arXiv 版本冻结。外部代码均未复制入项目。

| 作品与版本 | 作者制品与锁定提交 |
|---|---|
| The Llama 3 Herd of Models，arXiv:2407.21783v3，2024-11-23 | 配套模型仓 [meta-llama/llama-models@0e0b8c5](https://github.com/meta-llama/llama-models/tree/0e0b8c519242d5833d8c11bffc1232b77ad7f301)。生产故障遥测取自论文。 |
| Distributed Checkpoint，核对 stable 入口，引用 PyTorch 2.9 固定接口 | [pytorch/pytorch@0fabc3b，v2.9.0](https://github.com/pytorch/pytorch/tree/0fabc3ba44823f257e70ce397d989c8de5e362c1/torch/distributed/checkpoint)；[官方入口](https://docs.pytorch.org/docs/stable/distributed.checkpoint.html)。 |
| CheckFreq，FAST 2021 最终版，203–216 页 | [msr-fiddle/CheckFreq@ee4e3c1](https://github.com/msr-fiddle/CheckFreq/tree/ee4e3c1cdeeb330bfba997eed89b464ddeffc86d)。 |
| Checkmate，NSDI 2026 最终版，见论文参考文献 [7] | [hipersys-team/checkmate@2c43058](https://github.com/hipersys-team/checkmate/tree/2c430584160c03a7ccd493744c7bb2873e6ebacf)。 |
| PCcheck，ASPLOS 2025 第 1 卷，811–827 页 | [eth-easl/pccheck@0d43e46](https://github.com/eth-easl/pccheck/tree/0d43e4681339259d5f504b7b81443c20591ac988)。 |
| Hérault 等，APDCM/IPDPSW 2018 与 IJNC 9(1) 2019 扩展版 | [SMURFSorg/InterferingCheckpoints@ade317b](https://github.com/SMURFSorg/InterferingCheckpoints/tree/ade317bdf58a4feed975bf5449bf17dcc912ec94)，包含作者的模型与模拟制品。 |
| Xiang 等，IEEE TNSM 18(2)，2077–2088 页 | 检查的作者稿和出版记录未给出可核实的实现仓库与提交。 |
| Lockwood，PDSW 2025 Work in Progress | 核对工作坊原稿及报告，未找到可核实的作者代码或公开的逐次生产遥测。 |

论文采用官方 IEEE 会议模板的 IEEEtran 文档类与 BibTeX 样式。 [IEEE 模板入口](https://conferences.ieeeauthorcenter.ieee.org/write-your-paper/authoring-tools-and-templates/)
