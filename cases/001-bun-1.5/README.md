# 001 · Bun 1.5 实测，升级后我的程序怎么变大了？

[完整报告](REPORT.md) · [两批版本对照](results/) · [前端发版检查器](check-dist.ts) · [初版实验附录](BASELINE.md) · [全部测评](../../README.md)

![同一个 HTTP 服务，升级、裁剪和 AOT 的体积对比](upgrade.png)

沿用旧打包命令，独立 HTTP 服务从 85M 增到 133M。1.5.0 的普通打包加裁剪是 68.2M，换成 AOT 加裁剪是 24.5M。两批各五轮的字节数一致。图中 M 指 MiB。

我还用一份模拟的 Vite 构建清单做了发版检查。先看不同版本和编译路径能否找出漏掉的 cart.css，再补齐文件，量 30 次进程执行时间并估算一次构建的成本。

![编译一次，检查 202 个文件 30 次](ci.png)

## 复算新实验

只需 Python 3.9+，以下命令不安装软件，不启动服务。

```sh
git clone https://github.com/lidegejingHk/software-benchmarks.git
cd software-benchmarks/cases/001-bun-1.5
python3 upgrade.py --read results/2026-12-19-upgrade-1.json
python3 upgrade.py --read results/2026-12-19-upgrade-2.json
```

## 在自己的机器上重测 1.4.5 与 1.5.0

参考环境为 macOS arm64、Apple M5、32 GiB、Python 3.12.6。准备两个匹配本机平台的官方 Bun 可执行文件，分别把下方参数换成绝对路径。在案例目录执行。脚本不会下载或替换 Bun。新文件名不得已存在。

```sh
python3 upgrade.py --old /path/to/1.4.5/bun --new /path/to/1.5.0/bun --out my-upgrade.json
python3 upgrade.py --read my-upgrade.json
```

[upgrade.py](upgrade.py) 会核对版本、在临时目录中编译并执行、验证缺失文件和修复后的结果，再检查内置工具链。服务模式样例短暂绑定 127.0.0.1 的系统分配端口并立即关闭。完整验证见 [REPORT.md](REPORT.md)。JSON 中 `builds`、`faults`、`runs`、`migration` 分别记录构建、缺失测试、成功检查和升级行为。预期的非零退出包括缺失 CSS、错误类型和 lint 等负例。

### 只试 1.5 的编译方式

在独立目录中运行以下命令，会在本地生成 4 个文件。案例目录不含同名 package.json 脚本。

```sh
bun build --compile ./server.ts --outfile ./out-jit
bun build --compile --trim ./server.ts --outfile ./out-jit-trim
bun compile ./server.ts --outfile ./out-aot
bun compile --trim ./server.ts --outfile ./out-aot-trim
wc -c ./out-*
```

若已有自己构建、可信且开启了 `build.manifest: true` 的 Vite 项目，可以单独校验它的 dist。先确认其中存在 `.vite/manifest.json`。检查器遍历清单中的文件项，不检查页面内联资源和 HTTP 状态。

```sh
bun run ./check-dist.ts /path/to/dist
bun compile --trim ./check-dist.ts --outfile ./check-dist
./check-dist /path/to/dist
```

## 原始实验 · Node 对照、CLI、共享运行时和 HTTP

[初版报告与两批交叉复核](BASELINE.md) 沿用 1.5.0 单版本样例。以下命令继续在本案例目录中运行。

### 只复算初版实验


任何有 Python 3.9+ 的环境都可读取这份脱敏记录。此命令不启动服务。

```sh
python3 run.py --read results/2026-12-19-apple-m5.json
python3 run.py --read results/2026-12-19-apple-m5-retest.json
```

### 重新运行初版实验

完整测试使用 macOS、Python 3.9+、Bun 1.5.0、Node.js 和 Apple Clang。参考环境是 Apple M5、32 GiB、macOS 26.6.2、Node.js 22.23.3、Python 3.12.6。脚本会检查 Bun 版本，Node 版本不同时会提示。内存采样依赖 macOS 的 `/usr/bin/time -l` 与 `libproc`。无需安装 npm 或 pip 依赖。

