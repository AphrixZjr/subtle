# CI：上游更新 → 本机 Windows 构建 → Google Drive 分发

本仓库在自己的 Windows self-hosted runner 上构建 `the-dissidents/subtle` 的最新代码，验证 ZIP 后上传到固定的 Google Drive 文件夹。协作者始终使用同一个只读链接下载。

```text
the-dissidents/subtle main
   ├─ 可选：repository_dispatch（上游接受通知 workflow 后可即时触发）
   └─ fork 每 6 小时同步 upstream/main，枚举每个尚未构建的提交 SHA
                         │
                         ▼
AphrixZjr/subtle 默认分支上的 sync-upstream.yml
   ├─ GitHub 托管 runner → 推送 upstream-sync 分支（至少每 30 天一次）
   └─ 逐个 SHA 调用 local-build-on-dispatch.yml
   └─ self-hosted / Windows / X64 / subtle-build runner
        ├─ controller/：fork 的可信 CI 脚本
        ├─ source/：从上游仓库按 branch/tag/SHA 独立 checkout
        ├─ 把三个 Windows 构建脚本覆盖到 source/ 后构建
        ├─ 验证本次 ZIP、subtle.exe、时间、大小和 SHA-256
        └─ rclone OAuth → subtle-windows-builds
```

## 当前固定资源

