# Qlib 与 RD-Agent 的独立环境

在仓库根目录执行。目标平台为 macOS arm64、CPython 3.11，已测解释器 3.11.15、uv 0.11.7。需要本机 Git、Xcode 命令行工具及仓库 README 所述的两个本地上游检出。保持 `upstream.lock` 中的提交，应用核心无需装这两套依赖。

## 先核验

已有环境时直接运行以下命令，不会安装包或访问真实行情。

```sh
.local/upstreams/qlib/bin/python -IB integrations/env/verify.py qlib
.local/upstreams/rdagent/bin/python -IB integrations/env/verify.py rdagent
```

输出一行 JSON。返回码 0 表示当前 checkout 与锁文件一致，安装包为指定本地源码构建、提交号和 Python 模块内容吻合、环境依赖名称版本一致，且离线接口可用。Qlib 使用浅检出的构建标记 `0.1.dev1`，以实际 SHA 为准。RD-Agent 1.0.0 仅安装本地 PDF 和因子草案链路所需的依赖。可选 Azure 身份模块缺失和 fitz 弃用警告可在 stderr 出现。

验证进程在临时目录内清空继承的环境变量，限制 Python 套接字调用，检查 Qlib 内存数据加载及 RD-Agent 因子草案构造。该冒烟测试不负责操作系统级隔离、模型调用或策略评估。它也不对第三方二进制包提供完整性证明。

## 新建环境

```sh
integrations/env/bootstrap.sh qlib
integrations/env/bootstrap.sh rdagent
```

- 安装器只接受上述两种工具。默认目标为 `.local/upstreams/<工具>`。目标存在时立即拒绝，可指定新标签，例如 `integrations/env/bootstrap.sh qlib review1` 会创建 `.local/upstreams/qlib-review1/`。
- 检查本地检出的提交后，安装器从该仓库向环境内的 `source/` 做本地浅克隆，仅使用锁定提交。保留这个构建副本以核验来源。既有环境的同级 `<工具>-src/` 副本也受支持。禁止把上游源码、虚拟环境、构建日志或本地 wheel 路径提交到 Git。
- 唯一预期联网步骤是 uv 向 PyPI 下载固定运行依赖和构建依赖。安装使用独立临时 HOME、缓存和构建目录 `.local/upstreams/build.*`，正常退出自动清理。安装失败时保留未完成的新环境以便排查，下一次换标签。预计需数 GB 本地空间。
- 只检查输入可用 `.venv/bin/python -IB integrations/env/verify.py qlib --preflight`，输出提交号。已有环境和无效标签的拒绝路径已实测。完整重装需要联网，提交前仅对已有环境核验，未再次下载构建。

## 变更审核

更新上游时同步审查锁定 SHA、许可证、源码构建标记、构建约束和依赖差异。两个 requirements 文件仅允许唯一的 `name==version`，禁止索引选项、本机路径、凭据和直接 URL。清单固定运行版本，未锁 wheel 哈希。新标签下重建并通过 verify、合成数据对照及对应报告提取测试，再单独提交适配器变更。回退时切回上一套经过验证的环境。