```sh
bun --version
node --version
python3 --version
clang --version
python3 run.py --out my-run.json
python3 run.py --read my-run.json
```

完整运行约 1 至 2 分钟。默认仅打印汇总，指定 `--out` 才写文件，已有文件不会被覆盖。输出路径相对于发起命令的目录。脚本在临时目录构建，使用系统空闲回环端口，依次启动和回收 6 个服务进程。建议在电源和后台负载稳定时测试。验证失败或进程退出异常时先检查控制台错误。

## 代码和构建命令

### A · 服务端文件

[server.ts](server.ts) 监听 127.0.0.1，运行时从 PORT 读取端口，默认 3000。下列命令可以单独执行以检查产物大小，会在当前目录创建文件。

```sh
bun build --compile ./server.ts --outfile ./out-jit
bun compile ./server.ts --outfile ./out-aot
bun compile --trim ./server.ts --outfile ./out-aot-trim
bun compile --no-compile-runtime ./server.ts --outfile ./out-aot-shared.aot
bun compile ./server.ts --explain
```

前三份可以在匹配的平台独立运行。第四份约 0.56 MiB，运行时另需相同版本的 Bun。若要手动试跑，任选下面一条，在终端按 Ctrl+C 结束。

```sh
PORT=3000 ./out-aot-trim
PORT=3000 bun --aot-program-file ./out-aot-shared.aot
```

### B · CLI

[cli.ts](cli.ts) 循环 50,000 次，更新 256 个槽位。以下三种执行方式都应输出 `1369095228`。

```sh
bun build --target=node ./cli.ts --outfile ./cli.js
bun compile --trim ./cli.ts --outfile ./cli-aot
node ./cli.js
bun run ./cli.ts
./cli-aot
```

Node 运行的 JS 只有 320 字节，依赖机器上已安装的运行时。AOT 的独立文件约 19 MiB。以本次单次编译约 60 ms、每次执行节省约 2 ms 粗算，复用约 30 次才可能摊平编译开销。首次启动和缓存状态会影响这笔账。

### C · HTTP

[load.c](load.c) 是针对这个固定响应编写的本机压测客户端。请通过 `run.py` 驱动。4 线程各维护 16 个 HTTP/1.1 长连接，每条连接只允许 1 个在途请求。客户端就绪后才唤醒等待进程，由它用 `exec` 启动服务，避免提前预热。只计入完整、状态码为 200 且正文等于 `{"ok":true}` 的响应。

## 读懂 JSON

| 字段 | 内容 |
| --- | --- |
| `environment` | 运行当天的软件和硬件版本 |
| `builds`、`explain` | 按执行顺序保存的构建命令、毫秒数、退出码、文件字节数及编译诊断 |
| `cli[].ms`、`bytes`、`check` | 每组 20 个独立进程各自的耗时、额外 3 次峰值内存字节数和校验和。Node 无内存样本 |
| `http[].cold`、`steady` | 首秒成功请求数、后续 10 秒成功请求总数。后者除以 10 为后 10 秒平均 QPS |
| `first_ms`、`retries` | 首次完整响应的毫秒数、首次成功前的连接拒绝重试次数 |
| `cold_fail`、`steady_fail`、`invalid`、`slots` | 两阶段失败数、无效响应数、收到过有效响应的连接槽数量 |
| `rss` | 服务进程第 1.1 秒到第 10.9 秒每 200 ms 一次的常驻内存字节数。先取每轮中位数，再对三轮取中位数 |

原始实测归档于 2026-12-19。公开版脚本依据当时的执行步骤整理，保留测试负载、交错顺序和计时窗口，改用直接子进程管理，去除本地工具依赖。历史 JSON 不含本机路径、用户名、PID 或端口。不要用一次复跑覆盖历史样本。
