# Windows 安装包

使用 Inno Setup 6 或更高版本制作 Loong Local 安装向导。

## 前置条件

- Windows
- 已安装 [Inno Setup 6+](https://jrsoftware.org/isinfo.php)（已使用 Inno Setup 7 验证）
- 已安装 uv
- 已能构建 `local/dist/loong-local.exe`

## 文件

```text
local/installer/
├── loong-local.iss        # Inno Setup 安装脚本
├── config.yaml            # 安装到工作目录的应用配置
├── uvicorn.yaml           # 安装到工作目录的 Uvicorn 参数
└── build-installer.ps1    # 构建安装包
```

## 构建

```powershell
powershell -ExecutionPolicy Bypass -File local/installer/build-installer.ps1
```

默认会先重新构建 exe。如果 exe 已存在且跳过构建：

```powershell
powershell -ExecutionPolicy Bypass -File local/installer/build-installer.ps1 -SkipExe
```

输出：

```text
local/dist/loong-local-setup.exe
```

## 安装向导

安装界面会增加“工作目录”步骤，默认：

```text
%USERPROFILE%\loong_local
```

安装程序会把：

```text
config.yaml
uvicorn.yaml
```

解压到工作目录。

如果工作目录中已经存在这些文件，不会覆盖。

## 快捷方式

开始菜单和桌面快捷方式实际执行：

```powershell
loong-local.exe --run-mode exe --config "<工作目录>\config.yaml"
```

因此 exe 使用安装时选择的工作目录配置。

工作目录内容：

```text
config.yaml
uvicorn.yaml
loong-local.db
loong-local.db-shm
loong-local.db-wal
logs/
```

## 配置路径

`--config` 会设置：

```text
LOONG_LOCAL_CONFIG_PATH
```

exe 模式下配置文件和运行数据都位于该配置文件所在目录。

## 安装目录

默认程序目录：

```text
%LOCALAPPDATA%\Programs\Loong Local
```

工作目录与程序目录分离，卸载时不会删除工作目录。

## 静默安装

```powershell
.\loong-local-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

静默安装使用默认工作目录：

```text
%USERPROFILE%\loong_local
```

## 工作目录变更

安装后如需修改工作目录：

1. 修改快捷方式参数中的 `--config` 路径；
2. 或重新运行安装程序并选择新的工作目录。

工作目录中的旧配置和数据库不会被自动迁移。

## 编译限制

构建脚本只调用 `ISCC.exe` 编译安装包，不会执行安装程序，也不会写入系统。

编译成功后的产物：

```text
local/dist/loong-local-setup.exe
```
