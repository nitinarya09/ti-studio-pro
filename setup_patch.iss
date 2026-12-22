; Inno Setup Patch Script for TI Studio Pro
; Lightweight in-place update patch sharing the identical AppId.
; Detects existing installation, overwrites binaries & assets, and re-launches the application.

#define MyAppName "TI Studio Pro"
#define MyAppVersion "3.5.2"
#define MyAppPublisher "TI Studio"
#define MyAppExeName "TI_Studio_Pro.exe"

[Setup]
AppId={{C8471A9A-1F42-4A73-A785-3F5F2B9D900A}
AppName={#MyAppName} (Patch Update)
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} Patch v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
UsePreviousAppDir=yes
CreateAppDir=yes
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
DisableFinishedPage=no
OutputDir=output
OutputBaseFilename=TI_Studio_Pro_Patch_Setup
SetupIconFile=Icon.ico
PrivilegesRequired=lowest
CloseApplications=force
RestartApplications=no
Compression=lzma2/ultra
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Overwrite application binaries, web distribution, and libraries
Source: "dist\TI_Studio_Pro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "settings.json,settings_pro.json,custom_rules.json,credentials.txt,license.key,license.json,users_registry.json,oracle_vault.bin,oracle_config.json,USER_DATA\*,*.db,*.sqlite,*.sqlite3"
Source: "Icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "Icon.png"; DestDir: "{app}"; Flags: ignoreversion
Source: "settings.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist
Source: "settings_pro.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist
Source: "custom_rules.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\Icon.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\Icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--updated"; Flags: nowait; Check: WizardSilent
Filename: "{app}\{#MyAppExeName}"; Parameters: "--updated"; Flags: nowait postinstall skipifsilent; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Check: not WizardSilent

[Code]
function SetEnvironmentVariable(lpName: string; lpValue: Longint): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  // Clear stale PyInstaller environment variables
  SetEnvironmentVariable('_MEIPASS', 0);
  SetEnvironmentVariable('_MEIPASS2', 0);
  SetEnvironmentVariable('TCL_LIBRARY', 0);
  SetEnvironmentVariable('TK_LIBRARY', 0);

  // Terminate any running instance of TI_Studio_Pro.exe to avoid file locks
  Exec('taskkill.exe', '/f /im TI_Studio_Pro.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CleanLegacyCodeInDir(const DirPath: String);
var
  FindRec: TFindRec;
  ItemPath: String;
  Ext: String;
  LowerName: String;
begin
  if not DirExists(DirPath) then Exit;
  if FindFirst(DirPath + '\*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          ItemPath := DirPath + '\' + FindRec.Name;
          if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          begin
            if CompareText(FindRec.Name, '__pycache__') = 0 then
              DelTree(ItemPath, True, True, True)
            else
              CleanLegacyCodeInDir(ItemPath);
          end
          else
          begin
            Ext := LowerCase(ExtractFileExt(FindRec.Name));
            LowerName := LowerCase(FindRec.Name);
            if (Ext = '.py') or (Ext = '.pyc') or (Ext = '.pyo') or (Pos('.cp312-', LowerName) > 0) then
              DeleteFile(ItemPath);
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure CleanLegacyInternalArtifacts(const AppDir: String);
var
  InternalDir: String;
  FindRec: TFindRec;
  LowerName: String;
begin
  if DirExists(AppDir + '\__pycache__') then
    DelTree(AppDir + '\__pycache__', True, True, True);

  InternalDir := AppDir + '\_internal';
  if not DirExists(InternalDir) then Exit;

  // Purge stale .py/.pyc/__pycache__ from legacy code subdirs while preserving .db, .json, USER_DATA, etc.
  CleanLegacyCodeInDir(InternalDir + '\POL Analyser');
  CleanLegacyCodeInDir(InternalDir + '\PayRoll Analyser');
  CleanLegacyCodeInDir(InternalDir + '\POL Downloader');
  CleanLegacyCodeInDir(InternalDir + '\services');
  CleanLegacyCodeInDir(InternalDir + '\core');
  CleanLegacyCodeInDir(InternalDir + '\infrastructure');
  CleanLegacyCodeInDir(InternalDir + '\web');

  // Remove orphaned Python 3.12 runtime/extension binaries at _internal root
  DeleteFile(InternalDir + '\python312.dll');
  if FindFirst(InternalDir + '\*.cp312-*.pyd', FindRec) then
  begin
    try
      repeat
        LowerName := LowerCase(FindRec.Name);
        if Pos('.cp312-', LowerName) > 0 then
          DeleteFile(InternalDir + '\' + FindRec.Name);
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    CleanLegacyInternalArtifacts(ExpandConstant('{app}'));
  end
  else if CurStep = ssPostInstall then
  begin
    SetEnvironmentVariable('_MEIPASS', 0);
    SetEnvironmentVariable('_MEIPASS2', 0);
  end;
end;
