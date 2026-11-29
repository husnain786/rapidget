; Inno Setup script. Build with: iscc /DAppVersion=1.2.0 tools\windows\rapidget.iss
#ifndef AppVersion
  #error Pass the version with /DAppVersion=x.y.z
#endif

#define AppId "io.github.rapidget.RapidGet"

[Setup]
AppId={#AppId}
AppName=RapidGet
AppVersion={#AppVersion}
AppVerName=RapidGet {#AppVersion}
AppPublisher=RapidGet
AppPublisherURL=https://github.com/husnain786/rapidget
AppSupportURL=https://github.com/husnain786/rapidget/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\RapidGet
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
LicenseFile=..\..\LICENSE
SetupIconFile=..\..\build\rapidget.ico
UninstallDisplayIcon={app}\RapidGet.exe
UninstallDisplayName=RapidGet
OutputDir=..\..\dist
OutputBaseFilename=RapidGet-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: startup; Description: "Start RapidGet in the background when I sign in (needed for the browser button)"
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Old bundled modules must not linger next to the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\RapidGet\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\RapidGet"; Filename: "{app}\RapidGet.exe"
Name: "{autodesktop}\RapidGet"; Filename: "{app}\RapidGet.exe"; Tasks: desktopicon

[Registry]
; Same value platform/windows.py writes. Only set on a first install, so an update keeps the user's choice.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "RapidGet"; \
  ValueData: """{app}\RapidGet.exe"" --background"; Tasks: startup; Check: not IsUpgrade; Flags: uninsdeletevalue

[Run]
Filename: "{app}\RapidGet.exe"; Description: "{cm:LaunchProgram,RapidGet}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\RapidGet.exe"; Flags: nowait; Check: LaunchAfterUpdate

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM RapidGet.exe"; Flags: runhidden; RunOnceId: "StopRapidGet"

[Code]
var
  Upgrade: Boolean;

function InitializeSetup(): Boolean;
begin
  Upgrade := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppId}_is1');
  Result := True;
end;

function IsUpgrade(): Boolean;
begin
  Result := Upgrade;
end;

{ The in-app updater runs setup with /SILENT /LAUNCH=1 and has already quit. }
function LaunchAfterUpdate(): Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:LAUNCH|0}') = '1');
end;
