# MessLint 文件夹体检

纯本地、零依赖的文件夹命名体检小工具：给它一个文件夹，它挑出「最终版 / 副本 / (1)」版本乱象、「新建 / 未命名」默认名、同名文件散落多处、Windows 非法字符与保留名、临时文件、空文件、过长路径，并给出健康分和可执行的改名清单。**默认只读、不联网、不上传、不改任何文件**；真要改名必须显式加 `--apply`，且有撤销日志。

A local-first, zero-dependency folder-naming auditor: version chaos ("final / copy / (1)"), default names ("Untitled / New file"), same-name files scattered across folders, Windows-illegal characters and reserved names, temp and empty files, over-long paths — with a health score and a reviewable rename plan. Read-only by default; renames only with explicit `--apply`, with an undo journal.

## 为什么不用批量重命名工具 / 开发者文件名 lint

- 批量重命名工具（File Renamer、Safe Bulk Rename Planner 等）解决「按规则改名」，不回答「这个文件夹到底乱在哪、哪份才是准的」。
- cross-os-lint、pathologize 等解决开发者跨系统兼容（CI 闸门），英文、面向代码仓库，不查中文办公的「最终版/副本/新建文本文档」。
- MessLint 只做一件事：一条命令出中文体检报告，先看清再动手；能机械修的给建议名和清单，要人工拍板的（如哪份是最终版）明确标出来，绝不替你决定。

## 安装与使用

需要 Python ≥ 3.10，无第三方依赖。命令行重定向到文件或管道时，输出统一使用 UTF-8（含中文）。

```bash
git clone https://github.com/t1318759030-debug/messlint
cd messlint
python -m messlint 你的文件夹
python -m messlint 你的文件夹 --format md -o 体检报告.md
python -m messlint 你的文件夹 --require-date          # 办公文档没日期也提示
python -m messlint 你的文件夹 --plan 改名清单.csv      # 只出清单，不执行
python -m messlint 你的文件夹 --apply                  # 真改名（先全量预检）
python -m messlint --undo messlint-journal.json        # 按日志改回去
```

试一下自带示例（虚构数据）：

```bash
python -m messlint examples/demo    # 一堆最终版/副本/新建，健康分 92
python -m messlint examples/clean   # 整齐文件夹，健康分 100
```

## 检查项

| 级别 | 内容 |
|---|---|
| 错误 | Windows 非法字符、保留名（CON/PRN/AUX…）、首尾空格或点、单名超 255 字节、同目录大小写冲突 |
| 警告 | 版本乱象（最终版/副本/(1)/final）、疑似多版本组、默认名（新建/未命名/无标题）、同名散落多处、临时文件（~$/.tmp/.bak）、空文件、路径过长 |
| 提示 | 空文件夹、无扩展名、名字偏长、空格过多、无日期（`--require-date` 时） |

改名安全规则：建议名只做机械修正（去副本后缀、清非法字符、默认名换成「日期-文件夹-序号」）；目标名已存在时自动避让加序号，绝不覆盖；`--apply` 先全量预检，任一项不满足整批不执行；执行后写撤销日志，`--undo` 可改回。

## 退出码

`0` 没发现警告/错误 · `1` 发现警告/错误 · `2` 路径不存在或改名/撤销失败。可作归档前闸门或定时任务判断。

## 付费与定制

核心工具开源免费（MIT）。行业归档命名规范包（销售/财务/工程资料专用规则）与定制检查项为付费服务，联系：1318759030@qq.com

## License

MIT
