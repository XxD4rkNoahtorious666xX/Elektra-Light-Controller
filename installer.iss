[Setup]
AppId=Elektra.MovingHeadControl
AppName=Elektra Light Controler
AppVersion=0.8.1
AppPublisher=Elektra
DefaultDirName={localappdata}\Programs\Elektra\Light Controller
DefaultGroupName=Elektra
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Elektra_Light_Controller_Setup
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
Source: "dist\Elektra Light Controller\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Elektra Light Controller"; Filename: "{app}\Elektra Light Controller.exe"; IconFilename: "{app}\_internal\ELC+.ico"
Name: "{autodesktop}\Elektra Light Controller"; Filename: "{app}\Elektra Light Controller.exe"; IconFilename: "{app}\_internal\ELC+.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\Elektra Light Controller.exe"; Description: "Start Elektra Light Controller"; Flags: nowait postinstall skipifsilent