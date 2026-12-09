; Inno Setup script for Embi AI (per-user install, PyInstaller --onedir build).
; Compile with: ISCC.exe /DMyAppVersion=0.4.2 installer\embi.iss
; Expects the PyInstaller output in dist\embi\ (relative to the repository root).

#ifndef MyAppVersion
  #define MyAppVersion "0.4.2"
#endif

#define MyAppName "embi"
#define MyAppPublisher "ThePrinceTrueface"
#define MyAppExeName "embi.exe"
#define MyAppURL "https://github.com/ThePrinceTrueface/embi"

[Setup]
; Fixed GUID: never change it after the first release, it identifies the installed app.
AppId={{6F3B2D8E-4A1C-4E7B-9C2D-5A8E1F0B7D42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
; Per-user install: no administrator rights required.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Needed so the PATH change is broadcast to new terminals.
ChangesEnvironment=yes
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=..\app-icon.ico
OutputDir=..\output
OutputBaseFilename=embi-setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "addtopath"; Description: "Ajouter Embi au PATH utilisateur (utilisable depuis un terminal avec la commande embi)"; GroupDescription: "Options de la ligne de commande :"; Flags: checkedonce

[Files]
; Copy the whole PyInstaller onedir bundle (embi.exe, _internal\ with ffmpeg, ffprobe, assets).
Source: "..\dist\embi\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Comment: "Embi AI - CLI et TUI"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"

[Code]
const
  EnvironmentKey = 'Environment';

// Returns True if Dir is already present in the user PATH (case-insensitive, ';' separated).
function PathContains(const PathValue, Dir: string): Boolean;
begin
  Result := Pos(';' + Lowercase(Dir) + ';', ';' + Lowercase(PathValue) + ';') > 0;
end;

// Removes every occurrence of Dir from a ';' separated PATH value.
function RemoveFromPath(const PathValue, Dir: string): string;
var
  Remaining, Item: string;
  P: Integer;
begin
  Result := '';
  Remaining := PathValue;
  while Remaining <> '' do
  begin
    P := Pos(';', Remaining);
    if P > 0 then
    begin
      Item := Copy(Remaining, 1, P - 1);
      Remaining := Copy(Remaining, P + 1, Length(Remaining) - P);
    end
    else
    begin
      Item := Remaining;
      Remaining := '';
    end;
    if (Item <> '') and (Lowercase(Item) <> Lowercase(Dir)) then
    begin
      if Result <> '' then
        Result := Result + ';';
      Result := Result + Item;
    end;
  end;
end;

procedure AddAppToUserPath();
var
  OldPath: string;
begin
  if not RegQueryStringValue(HKCU, EnvironmentKey, 'Path', OldPath) then
    OldPath := '';
  if PathContains(OldPath, ExpandConstant('{app}')) then
    Exit;
  if OldPath = '' then
    OldPath := ExpandConstant('{app}')
  else
    OldPath := OldPath + ';' + ExpandConstant('{app}');
  RegWriteExpandStringValue(HKCU, EnvironmentKey, 'Path', OldPath);
end;

procedure RemoveAppFromUserPath();
var
  OldPath, NewPath: string;
begin
  if not RegQueryStringValue(HKCU, EnvironmentKey, 'Path', OldPath) then
    Exit;
  NewPath := RemoveFromPath(OldPath, ExpandConstant('{app}'));
  if NewPath <> OldPath then
    RegWriteExpandStringValue(HKCU, EnvironmentKey, 'Path', NewPath);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddAppToUserPath();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveAppFromUserPath();
end;
