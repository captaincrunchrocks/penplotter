; Inno Setup script for the A5 Plotter desktop app.
; Built by GitHub Actions:  iscc /DAppVersion=0.4.0 packaging\A5Plotter.iss
; Installs per user (no admin prompt), so in-app updates run silently.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{83B5170E-FFD4-40E2-A8AB-610657CED6CD}
AppName=A5 Plotter
AppVersion={#AppVersion}
AppVerName=A5 Plotter {#AppVersion}
AppPublisher=A5 Plotter project
DefaultDirName={localappdata}\Programs\A5 Plotter
DefaultGroupName=A5 Plotter
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=A5Plotter-{#AppVersion}-setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\A5Plotter.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\A5Plotter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; remove files from the previous version so old modules never linger
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\A5 Plotter"; Filename: "{app}\A5Plotter.exe"
Name: "{group}\A5 Plotter (simulator)"; Filename: "{app}\A5Plotter.exe"; Parameters: "--sim"
Name: "{autodesktop}\A5 Plotter"; Filename: "{app}\A5Plotter.exe"; Tasks: desktopicon

[Run]
; Runs after a normal install AND after a silent in-app update, so the app comes back by itself.
Filename: "{app}\A5Plotter.exe"; Description: "Start A5 Plotter"; Flags: nowait postinstall
