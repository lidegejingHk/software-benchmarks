# Software Benchmarks · 软件实测

我把用过的软件和开发工具按案例归档。一篇文章对应一个目录，读者可以翻原始记录，也可以把同一套测试放到自己的机器上跑。

## 案例索引

| 编号 | 测试问题 | 环境 | 结果 |
| --- | --- | --- | --- |
| [001 · Bun 1.5](cases/001-bun-1.5/) | 从 1.4.5 升到 1.5.0 后，旧命令、裁剪和 AOT 各改变了什么？ | Apple M5 · macOS 26.6 · 2026-12-19 | [报告](cases/001-bun-1.5/REPORT.md) · [原始数据](cases/001-bun-1.5/results/) |

[![同一份 HTTP 服务编译后的独立文件大小](cases/001-bun-1.5/upgrade.png)](cases/001-bun-1.5/)

## 从第一组数据开始

只看结果时，用 Python 3.9+ 就能检查已保存的数据并复算中位数，无需安装 Bun。

```sh
git clone https://github.com/lidegejingHk/software-benchmarks.git
cd software-benchmarks/cases/001-bun-1.5
python3 upgrade.py --read results/2026-12-19-upgrade-1.json
```

想自己跑一遍，请先看[环境要求和复跑命令](cases/001-bun-1.5/README.md)。每个案例单独说明依赖，仓库根目录无需装包。

## 继续添加测评

1. 在 `cases/` 下按顺序创建目录，例如 `002-product-version`。已有编号和路径保持不变，便于文章长期引用。
2. 将 [TEMPLATE.md](TEMPLATE.md) 复制为该目录的 `README.md`，写明测试问题、条件和读者可以验证的结论。
3. 放入可公开的样例、脚本、脱敏后的原始记录和报告。图形界面软件也可以用操作步骤和截图复现。
4. 在上表加一行。重测时用不同文件名保存新数据，让旧结论仍有据可查。
