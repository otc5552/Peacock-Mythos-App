; Inno Setup: the standalone laptop bridge, and nothing else.
; No Codex UI, no Electron shell - a tray icon, a listener, and a Quit.
#define AppName "Peacock Mythos Bridge"
#define AppVersion "0.1.4"
#define AppPublisher "Peacock Mythos"

[Setup]
AppId={{6C1B6E36-2A0E-4C77-9B57-3A6C1E1D0001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\PeacockBridge
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputBaseFilename=Peacock.Bridge-{#AppVersion}-win-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
; PyInstaller writes dist\ at the repo root; this file lives two folders down.
Source: "..\..\dist\peacock-bridge.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Starts with Windows: a shortcut in the user's own Startup folder, no service, no admin.
Name: "{userstartup}\{#AppName}"; Filename: "{app}\peacock-bridge.exe"
Name: "{group}\{#AppName}"; Filename: "{app}\peacock-bridge.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\peacock-bridge.exe"; Description: "Start the bridge now"; Flags: nowait postinstall skipifsilent
