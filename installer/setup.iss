; ==============================================================================
; Multi-Writer Windows Inno Setup Script
; Builds a Windows Setup Wizard with Desktop & Start Menu Shortcuts.
; ==============================================================================

#define MyAppName "Multi-Writer"
#define MyAppVersion "1.3.0"
#define MyAppPublisher "Yonatan Ariel Wolberg"
#define MyAppURL "https://yonatan-ariel-wolberg.github.io/Multi-Writer/"
#define MyAppExeName "Multi-Writer.exe"

[Setup]
; Unique AppId for upgrade detection
AppId={{D37E84B1-39B1-4A56-8A32-9C8E76435F12}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
LicenseFile=..\LICENSE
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
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName={#MyAppName}
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=auto

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked; OnlyBelowVersion: 6.1

[Files]
Source: "..\dist\Multi-Writer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\icon.png"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\MultiWriterStudio\Multi-Writer"; Flags: uninsdeletekey dontcreatekey
Root: HKCU; Subkey: "Software\MultiWriterStudio"; Flags: uninsdeletekeyifempty dontcreatekey

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\Multi-Writer\ollama_models"
Type: filesandordirs; Name: "{localappdata}\Multi-Writer\ollama_bundle"
Type: dirifempty; Name: "{localappdata}\Multi-Writer"
Type: filesandordirs; Name: "{localappdata}\MultiWriterStudio\Multi-Writer"
Type: dirifempty; Name: "{localappdata}\MultiWriterStudio"
Type: filesandordirs; Name: "{userappdata}\MultiWriterStudio\Multi-Writer"
Type: dirifempty; Name: "{userappdata}\MultiWriterStudio"

[Run]
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
