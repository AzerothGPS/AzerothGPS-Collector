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
; The app's look: dark, gold accents, the faded road map and the logo (pictures: tools/make_installer_images.py).
WizardStyle=modern dark hidebevels includetitlebar
WizardBackColor=#0a0b0d
WizardBackImageFile=tools\installer\back-596.png,tools\installer\back-994.png,tools\installer\back-1272.png
WizardImageFile=tools\installer\side-202.png,tools\installer\side-336.png,tools\installer\side-430.png
WizardImageBackColor=#0a0b0d
WizardSmallImageFile=tools\installer\small-58.png,tools\installer\small-97.png,tools\installer\small-124.png
DisableWelcomePage=no
Compression=lzma2
SolidCompression=yes
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[LangOptions]
WelcomeFontName=Segoe UI Semibold
WelcomeFontSize=14

[Messages]
; Headings in sentence case (buttons stay Title Case).
WelcomeLabel1=Welcome to [name]
WelcomeLabel2=This will install [name/ver] for your Windows account (no admin needed).%n%nIt sends what your game collected to azerothgps.com for you. Your settings stay where they are when you update.
WizardSelectDir=Select destination location
WizardSelectTasks=Select additional tasks
WizardReady=Ready to install
WizardPreparing=Preparing to install
WizardInstalling=Installing
FinishedHeadingLabel=Completing the [name] setup
WizardUninstalling=Uninstall status

[CustomMessages]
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
const
  Gold = $4EC1F2;    // (#f2c14e: Inno's colors are $BBGGRR)
  GoldHi = $8AE0FF;  // (#ffe08a)

procedure InitializeWizard;
begin
  // Headings in the app's gold.
  // (the dark style paints every label's text its own color: seFont off lets these keep theirs)
  WizardForm.WelcomeLabel1.StyleElements := WizardForm.WelcomeLabel1.StyleElements - [seFont];
  WizardForm.FinishedHeadingLabel.StyleElements := WizardForm.FinishedHeadingLabel.StyleElements - [seFont];
  WizardForm.PageNameLabel.StyleElements := WizardForm.PageNameLabel.StyleElements - [seFont];
  WizardForm.PageDescriptionLabel.StyleElements := WizardForm.PageDescriptionLabel.StyleElements - [seFont];
  WizardForm.WelcomeLabel1.Font.Color := Gold;
  WizardForm.FinishedHeadingLabel.Font.Color := Gold;
  WizardForm.PageNameLabel.Font.Color := Gold;
  WizardForm.PageDescriptionLabel.Font.Color := GoldHi;
end;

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
