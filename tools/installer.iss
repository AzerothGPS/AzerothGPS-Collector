; The Windows installer: AzerothGPS-Collector-Setup-<version>.exe (Inno Setup 6).
;
; Per user, no admin prompt: %LOCALAPPDATA%\Programs\AzerothGPS Collector, so the app's self-update can run the next
; Setup exe silently without admin. Start menu shortcut, an optional desktop shortcut, "Launch now" at the end, an
; uninstaller in Apps & features. A running Collector is closed first (it asks, unless silent); a newer version
; installs over the older one in place. The player's settings and upload log live in %LOCALAPPDATA%\AzerothGPS Collector
; (not the install folder): installs, updates and the uninstaller leave them alone.
;
; Built from dist\AzerothGPS Collector (python tools/build_exe.py first), by the release workflow:
;     ISCC /DAppVersion=<version> tools\installer.iss      -> dist\AzerothGPS-Collector-Setup-<version>.exe
; The self-update runs it with /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /relaunch=1.
; Not code-signed.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "AzerothGPS Collector"
#define AppExe "AzerothGPS Collector.exe"

[Setup]
AppId={{EFD46257-53C0-4679-BE8B-2B76DDCD3CD9}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=AzerothGPS
AppPublisherURL=https://azerothgps.com/collector
AppSupportURL=https://github.com/AzerothGPS/AzerothGPS-Collector
AppUpdatesURL=https://azerothgps.com/collector
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
DefaultGroupName={#AppName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SourceDir=..
OutputDir=dist
OutputBaseFilename=AzerothGPS-Collector-Setup-{#AppVersion}
SetupIconFile=collector\ui\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; Headings in sentence case (buttons stay Title Case).
WizardSelectDir=Select destination location
WizardSelectTasks=Select additional tasks
WizardReady=Ready to install
WizardPreparing=Preparing to install
WizardInstalling=Installing
FinishedHeadingLabel=Completing the [name] setup
WizardUninstalling=Uninstall status
AdditionalIcons=Additional shortcuts:
CreateDesktopIcon=Create a &desktop shortcut

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; The previous version's app files (PyInstaller's _internal changes from one version to the next). Only the install
; folder: the player's data is elsewhere.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\AzerothGPS Collector\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch now"; Flags: nowait postinstall skipifsilent
; (the self-update: started again once the new version is in)
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: Relaunch

[Code]
function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:relaunch|0}') = '1');
end;

const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  App, Value: String;
  Code: Integer;
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  App := ExpandConstant('{app}');
  // The app (in the tray, or its "When WoW starts" helper) running from this folder: closed so its files can go.
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith(''' + App +
    '\'', [StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  // Its "Start the app" entry, when it starts this copy (nothing else in the player's Run key is touched).
  if RegQueryStringValue(HKCU, RunKey, '{#AppName}', Value) and (Pos(Lowercase(App + '\'), Lowercase(Value)) > 0) then
    RegDeleteValue(HKCU, RunKey, '{#AppName}');
end;
