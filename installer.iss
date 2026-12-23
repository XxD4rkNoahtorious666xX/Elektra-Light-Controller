#define MyAppName "Elektra Light Controller Qt"
#define MyAppVersion "0.1.0"
#define MyAppExeName "Elektra Light Controller Qt.exe"
#define MyAppModelId "Elektra.LightController.Qt"
[Setup]
AppId=Elektra.LightController.Qt
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Elektra
DefaultDirName={localappdata}\Programs\Elektra\Light Controller Qt
DefaultGroupName=Elektra
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Elektra_Light_Controller_Qt_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\ELC+.ico
SetupIconFile=ELC+.ico


[Languages]
Name: "norwegian"; MessagesFile: "compiler:Languages\Norwegian.isl"

[Tasks]
Name: desktopicon; Description: "Opprett snarvei på skrivebordet"; Flags: unchecked

[Files]
Source: "dist\Elektra Light Controller Qt\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "ELC+.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\ELC+.ico"; IconIndex: 0; AppUserModelID: "{#MyAppModelId}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\ELC+.ico"; IconIndex: 0; AppUserModelID: "{#MyAppModelId}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Start ELC+ Qt"; Flags: nowait postinstall skipifsilent