- Drive 文件夹：[`subtle-windows-builds`](https://drive.google.com/drive/folders/1Y2Cutr-QaUggJv4VOVc0jfw6eVF3F5nn)
- 文件夹 ID：`1Y2Cutr-QaUggJv4VOVc0jfw6eVF3F5nn`
- 共享权限：知道链接的任何人 = 查看者
- runner：`LAPTOP-IJR4CTRE`，注册到 `AphrixZjr/subtle`
- runner 安装目录：`D:\actions-runner`
- rclone：`C:\subtle-ci\rclone.exe`
- rclone 配置：`C:\subtle-ci\rclone.conf`
- 本地代理：`http://127.0.0.1:10808`（v2rayN；访问 Google API 时必须运行）

`C:\subtle-ci` 已限制为当前 Windows 账号和 SYSTEM 可访问。仓库内的 `ci/rclone.conf`、`ci/client.json`、`ci/client_secret*.json` 和 `ci/ci.env` 均被忽略，不得提交。

## 文件清单

| 文件 | 说明 |
|---|---|
| `../.github/workflows/sync-upstream.yml` | 每 6 小时同步推送、保活、枚举未构建提交 |
| `../.github/workflows/local-build-on-dispatch.yml` | 按确切 SHA 构建和上传；支持手动、dispatch 和可复用调用 |
| `sync-upstream.py` | 将上游源码树同步到独立分支，最长 30 天刷新一次推送 |
| `get-pending-builds.ps1` | 按 Git 提交历史和逐提交成功记录生成队列 |
| `test_commit_pipeline.py` | 本地临时 Git 仓库集成测试，无网络和真实构建 |
| `upstream/notify-fork-build.yml` | 可选的上游即时通知 workflow |
| `../build-windows-local.ps1` | 本机构建包装器与 MSYS2 探测 |
| `upload-to-gdrive.ps1` | 严格验证本次产物并用 rclone 上传 |
| `runner-watchdog.ps1` | 登录后启动并监测代理、runner 和 rclone 授权 |
| `install-runner-watchdog.ps1` | 安装当前用户计划任务与 runner 代理环境 |
| `runner.env.example` | GitHub runner 固定代理配置 |
| `rclone.conf.example` | rclone OAuth 配置结构示例（不含真实值） |
| `ci.env.example` | 本地非敏感参数示例 |

## A. Self-hosted runner

workflow 使用 GitHub 默认标签和该机器的专用标签：

```yaml
runs-on: [self-hosted, windows, x64, subtle-build]
```

现有 runner 保持交互式 `run.cmd` 模式，不注册为 Windows 服务。计划任务 `Subtle CI Runner Watchdog` 使用当前用户的 `Interactive + Limited` 权限，在登录时启动，并每 5 分钟检查一次：

- `127.0.0.1:10808` 不可用时启动 v2rayN；
- 本机 `Runner.Listener` 缺失时通过官方 `run.cmd` 启动 runner；
- 每 24 小时通过固定 Drive folder ID 检查一次 rclone 授权，失败后每小时最多重试一次；
- 写入 `C:\subtle-ci\runner-watchdog.log`，超过 1 MiB 时轮转为 `.log.1`。

watchdog 不会结束或强制重启任何现有 v2rayN/runner 进程，避免打断构建。计划任务只在该 Windows 用户已登录时运行；注销后不接单，这不是完全无人值守的服务配置。

重新安装或更新任务：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ci\install-runner-watchdog.ps1
```

安装器把 `runner-watchdog.ps1` 复制到 `C:\subtle-ci`，把 `runner.env.example` 的三项代理设置合并到 `D:\actions-runner\.env`（保留其它已有变量），并立即执行一次检查。runner 启动时会从 `.env` 读取固定代理；若安装时 runner 正在运行，设置要到下次正常重启才生效。

运行账号必须能访问：

- MSYS2、LLVM 18、MSVC 与 Windows SDK
- fnm/Node、pnpm、cargo
- `C:\subtle-ci`
- 本机 v2rayN 代理

`subtle-build` 已分配给 `LAPTOP-IJR4CTRE`，可确保拥有 rclone、工具链和本机 marker 的机器接单。若重新注册 runner，必须重新添加该标签。

## B. Google Drive 与 rclone

本机已用个人 My Drive OAuth 完成配置，并于 2026-07-12 在应用发布为 **Production** 后重新授权。目标目录通过固定 folder ID 访问；它不必显示在 My Drive 根目录中，workflow 和 watchdog 都会显式传入该 ID。

手动验证（不会显示配置内容）：

```powershell
$env:HTTP_PROXY = 'http://127.0.0.1:10808'
$env:HTTPS_PROXY = 'http://127.0.0.1:10808'
$env:NO_PROXY = '127.0.0.1,localhost'

C:\subtle-ci\rclone.exe --config C:\subtle-ci\rclone.conf lsf gdrive: `
    --drive-root-folder-id=1Y2Cutr-QaUggJv4VOVc0jfw6eVF3F5nn `
    --max-depth 1
```

Production 模式下新签发的 refresh token 不再受 External/Testing 的约 7 天期限限制。rclone 在 access token 过期时会自动使用 refresh token 获取新 access token，并把更新结果写回 `C:\subtle-ci\rclone.conf`；因此该文件必须对运行账号保持可写。

refresh token 本身不会被定时“续期”。用户撤销授权、长期未使用、令牌数量上限或 Google 管理策略仍可能使其失效；watchdog 会发现错误，但不会循环重新授权。此时先检查日志，再人工执行 `rclone config reconnect gdrive:`。

## C. fork workflow

两个 workflow 都必须存在于 fork 的默认分支。公开仓库连续 60 天无活动会被 GitHub 自动停用定时任务；单纯运行 Actions、读取上游不算 fork 的提交活动。

`sync-upstream.yml` 的同步 job 使用 GitHub 托管 runner，赋予该 job `contents: write`，把上游 `main` 的完整源码树同步推送到 fork 的 `upstream-sync` 分支。同步提交保留上游提交作为父节点，CI controller 仍留在 fork `main`。上游 SHA 变化立即在本轮同步中推送；即使上游静默，也最多每 30 天创建一次同步保活提交。因此 Windows 构建失败或本机离线不会阻止已经开始的同步 job 保活。同步不 force push，并发修改会显式失败。工作流不监听该同步分支的 push，避免自触发循环。

轮询 cron 为 `23 */6 * * *`：北京时间 02:23、08:23、14:23、20:23。GitHub 调度可能延迟，因此不是即时 push 通知。已经被停用的 workflow 需要重新 enable，保活只能防止正常运行中的任务再次因静默停用。

支持三种触发：

1. `repository_dispatch`：上游即时通知，事件类型 `upstream-push`；
2. `workflow_dispatch`：手动输入上游 branch、tag 或完整 40 位 SHA；留空构建 `upstream/main`；
3. `schedule`：同步 workflow 每 6 小时检查 `upstream/main`，逐个 SHA 调用构建 workflow。

轮询成功上传后把上游 SHA 与 CI controller SHA 记录到：

```text
C:\subtle-ci\last-successful-build-key
```

逐提交队列另使用以下持久状态（应随 runner 一起备份）：

- `C:\subtle-ci\build-queue-baseline`：启用队列时从最后成功上传的 SHA 初始化，之后不随最新构建前移。
- `C:\subtle-ci\successful-builds\<upstream-sha>.json`：只有 ZIP 上传并读回大小、MD5 验证成功后才写入，记录 upstream SHA、controller SHA 和上传时间。

每轮通过 `git rev-list --reverse --topo-order baseline..HEAD` 枚举所有新增提交，包括合并引入的提交；不比较版本号，不按 tag/release 过滤。即使一次轮询间隔内有多个同版本号提交，也分别生成构建任务。已成功提交跳过，失败提交保留到下一轮重试；单个任务失败不会取消其他提交。每批最多 64 个任务、并行度 1，超过上限的提交留到后续轮询。上游改写历史导致 baseline 不再可达时会显式报错，不静默丢弃队列。

controller 更新时额外重建当前上游 HEAD，不重建所有历史成功提交。同步保活写入独立分支，不改变 controller SHA，因此不会引起无意义的重复构建。手动调用支持 branch/tag/SHA；同一 upstream SHA + controller SHA 已有成功记录时跳过重复构建。运行中的构建不会被新轮询取消。

恢复历史停机时可先手动构建最新上游；首次启用队列以该成功提交为基线，之后保证枚举每个新增的 `main` 可达提交。尚未合并到上游 `main` 的其他分支提交不属于自动轮询范围。

仓库 Variable `GDRIVE_FOLDER_ID` 可覆盖目标。当前 workflow 带有该 fork 专用的非敏感默认 ID，因此未设置 Variable 也能运行。

源码阶段具有以下保护：

- controller 与 source 使用两个独立 checkout 目录；
- source checkout 明确指定 `the-dissidents/subtle`，fork-only SHA 无法混入；
- dispatch 只接受 `refs/heads/main` 与完整 40 位 SHA，并验证实际 checkout 等于该 SHA；
- branch/tag/SHA 构建的是独立 source checkout 的对应 commit，不会因 merge 已是 ancestor 而静默构建较新代码；
- 只把 fork 中受控的三个 Windows 构建脚本覆盖到 source；
- step outputs 传递 SHA 与产物路径，构建脚本不能通过 `GITHUB_ENV` 改写 marker 控制状态；
- 记录实际 upstream SHA 与 controller SHA。

## D. 可选：上游即时通知

fork 的定时轮询已能独立工作。若仍希望上游每次 push 后立即触发：

1. 把 `ci/upstream/notify-fork-build.yml` 提交为上游的 `.github/workflows/notify-fork-build.yml`；
2. 上游配置 Variable `FORK_DISPATCH_REPO=AphrixZjr/subtle`；
3. 上游配置 Secret `FORK_DISPATCH_PAT`，其 token 仅授权 `AphrixZjr/subtle` 的 repository dispatch 所需写权限。

通知 workflow 只监听 `main`，用 `jq` 生成 JSON，避免把 ref/actor 直接插入 shell heredoc。若不愿把 fork 写 token 托管给上游，保持轮询即可。

## 构建与上传验证

本机手动构建：

```powershell
$env:CI = 'true'
./build-windows-local.ps1
```

手动上传当前版本的确切 ZIP：

```powershell
$version = (Get-Content package.json -Raw | ConvertFrom-Json).version
$artifact = Join-Path $PWD "src-tauri\target\release\subtle $version windows x64.zip"
$env:RCLONE_EXE = 'C:\subtle-ci\rclone.exe'
$env:RCLONE_CONFIG = 'C:\subtle-ci\rclone.conf'
$env:GDRIVE_FOLDER_ID = '1Y2Cutr-QaUggJv4VOVc0jfw6eVF3F5nn'
$env:HTTP_PROXY = 'http://127.0.0.1:10808'
$env:HTTPS_PROXY = 'http://127.0.0.1:10808'
./ci/upload-to-gdrive.ps1 -ArtifactPath $artifact
```

上传器拒绝：release 目录外文件、空文件、早于本次构建的 ZIP、缺少或重复 `subtle.exe` 的 ZIP，以及远端读回大小不一致的文件。

## 安全与维护

- 只有托管 runner 上的同步 job 使用 `contents: write` 和临时 checkout 推送凭据；Windows 规划/构建 job 仍使用 `contents: read`，checkout 不持久化凭据。
- OAuth 配置拥有 Drive 权限；runner 应使用专用低权限 Windows 账号或隔离虚拟机，不存放其它敏感文件。
- 上游代码会在同一账号下执行，常驻 Drive token 无法形成强安全边界；高安全场景应把构建与上传拆到不同 runner/账号。
- v2rayN 必须在上传和 token 刷新时运行；代理改变后同步更新 `runner.env.example`、watchdog 参数和 Windows 系统代理。
- Drive 个人配额有限，应定期清理旧 SHA 产物。
- 用无痕窗口检查固定文件夹链接，确认未登录用户只能查看和下载。

## 回归验证

```powershell
actionlint .github/workflows/local-build-on-dispatch.yml .github/workflows/sync-upstream.yml
python -B ci/test_commit_pipeline.py
```

测试覆盖：版本号不变的多个提交、合并提交、较旧失败提交在较新提交成功后仍重试、分批不丢提交、controller 更新、历史改写报错、同步分支源码树一致性、无变化时跳过、30 天保活路径及默认分支隔离。测试只操作临时本地仓库。
