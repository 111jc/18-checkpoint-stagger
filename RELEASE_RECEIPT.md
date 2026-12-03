# 第 18 题发布回执

梁家聪（Jiacong Liang）的双语技术报告及软件复现包。题名为《有界恢复年龄下的多作业检查点错峰保存》／*Checkpoint Staggering for Concurrent Training Jobs under a Bounded Recovery Age*。

| 项目 | 已核实结果 |
|---|---|
| 公开 GitHub 仓库 | [111jc/18-checkpoint-stagger](https://github.com/111jc/18-checkpoint-stagger) |
| 正式 Release | [v1.0.0](https://github.com/111jc/18-checkpoint-stagger/releases/tag/v1.0.0)，2026-12-03 15:51:39 北京时间 |
| 审核提交 | [9f84f3ce98196287da4748acd368024a6b5db251](https://github.com/111jc/18-checkpoint-stagger/commit/9f84f3ce98196287da4748acd368024a6b5db251) |
| Git 树 | 57592ee049c1a7ae2e2a14beb3f335728cb7db6d |
| Zenodo 记录 | [第 24773328 号公开记录](https://zenodo.org/records/24773328)，2026-12-03 |
| 本版本软件复现包 DOI | [10.5281/zenodo.24773328](https://doi.org/10.5281/zenodo.24773328) |
| 软件包版本与许可 | 1.0.0。代码、实验数据和 Lean 证明为 MIT，双语稿与原创图表为 CC BY 4.0 |

复现包通过 GitHub–Zenodo 自动归档生成。DOI 已解析至该版本记录。公开元数据的题名、作者、版本、发布日期、许可证和仓库链接均已核对。

## 下载校验

于 2026-12-03 15:52:47 北京时间，从两个站点下载 ZIP。GitHub ZIP 的 319 个文件，以及 Zenodo ZIP 解压后的 319 个文件，均与审核提交中的清单匹配。清单自身另与 Git 中的字节比对。Release 单独提供的两份 PDF 和 SHA256SUMS 也下载核对。

| 对象 | SHA-256 |
|---|---|
| Zenodo 整个 ZIP | e4046f081c4d5d17ebd75d581688ab837f9927a30a465ea8e0d1a25163f7aa11 |
| GitHub 整个 ZIP | e4046f081c4d5d17ebd75d581688ab837f9927a30a465ea8e0d1a25163f7aa11 |
| 标签下 SHA256SUMS | 7945cf259d2442aad8da059323a60ca4e7956c592067c9ace3f9a23f1475edb1 |
| 英文 PDF | 5ccf3279863dc587ea4f27e925f2537c8f95e91446c1042f479c344da6599dad |
| 中文 PDF | 70edc3c21f5a9895e8934d1c069dde5c898541e7faf168e669298775405c7969 |

公开 ZIP 包含两份 PDF、两版 LaTeX 主文件、共同图表、BibTeX、原始事件、基线代码、Lean 证明、审计报告和复现入口。可以在解压目录运行下列命令。

~~~sh
python verify_release.py
python -m pip install -r requirements.txt
python reproduce.py --audit
~~~

需要 Python 3.13、Lean 4.19.0 和 Tectonic。科研结论及重跑局限见 [标签下的终审报告](https://github.com/111jc/18-checkpoint-stagger/blob/v1.0.0/AUDIT.md)。
