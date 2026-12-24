; Inno Setup recipe: one Emerus-Setup.exe that installs for the current user only, so Windows doesn't ask for an administrator.
; Run it through packaging/build.ps1. /DTestName="Emerus Test" makes a harmless copy with its own name, for trying the installer.

#ifndef Version
  #define Version "0.1.0"
#endif
#ifndef Source
  #define Source "..\dist\Emerus"
#endif
; /DBarks=folder adds the bark recordings, for your own PC only: they are a real person's voice.
#ifdef Barks
  #define Personal "-with-barks"
#else
  #define Personal ""
#endif
#ifdef TestName
  #define Name TestName
  #define Id "{{0B4C3A52-7D0E-4F0C-9B1C-6A2D5E1F7E57}"
#else
  #define Name "Emerus"
  #define Id "{{6E2F9B1D-5C47-4B8A-A3D6-91C0F47B2E10}"
#endif

[Setup]
AppId={#Id}
AppName={#Name}
AppVersion={#Version}
AppPublisher=Emerus
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\{#Name}
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename={#StringChange(Name, " ", "-")}-Setup-{#Version}{#Personal}
SetupIconFile=..\emerus\ui\mascot\emerus.ico
UninstallDisplayIcon={app}\Emerus.exe
UninstallDisplayName={#Name}
WizardStyle=modern dark
WizardImageFile=out\wizard-large.png
WizardSmallImageFile=out\wizard-small.png
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel1=Welcome to [name]
WelcomeLabel2=This installs [name/ver] on your computer.%n%nEmerus is a private assistant: speech recognition and the voice run on this PC, and your recordings are never saved.%n%nYou don't need Python, an account or an internet connection.
FinishedLabel=[name] is installed. Say "Hey Emerus", or click its icon in the system tray.

[Tasks]
Name: "startup"; Description: "Start {#Name} when I sign in to Windows"; Flags: unchecked
Name: "desktopicon"; Description: "Put an icon on the desktop"; Flags: unchecked

[InstallDelete]
; An update replaces the program completely, so no old files stay behind. Your data isn't in this folder.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
#ifdef Barks
Source: "{#Barks}\*.wav"; DestDir: "{app}\_internal\emerus\ui\barks"; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\Emerus.exe"; AppUserModelID: "Emerus"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\Emerus.exe"; AppUserModelID: "Emerus"; Tasks: desktopicon
Name: "{userstartup}\{#Name}"; Filename: "{app}\Emerus.exe"; AppUserModelID: "Emerus"; Tasks: startup

[Run]
Filename: "{app}\Emerus.exe"; Description: "Start {#Name} now"; Flags: nowait postinstall skipifsilent

[Code]
function CloseEmerus(): Boolean;
var
  Code: Integer;
begin
  // Emerus puts the Windows proxy setting back when it closes, so it has to close by itself.
  Result := True;
  if FileExists(ExpandConstant('{app}\Emerus.exe')) then
    Result := Exec(ExpandConstant('{app}\Emerus.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not CloseEmerus() then
    Result := '{#Name} is still running. Right-click its icon in the system tray, choose Quit Emerus, then try again.';
end;

function InitializeUninstall(): Boolean;
begin
  Result := CloseEmerus();
  if not Result then
    SuppressibleMsgBox('{#Name} is still running. Right-click its icon in the system tray, choose Quit Emerus, then try again.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and not UninstallSilent() then
    MsgBox('Your reminders and settings are still in ' + ExpandConstant('{%USERPROFILE}') + '\.emerus, in case you install {#Name} again.' + #13#10#13#10
           + 'Delete that folder if you don''t want them any more.', mbInformation, MB_OK);
end;
