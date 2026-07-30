#define AppName "Everend Utensils"
#define AppVersion "1.1.0"
#define AppPublisher "SoleipDreams"
#define DistDir "..\..\build\Everend Utensils"

[Setup]
AppId={{B78F0DF6-6C5D-44C0-8F4D-7A8D4B6A8B20}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\Everend Utensils
DefaultGroupName=Everend Utensils
OutputDir=..\..\dist\installer
OutputBaseFilename=EverendUtensils-{#AppVersion}-Setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\main.exe

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\resources\ffmpeg\ffmpeg.exe"; DestDir: "{app}\resources\ffmpeg"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\Everend Utensils"; Filename: "{app}\main.exe"
Name: "{autodesktop}\Everend Utensils"; Filename: "{app}\main.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Run]
Filename: "{app}\main.exe"; Description: "Iniciar Everend Utensils"; Flags: nowait postinstall skipifsilent
