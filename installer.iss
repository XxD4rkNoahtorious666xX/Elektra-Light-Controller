[Setup]
AppId=Elektra.MovingHeadControl
AppName=Elektra Moving Head Control
AppVersion=0.8.1
AppPublisher=Elektra
DefaultDirName={localappdata}\Programs\Elektra\Moving Head Control
DefaultGroupName=Elektra
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Elektra_Moving_Head_Control_Setup_0.8.1
SetupIconFile=ELC+.ico
UninstallDisplayIcon={app}\_internal\ELC+.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "norwegian"; MessagesFile: "compiler:Languages\Norwegian.isl"

[Tasks]
Name: "desktopicon"; Description: "Opprett snarvei på skrivebordet"; Flags: unchecked

[Files]
Source: "dist\Elektra Moving Head Control\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Elektra Moving Head Control"; Filename: "{app}\Elektra Moving Head Control.exe"; IconFilename: "{app}\_internal\ELC+.ico"
Name: "{autodesktop}\Elektra Moving Head Control"; Filename: "{app}\Elektra Moving Head Control.exe"; IconFilename: "{app}\_internal\ELC+.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\Elektra Moving Head Control.exe"; Description: "Start Elektra Moving Head Control"; Flags: nowait postinstall skipifsilent