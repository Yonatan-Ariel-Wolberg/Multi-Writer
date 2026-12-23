; ==============================================================================
; Multi-Writer — Windows Inno Setup Installer Script (Per-User / Rootless)
; ==============================================================================
; Script:       installer/setup.iss
; Layer:        Packaging & Scripts
; License:      MIT (Commercial-Safe, Clean-Room Open Source)
; Purpose:      Builds the Windows Setup Wizard (Multi-Writer-Setup.exe) from
;               the PyInstaller --onedir bundle in ..\dist\Multi-Writer\, adding
;               Desktop/Start Menu shortcuts and clean per-user uninstallation.
; Invariants:
;   - Strictly rootless: PrivilegesRequired=lowest installs exclusively into
;     {localappdata}\Programs\Multi-Writer with zero elevation or UAC prompts.
;   - LGPLv3 dynamic linking: ships the complete --onedir PySide6 DLL tree plus
;     LICENSE, THIRD_PARTY_NOTICES.md, SECURITY.md, licenses\, and uninstall.ps1.
;   - Pure declarative Inno Setup: cleans app binaries, HKCU QSettings, and
;     local Ollama caches on uninstall while NEVER touching user manuscripts.
; ==============================================================================

#define MyAppName "Multi-Writer"
#define MyAppVersion "1.4.0"
#define MyAppPublisher "Yonatan Ariel Wolberg"
#define MyAppURL "https://yonatan-ariel-wolberg.github.io/Multi-Writer/"
#define MyAppExeName "Multi-Writer.exe"

[Setup]
; Unique AppId for in-place upgrade detection across releases
AppId={{D37E84B1-39B1-4A56-8A32-9C8E76435F12}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
LicenseFile=..\LICENSE
; Per-user writable install directory (no administrator privileges required)
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\dist
OutputBaseFilename=Multi-Writer-Setup
SetupIconFile=..\icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Enforce strictly rootless per-user installation without UAC escalation
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName={#MyAppName}
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=auto

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; Desktop icon is enabled by default for one-click launch after setup
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked; OnlyBelowVersion: 6.1

[Files]
; Copy full PyInstaller --onedir tree so LGPLv3 PySide6 DLLs remain dynamically linked
Source: "..\dist\Multi-Writer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\icon.png"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\SECURITY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Launch with WorkingDir={userdocs} so the app never treats the install tree as a workspace
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Registry]
; Clean up per-user HKCU QSettings keys on uninstall without creating empty keys on install
Root: HKCU; Subkey: "Software\MultiWriterStudio\Multi-Writer"; Flags: uninsdeletekey dontcreatekey
Root: HKCU; Subkey: "Software\MultiWriterStudio"; Flags: uninsdeletekeyifempty dontcreatekey

[UninstallDelete]
; Remove app binaries, bundled Ollama/TeX runtimes & caches; preserve user documents
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\Multi-Writer\ollama_models"
Type: filesandordirs; Name: "{localappdata}\Multi-Writer\ollama_bundle"
Type: filesandordirs; Name: "{localappdata}\Multi-Writer\tex_bundle"
Type: dirifempty; Name: "{localappdata}\Multi-Writer"
Type: filesandordirs; Name: "{localappdata}\MultiWriterStudio\Multi-Writer"
Type: dirifempty; Name: "{localappdata}\MultiWriterStudio"
Type: filesandordirs; Name: "{userappdata}\MultiWriterStudio\Multi-Writer"
Type: dirifempty; Name: "{userappdata}\MultiWriterStudio"

[Run]
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
