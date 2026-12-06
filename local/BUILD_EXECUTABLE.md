# 本地网关可执行文件构建

可执行文件不能在 Windows 上交叉编译到 Linux/macOS，必须在对应系统或 CI 中分别构建。

## 构建产物

```text
Windows: local/dist/loong-local.exe
Linux:   local/dist/loong-local
macOS:   local/dist/loong-local
```

## Windows

```powershell
powershell -ExecutionPolicy Bypass -File local/scripts/build-windows.ps1
```

## Linux

```bash
chmod +x local/scripts/build-linux.sh
./local/scripts/build-linux.sh
```

## macOS

```bash
chmod +x local/scripts/build-unix.sh
./local/scripts/build-unix.sh
```

## 直接执行 PyInstaller

```powershell
uv run --package loong-local --with pyinstaller pyinstaller `
  --clean --noconfirm `
  --distpath local/dist `
  --workpath local/build `
  local/loong_local.spec
```

## 运行

`config.example.yaml` 已打包进可执行文件。首次启动会复制到用户目录，随后优先读取用户目录配置：

```powershell
.\local\dist\loong-local.exe --run-mode exe --host 127.0.0.1 --port 9528
```

```bash
./local/dist/loong-local --run-mode exe --host 127.0.0.1 --port 9528
```

使用外部配置时：

```powershell
$env:LOONG_LOCAL_CONFIG_PATH = "C:\path\to\config.yaml"
.\local\dist\loong-local.exe --run-mode exe --host 127.0.0.1 --port 9528
```

```bash
export LOONG_LOCAL_CONFIG_PATH="/path/to/config.yaml"
./local/dist/loong-local --host 127.0.0.1 --port 9528
```

配置文件加载只检查 `LOCAL_RUN_MODE`：

```text
LOCAL_RUN_MODE=exe
  -> ~/loong_local/config.yaml
  -> 首次运行从内置 config.example.yaml 复制

其他模式
  -> LOONG_LOCAL_CONFIG_PATH
```

首次启动会创建：

```text
Windows: %USERPROFILE%\loong_local\config.yaml
Linux:   ~/loong_local/config.yaml
macOS:   ~/loong_local/config.yaml
```

后续启动直接读取该用户配置，不会覆盖已有文件。

## Uvicorn 参数文件

`exe` 模式首次启动还会生成 YAML 配置：

```text
~/loong_local/uvicorn.yaml
```

默认内容：

```yaml
host: 127.0.0.1
port: 9528
workers: 1
log_level: info
reload: false
factory: false
```

除以上字段外，还可以添加任意 Uvicorn `run()` 参数，例如：

```yaml
timeout_keep_alive: 5
proxy_headers: true
limit_concurrency: 100
```

首次启动时通过命令行显式传入的其他 Uvicorn 参数也会写入 YAML，例如：

```powershell
.\local\dist\loong-local.exe --run-mode exe --host 127.0.0.1 --port 9528 --timeout-keep-alive 7 --proxy-headers
```

生成的 `uvicorn.yaml` 会包含：

```yaml
host: 127.0.0.1
port: 9528
workers: 1
log_level: info
reload: false
factory: false
proxy_headers: true
timeout_keep_alive: 7
```

重新启动时优先读取该文件，命令行传入的 `--host` / `--port` 等参数会被文件中的值覆盖。

修改端口：

```yaml
host: 127.0.0.1
port: 9600
workers: 1
log_level: info
```

然后直接启动：

```powershell
.\local\dist\loong-local.exe
```

如需临时使用其他参数，删除或备份：

```text
%USERPROFILE%\loong_local\uvicorn.yaml
```

下次启动会按命令行参数重新生成。

运行时数据目录：

```text
Windows: %USERPROFILE%\loong_local
Linux:   ~/loong_local
macOS:   ~/loong_local
```

生成文件包括：

```text
loong_local/
├── config.yaml
├── uvicorn.yaml
├── loong-local.db
├── loong-local.db-shm
├── loong-local.db-wal
└── logs/loong-cloud.log
```

外部配置中的绝对数据库路径和日志路径仍然按原值使用。

## 运行模式参数

只支持：

```text
--run-mode exe
--run-mode uv
```

未指定时自动判断：

```text
PyInstaller 单文件 -> exe
其他               -> uv
```

示例：

```powershell
.\local\dist\loong-local.exe --run-mode exe --host 127.0.0.1 --port 9528
```

```bash
uv run --package loong-local loong-local --run-mode uv --host 127.0.0.1 --port 9528
```

`exe` 模式才使用用户目录配置和用户目录数据；`uv` 模式使用：

```text
LOONG_LOCAL_CONFIG_PATH
```

## 说明

- PyInstaller 会把 Uvicorn、FastAPI、SQLAlchemy、aiosqlite、dependency-injector 等依赖打入单文件。
- `config.example.yaml` 会作为内置配置打包。
- SQLite 和日志不进入可执行文件；exe 模式写入 `~/loong_local`，uv 模式按配置路径写入。
- 单文件首次启动会解压到临时目录。
- 构建产物未签名；macOS 首次运行可能需要：

```bash
xattr -d com.apple.quarantine ./local/dist/loong-local
```

- Linux 可执行文件与构建机 glibc 版本相关，建议在目标发行版或较旧基础镜像中构建。
- Windows 目标机器需要对应的 VC++ Runtime。

## 验证

Windows 已验证：

```text
PyInstaller 构建完成
内置配置加载成功
FastAPI 生命周期启动
```

Linux / macOS 需要在对应环境或 CI 中构建。
