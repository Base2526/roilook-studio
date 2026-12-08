#define AppName "RoiLook Studio"
#define AppVersion "0.4.1"

[Setup]
AppId={{FC630D97-014B-4BD8-924D-382C68D7CD91}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=RoiLook Studio
DefaultDirName={localappdata}\Programs\RoiLook Studio
DefaultGroupName=RoiLook Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=RoiLookStudio-Setup-{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\RoiLookStudio.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "thai"; MessagesFile: "compiler:Languages\Thai.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\RoiLookStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\RoiLook Studio"; Filename: "{app}\RoiLookStudio.exe"
Name: "{autodesktop}\RoiLook Studio"; Filename: "{app}\RoiLookStudio.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "สร้างไอคอนบนเดสก์ท็อป"; GroupDescription: "ไอคอนเพิ่มเติม:"

[Run]
Filename: "{app}\RoiLookStudio.exe"; Description: "เปิดร้อยลุค Studio"; Flags: nowait postinstall skipifsilent
