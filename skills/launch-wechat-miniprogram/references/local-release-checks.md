# 本地发布检查

要发源码 ZIP、交付后台或推送代码时，扫实际要交出去的内容。改了旧客户端调用的 HTTP 接口时，核对新旧接口约定。两项可独立执行，也可在“帮我看看这个包能不能发”“改这接口会不会影响旧版”等自然语言请求中直接使用。

## 准备工具

1. 先找项目已配置的可执行文件及版本。在终端运行 `betterleaks version` 和 `oasdiff --version`。若终端找不到命令，检查本机的便携软件目录。PowerShell 可用 `& "C:/工具目录/工具名.exe"` 加上后续参数。
2. 缺工具时，从对应官方 Releases 选操作系统和 CPU 架构相符的稳定版，核对发布页的 SHA-256 再解压。Windows 可运行 `Get-FileHash -Algorithm SHA256 -LiteralPath '下载文件路径'`；解压后直接调用，无需修改系统 PATH。两者的本地 CLI 可免费使用。受限环境中先记录工具缺口，再继续人工复核或旧请求回归。[Betterleaks Releases](https://github.com/betterleaks/betterleaks/releases) · [oasdiff Releases](https://github.com/oasdiff/oasdiff/releases)

## 用 Betterleaks 扫待发布内容

下面的命令适用于 Betterleaks 1.10.1。使用其他版本前看 `--help`。v2 使用 `fs` 读取目录，关闭联网验证和分析用 `--validate=false --analyze=false`。[v1.10.1 参数](https://github.com/betterleaks/betterleaks/blob/v1.10.1/cmd/root.go) · [v2 迁移说明](https://github.com/betterleaks/betterleaks/blob/main/docs/v2_migration.md)

1. 首次使用先测脱敏和识别。把下面 PowerShell 示例放在空测试目录里执行。写入的是拼接出来的假 GitHub token。预期有一条发现、返回码为 7，报告中找不到假 token 原文。把 `fake-sample.txt` 换成仅含普通说明文字的文件再执行，预期无发现且返回码为 0。两次都用本地文件。

   ```powershell
   ('GITHUB_TOKEN=' + 'ghp_' + 'aB3dE5fG7hI9jK1mN3pQ5rS7tU9vW1xY3zA5') | Set-Content -LiteralPath ./fake-sample.txt
   betterleaks dir ./fake-sample.txt --validation=false --redact=100 --exit-code 7 --report-format json --report-path ./fake-report.json
   $LASTEXITCODE
   ```

   Windows 受限环境中，如果默认正则引擎因缓存目录写入失败而退出，在 1.10.1 的扫描命令加上 `--regex-engine stdlib`，用同样的假密钥和普通文本复测，并记录所用参数。检查是否还有规则加载错误或文件跳过。

2. **发源码包。** 用现有打包脚本出候选包，解压最终 ZIP 到一个空的本地临时目录。下方 `unpacked-release` 是该目录，报告放在它外面。扫完按包内文件清单人工核对 `.env`、私钥文件、日志、备份、真实用户数据和截图。留意嵌套压缩包或跳过的文件。重打包后扫新产物。

   ```sh
   betterleaks dir ./unpacked-release --validation=false --redact=100 --exit-code 7 --report-format json --report-path ./release-secrets.json
   ```

3. **推 Git 代码。** 核对实际要推的源分支、目标分支和远端已知基线。下例从仓库根目录执行，示例是将当前 `HEAD` 推至 `origin/main`。先用 `git log --oneline origin/main..HEAD` 核对范围，再扫描同一范围。首次推送新仓库时检查待公开分支的完整历史，有多个待推分支或标签时覆盖各自新增历史。

   ```sh
   betterleaks git . --log-opts "origin/main..HEAD" --validation=false --redact=100 --exit-code 7 --report-format json --report-path ../push-secrets.json
   ```

4. **读结果并复扫。** 0 表示扫描结束且没有发现，7 表示命中规则。遇到工具报错、扫描中断或文件跳过，记录覆盖缺口。只在本地查看脱敏报告，对外说明规则、位置、影响和处理结果。确认是误报时记录依据。确认是真密钥时暂停当次交付或推送，移出待发内容并检查待推历史。可能已经外泄的凭据由负责人撤销或轮换，修复后复扫相同范围。

## 用 oasdiff 检查接口兼容性

1. **选对两份规格。** 基线取旧版客户端实际使用的已发布 OpenAPI 3 规格，候选取与待发后端对应的规格。记录各自版本或提交号。两份可用本地 YAML 或 JSON。下列命令只接受各自文档内的引用，多文件规格先用项目现有流程合成自包含版本。采用下面的命令时省略 `--open`，它会把对比上传到在线服务。[本地对比说明](https://github.com/oasdiff/oasdiff/blob/v1.41.0/docs/BREAKING-CHANGES.md) · [外部引用说明](https://github.com/oasdiff/oasdiff/blob/v1.41.0/docs/EXTERNAL-REFS.md) · [在线分享说明](https://www.oasdiff.com/docs/free-review)
2. **校验后再比。** 下例用 oasdiff 1.41.0，文件名替换成自己的。先逐份校验，校验出现错误就修正规格。再从旧到新比对，`--fail-on ERR` 让明确的破坏性变更返回失败。查看具体输出，区分接口变化和工具错误。

   ```sh
   oasdiff validate ./baseline.yaml --allow-external-refs=false --fail-on ERR
   oasdiff validate ./candidate.yaml --allow-external-refs=false --fail-on ERR
   oasdiff breaking ./baseline.yaml ./candidate.yaml --allow-external-refs=false --fail-on ERR
   ```

3. **用预约举例。** 旧规格的 `POST /bookings` 请求体里，`note` 是已声明但可省略的字段。在候选规格把它加入 `required`，应报告破坏性改动。保留旧接口的选填行为，或明确提供新版接口并继续服务旧客户端，再用旧版实际请求验证省略 `note` 仍可正常提交，在测试环境继续验预约结果、门店隔离和权限。
4. **没有对应规格时用旧请求回归。** 只有云函数动作名、TypeScript 类型或文字接口表时，从已发布代码、真实旧客户端或版本化测试中找旧参数、返回结构和错误码，在测试环境与候选版核对。把 oasdiff 标成“缺少规格，未跑”或“不适用”，并记录实际通过的回归。如果当前项目准备正式维护 HTTP 规格，优先从实际实现或现有 schema 导出并保留版本。

将结果写入本次发布清单或测试报告。凭据扫描写工具版本、交付文件或 Git 范围、状态与人工复核结果。接口检查写基线、候选、破坏性变更和旧请求回归证据。
