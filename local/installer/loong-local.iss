; Loong Local Windows 安装脚本（Inno Setup 6）
; 使用方式见 local/INSTALLER.md

#define MyAppName "Loong Local"
#define MyAppVersion "0.1.0"
#define MyAppExeName "loong-local.exe"
#define MyAppPublisher "Loong Auto"

[Setup]
AppId={{8E6D3E7C-2A24-4E62-9A0B-5F4D9B7A1C31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\Loong Local
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=loong-local-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "config.yaml"; DestDir: "{code:GetWorkDir}"; DestName: "config.yaml"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "uvicorn.yaml"; DestDir: "{code:GetWorkDir}"; DestName: "uvicorn.yaml"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
Name: "{code:GetWorkDir}"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--run-mode exe --config ""{code:GetWorkDir}\config.yaml"""; WorkingDir: "{code:GetWorkDir}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--run-mode exe --config ""{code:GetWorkDir}\config.yaml"""; WorkingDir: "{code:GetWorkDir}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--run-mode exe --config ""{code:GetWorkDir}\config.yaml"""; WorkingDir: "{code:GetWorkDir}"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
var
  WorkDirPage: TInputDirWizardPage;

procedure InitializeWizard;
begin
  WorkDirPage := CreateInputDirPage(
    wpSelectDir,
    '选择工作目录',
    '配置、数据库和日志将保存到该目录。',
    '安装程序会把 config.yaml 解压到工作目录；首次启动时还会生成 uvicorn.yaml、数据库和日志。',
    False,
    ''
  );
  WorkDirPage.Add('工作目录：');
  WorkDirPage.Values[0] := ExpandConstant('{%USERPROFILE}\loong_local');
end;

function GetWorkDir(Param: String): String;
begin
  if Assigned(WorkDirPage) then
    Result := WorkDirPage.Values[0]
  else
    Result := ExpandConstant('{%USERPROFILE}\loong_local');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = WorkDirPage.ID then
  begin
    if Trim(WorkDirPage.Values[0]) = '' then
    begin
      MsgBox('工作目录不能为空。', mbError, MB_OK);
      Result := False;
    end;
  end;
end;
