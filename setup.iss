; Inno Setup Script for TI Studio Pro — Complete Installation Wizard
; Handles professional per-user installation, clean process termination, shortcuts, and post-launch.

#define MyAppName "TI Studio Pro"
#define MyAppVersion "3.5.2"
#define MyAppPublisher "TI Studio"
#define MyAppExeName "TI_Studio_Pro.exe"

[Setup]
AppId={{C8471A9A-1F42-4A73-A785-3F5F2B9D900A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DefaultGroupName={#MyAppName}
OutputDir=output
OutputBaseFilename=TI_Studio_Pro_Setup_v{#MyAppVersion}
SetupIconFile=Icon.ico
PrivilegesRequired=lowest
CloseApplications=force
RestartApplications=no
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Main application binaries and libraries
Source: "dist\TI_Studio_Pro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "settings.json,settings_pro.json,custom_rules.json,credentials.txt,license.key,license.json,users_registry.json,oracle_vault.bin,oracle_config.json,USER_DATA\*,*.db,*.sqlite,*.sqlite3"
; Root configuration assets (only copy if doesn't exist to preserve user preferences)
Source: "Icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "Icon.png"; DestDir: "{app}"; Flags: ignoreversion
Source: "settings.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist
Source: "settings_pro.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist
Source: "custom_rules.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist

[Dirs]
Name: "{app}\Output"
Name: "{app}\USER_DATA"

#define MyRawAppId "{C8471A9A-1F42-4A73-A785-3F5F2B9D900A}"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\Icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\Icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--updated"; Flags: nowait; Check: WizardSilent
Filename: "{app}\{#MyAppExeName}"; Parameters: "--updated"; Flags: nowait postinstall skipifsilent; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Check: not WizardSilent

[Code]
function SetEnvironmentVariable(lpName: string; lpValue: Longint): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function GetExistingInstallDir(): String;
var
  Dir: String;
begin
  Dir := '';
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyRawAppId}_is1', 'InstallLocation', Dir) then
    RegQueryStringValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyRawAppId}_is1', 'InstallLocation', Dir);
  Result := Dir;
end;

function IsUpgrade(): Boolean;
begin
  Result := (GetExistingInstallDir() <> '');
end;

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

  // Terminate any running instance of TI_Studio_Pro.exe to prevent file locking
  Exec('taskkill.exe', '/f /im TI_Studio_Pro.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure InitializeWizard();
var
  ExistingDir: String;
  OldVer: String;
  VerText: String;
begin
  ExistingDir := GetExistingInstallDir();
  if ExistingDir <> '' then
  begin
    WizardForm.DirEdit.Text := ExistingDir;
    WizardForm.Caption := 'Update - ' + '{#MyAppName}';
    OldVer := '';
    if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyRawAppId}_is1', 'DisplayVersion', OldVer) then
      RegQueryStringValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyRawAppId}_is1', 'DisplayVersion', OldVer);

    if OldVer <> '' then
      VerText := ' (v' + OldVer + ')'
    else
      VerText := '';

    WizardForm.WelcomeLabel1.Caption := 'Update {#MyAppName}';
    WizardForm.WelcomeLabel2.Caption := 'An existing installation of {#MyAppName}' + VerText + ' was detected in:' + #13#10 +
      ExistingDir + #13#10#13#10 +
      'Setup will update your application to v{#MyAppVersion}. Your settings, databases, and custom rules will be preserved.' + #13#10#13#10 +
      'Click Next to apply the update.';
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // When updating an existing installation, skip directory and ready pages for a fast 1-click update
  if IsUpgrade() and ((PageID = wpSelectDir) or (PageID = wpSelectProgramGroup) or (PageID = wpReady)) then
    Result := True
  else
    Result := False;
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
