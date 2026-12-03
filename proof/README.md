# 将恢复判据对应到磁盘实现

工具链固定为 Lean 4.19.0，使用随工具链发布的 Std。实际运行 `lake build` 和 `lake env lean Recovery.lean`，再运行 `python src/formal.py` 可逐项对照 Python 的 32 个实际文件组合。项目根目录下的 `validation/lake-build.log`、`axioms.log` 和 `lean-differential.json` 保存结果。

| Lean 对象 | 实现含义及检查位置 |
|---|---|
| Candidate.key | `storage.read_candidate` 比较 schema、作业命名空间、步号和每次冻结生成的 UUID，并核对目录名。抽象成同一个键，需要这些字段的编码无歧义。 |
| published | 暂存清单 fsync 后在同一目录内通过 os.replace 发布。恢复只枚举 manifest.json。该布尔量表示可见且可解析、角色集正确的正式清单。 |
| model、optim | 两个命名角色均必需。None 代表缺失；intact 汇总长度、SHA-256、角色及解码检查。身份另行独立比较。 |
| recover | 将候选目录按八位十进制步号降序扫描，对应 Lean 列表顺序。研究范围为 0–96 步。相同步号的有效确定性状态等价。坏候选可回退；无有效候选时 Python 报错，Lean 返回 none。 |
| restore_sound | 对任意候选列表，返回者属于输入、已经发布且两个完整分片都绑定此键。 |
| skip_invalid_prefix | 对任意全无效前缀，之后第一个有效版本会被选中。将顺序解释为“最新”依赖目录枚举的排序。 |

磁盘试验把 SHA-256 正确但来自另一版本的分片与纯内容损坏分开。四种分片状态为缺失、异版本、哈希失配、有效，两个分片再与两种发布状态交叉。每次都有已知可用的老版本，Lean 的选择值和真实磁盘恢复结果逐项相等。另测错误作业、角色、步号、截断清单、丢失所有清单和容量不足。

可信边界包括不可变冻结、哈希校验的可靠性、同卷重命名的原子可见性、单写者、操作系统兑现成功的文件刷新，以及数据卷独立于被杀进程。模型不证明哈希安全、底层文件系统语义或训练数值等价。POSIX 路径另刷目录；本机 Windows 仅实测文件 fsync 及进程退出，断电和整盘丢失需单独试验。两个定理的实际公理输出为标准 Lean 的 propext、Quot.sound 的子集。
