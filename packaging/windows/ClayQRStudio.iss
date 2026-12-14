#define MyAppName "Clay QR Studio"
#define MyAppVersion "1.2.0"
#define MyAppExeName "ClayQRStudio.exe"
[Setup]
AppId={{B1E3BFA4-3C2E-4D0A-9C87-3C4BCA5E1091}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\Clay QR Studio
DefaultGroupName={#MyAppName}
OutputDir=..\..\dist-installer
OutputBaseFilename=Clay-QR-Studio-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
SetupIconFile=..\..\assets\clay-qr-studio.ico
UninstallDisplayIcon={app}\ClayQRStudio.exe
[Files]
Source: "..\..\dist\ClayQRStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Clay QR Studio"; Filename: "{app}\ClayQRStudio.exe"
Name: "{autodesktop}\Clay QR Studio"; Filename: "{app}\ClayQRStudio.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"
[Run]
Filename: "{app}\ClayQRStudio.exe"; Description: "Launch Clay QR Studio"; Flags: postinstall nowait skipifsilent
