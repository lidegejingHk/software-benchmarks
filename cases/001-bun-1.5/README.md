# 001 · Bun 1.5 实测，前端用得上 AOT 吗？

同一个 Bun 1.5.0，比较构建和运行方式。这里的体积指服务端可执行文件，不包含浏览器首屏资源。CLI、HTTP、构建分别使用自己的对照组。

[完整报告](REPORT.md) · [原始数据](results/2026-12-19-apple-m5.json) · [执行脚本](run.py) · [Bun 1.5 发布说明](https://bun.com/blog/bun-v1.5) · [全部案例](../../README.md)

![Apple M5 上的三种独立打包方式](size.png)

| 指标 | 对照组 | 裁剪版 AOT | 实测差异 |
| --- | ---: | ---: | ---: |
| 服务端单文件大小 | 133.03 MiB | 24.51 MiB | 缩小 81.58% |
| 服务端构建时间 | 39.26 ms | 91.17 ms | 多 51.91 ms |
| CLI 整段运行耗时 | 10.67 ms | 8.65 ms | 减少 18.96% |
| CLI 峰值内存 | 8.25 MiB | 8.25 MiB | 持平 |
| HTTP 启动后第一秒 QPS | 147,090 | 144,213 | 低 1.96% |
| HTTP 随后 10 秒 QPS | 136,673 | 143,770 | 高 5.19% |
| HTTP 稳态 RSS | 25.34 MiB | 21.19 MiB | 减少 16.40% |

构建对照为 `bun build --compile`，执行对照为 `bun run`。图上 M 指 MiB，表格按原始值计算后再取整。首秒吞吐三轮各有胜负。用这个只回 JSON 的服务无法估算 SSR 的首字节时间或页面渲染开销。

## 整理脚本后，在同一台机器上再测一次

[第二次原始数据](results/2026-12-19-apple-m5-retest.json)单独归档，原报告保留第一次的结果。两个批次分别完成 6 轮 HTTP 压测，验证通过 9,238,178 和 8,590,257 个响应。

![两次压测中，首个响应耗时的快慢反转，稳态 QPS 增幅从约 5% 缩小到约 1%，RSS 两次都少约 4 MiB](retest.png)

第二次的 AOT 首个响应中位数为 46.3 ms，对照为 18.0 ms。稳态 QPS 从 129,979 增至 131,456，RSS 从 25.09 MiB 降到 21.38 MiB。两批次的服务端文件字节数一致，CLI 复跑中位耗时为 9.96 ms（直接执行）和 7.33 ms（裁剪版 AOT）。变化幅度受环境、缓存和负载影响，这些数据不足以承诺固定的提速比例。

## 在自己的机器上跑

先在仓库根目录进入案例。

```sh
cd cases/001-bun-1.5
```

### 只复算原报告

任何有 Python 3.9+ 的环境都可读取这份脱敏记录。此命令不启动服务。

```sh
python3 run.py --read results/2026-12-19-apple-m5.json
python3 run.py --read results/2026-12-19-apple-m5-retest.json
```

### 重新做一次测试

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
| `cli[].ms`、`bytes`、`check` | 每组 20 个独立进程的总耗时、额外 3 次峰值内存字节数和校验和。Node 无内存样本 |
| `http[].cold`、`steady` | 首秒成功请求数、后续 10 秒成功请求总数。后者除以 10 才是稳态 QPS |
| `first_ms`、`retries` | 首次完整响应的毫秒数、首次成功前的连接拒绝重试次数 |
| `cold_fail`、`steady_fail`、`invalid`、`slots` | 两阶段失败数、无效响应数、收到过有效响应的连接槽数量 |
| `rss` | 服务进程第 1.1 秒到第 10.9 秒每 200 ms 一次的常驻内存字节数。先取每轮中位数，再对三轮取中位数 |

原始实测归档于 2026-12-19。公开版脚本依据当时的执行步骤整理，保留测试负载、交错顺序和计时窗口，改用直接子进程管理，去除本地工具依赖。历史 JSON 不含本机路径、用户名、PID 或端口。不要用一次复跑覆盖历史样本。
