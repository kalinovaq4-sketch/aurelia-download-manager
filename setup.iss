#define MyAppVersion "1.0.0"
#define MyAppExeName "AureliaDownloadManager.exe"

[Setup]
AppId=AditSoft-Aurelia-Download-Manager
AppName=Aurelia Download Manager
AppVersion={#MyAppVersion}
AppPublisher=AditSoft Technologies Ltd
AppPublisherURL=https://aditsoftcare.com
AppSupportURL=https://aditsoftcare.com
AppUpdatesURL=https://aditsoftcare.com
AppCopyright=Copyright © 2026 AditSoft Technologies Ltd. All Rights Reserved.
VersionInfoVersion=1.0.0.0
VersionInfoCompany=AditSoft Technologies Ltd
VersionInfoDescription=Aurelia Download Manager
VersionInfoProductName=Aurelia Download Manager
VersionInfoProductVersion=1.0.0.0
VersionInfoTextVersion={#MyAppVersion}
VersionInfoCopyright=Copyright © 2026 AditSoft Technologies Ltd. All Rights Reserved.
DefaultDirName={autopf}\Aurelia Download Manager
DefaultGroupName=Aurelia Download Manager
LicenseFile=LICENSE.txt
CloseApplications=yes
CloseApplicationsFilter=*.exe
RestartApplications=no
SetupIconFile=Aurelia.ico
UninstallDisplayIcon={app}\AureliaDownloadManager.exe
WizardStyle=modern
WizardSizePercent=115,115
DisableWelcomePage=no
DisableReadyPage=no
DisableFinishedPage=no
; These checked-in bitmaps are the fallback project banners. Builds generate
; fresh copies from the project logo and rewrite these paths for compilation.
WizardImageFile=installer\wizard.bmp
WizardSmallImageFile=installer\wizard_small.bmp
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=installer\dist
OutputBaseFilename=AureliaDownloadManager_Setup
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut"; GroupDescription: "Additional options:"; Flags: checkedonce
Name: "startup"; Description: "Start Aurelia Download Manager silently in the System Tray when Windows starts"; GroupDescription: "Additional options:"; Flags: checkedonce
Name: "browserhost"; Description: "Register Browser Auto-Capture Native Messaging Host"; GroupDescription: "Browser integration:"; Flags: unchecked; Check: NativeHostAvailable

[Messages]
WelcomeLabel2=Welcome to Aurelia Download Manager Setup%n%nThis will install Aurelia Download Manager on your computer.%n%nAurelia Download Manager by AditSoft Technologies Ltd delivers:%n  - 16-thread accelerated downloads with resume%n  - Universal web and media capture (YouTube, TikTok, Instagram, X and 1,700+ sites)%n  - Hardware MP3/MP4 converter powered by FFmpeg%n  - Automatic category organization for Video, Music, Documents, Programs and more%n  - SQLite download history for resumed transfers%n%nClick Next to continue.
FinishedHeadingLabel=Setup Complete
FinishedLabel=Setup has finished installing Aurelia Download Manager on your computer.%n%nAurelia Download Manager by AditSoft Technologies Ltd.
ConfirmUninstall=Are you sure you want to completely remove Aurelia Download Manager?

[Files]
Source: "dist\AureliaDownloadManager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Aurelia Download Manager"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{userdesktop}\Aurelia Download Manager"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AureliaDownloadManager"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Tasks: startup; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Google\Chrome\NativeMessagingHosts\com.aditsoft.aurelia"; ValueType: string; ValueData: "{app}\browser_extension\native-messaging-host.json"; Tasks: browserhost; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Edge\NativeMessagingHosts\com.aditsoft.aurelia"; ValueType: string; ValueData: "{app}\browser_extension\native-messaging-host.json"; Tasks: browserhost; Flags: uninsdeletekey

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch Aurelia Download Manager"; Flags: postinstall nowait skipifsilent
Filename: "https://aditsoftcare.com"; Description: "Visit AditSoft Technologies Ltd (aditsoftcare.com)"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
Type: files; Name: "{app}\*.log"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
function NativeHostAvailable: Boolean;
var
  ManifestPath: String;
  HostPath: String;
begin
  ManifestPath := ExpandConstant('{app}\browser_extension\native-messaging-host.json');
  HostPath := ExpandConstant('{app}\AureliaBrowserService.exe');
  Result := (ManifestPath <> '') and (HostPath <> '') and
    FileExists(ManifestPath) and FileExists(HostPath);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ManifestFile: String;
  ManifestText: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  ManifestFile := ExpandConstant('{app}\browser_extension\native-messaging-host.json');
  ManifestText := '{' + #13#10 +
    '  "name": "com.aditsoft.aurelia",' + #13#10 +
    '  "description": "Aurelia Download Manager Native Messaging Host",' + #13#10 +
    '  "path": "' + ExpandConstant('{app}') + '\AureliaBrowserService.exe",' + #13#10 +
    '  "type": "stdio",' + #13#10 +
    '  "allowed_origins": [' + #13#10 +
    '    "chrome-extension://*"' + #13#10 +
    '  ]' + #13#10 +
    '}' + #13#10;
  SaveStringToFile(ManifestFile, ManifestText, False);
end;

procedure StopProcess(const ImageName: String; Force: Boolean);
var
  TaskkillPath: String;
  Parameters: String;
  ResultCode: Integer;
begin
  if ImageName = '' then
    Exit;
  TaskkillPath := ExpandConstant('{sys}\taskkill.exe');
  if (TaskkillPath = '') or (not FileExists(TaskkillPath)) then
    Exit;
  Parameters := '/IM "' + ImageName + '" /T';
  if Force then
    Parameters := '/F ' + Parameters;
  Exec(TaskkillPath, Parameters, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

var
  UninstallRemoveSettings: Boolean;
  UninstallRemoveDownloads: Boolean;
  UninstallCancelled: Boolean;

procedure ShowUninstallOptions();
var
  Form: TForm;
  HeaderPanel: TPanel;
  BodyPanel: TPanel;
  TitleLabel: TNewStaticText;
  SubLabel: TNewStaticText;
  SettingsCheck: TNewCheckBox;
  DownloadsCheck: TNewCheckBox;
  NoteLabel: TNewStaticText;
  CancelButton: TNewButton;
  UninstallButton: TNewButton;
begin
  Form := nil;
  HeaderPanel := nil;
  BodyPanel := nil;
  TitleLabel := nil;
  SubLabel := nil;
  SettingsCheck := nil;
  DownloadsCheck := nil;
  NoteLabel := nil;
  CancelButton := nil;
  UninstallButton := nil;

  UninstallRemoveSettings := True;
  UninstallRemoveDownloads := False;
  UninstallCancelled := False;

  if UninstallSilent() then
    Exit;

  Form := TForm.Create(nil);
  try
    Form.Caption := 'Uninstall Aurelia Download Manager';
    Form.BorderStyle := bsDialog;
    Form.Position := poScreenCenter;
    Form.ClientWidth := 540;
    Form.ClientHeight := 420;
    Form.Color := $0020120B;

    HeaderPanel := TPanel.Create(Form);
    HeaderPanel.Parent := Form;
    HeaderPanel.Left := 0;
    HeaderPanel.Top := 0;
    HeaderPanel.Width := Form.ClientWidth;
    HeaderPanel.Height := 70;
    HeaderPanel.Color := $00FF8800;

    TitleLabel := TNewStaticText.Create(Form);
    TitleLabel.Parent := HeaderPanel;
    TitleLabel.Left := 20;
    TitleLabel.Top := 12;
    TitleLabel.Width := Form.ClientWidth - 40;
    TitleLabel.Height := 24;
    TitleLabel.Caption := 'Uninstall Aurelia Download Manager';
    TitleLabel.Font.Color := clWhite;
    TitleLabel.Font.Style := [fsBold];
    TitleLabel.Font.Size := 13;

    SubLabel := TNewStaticText.Create(Form);
    SubLabel.Parent := HeaderPanel;
    SubLabel.Left := 20;
    SubLabel.Top := 42;
    SubLabel.Width := Form.ClientWidth - 40;
    SubLabel.Height := 18;
    SubLabel.Caption := 'AditSoft Technologies Ltd  •  Choose what you would like to remove';
    SubLabel.Font.Color := $00F8BD38;
    SubLabel.Font.Size := 9;

    BodyPanel := TPanel.Create(Form);
    BodyPanel.Parent := Form;
    BodyPanel.Left := 0;
    BodyPanel.Top := 70;
    BodyPanel.Width := Form.ClientWidth;
    BodyPanel.Height := 320;
    BodyPanel.Color := $0020120B;

    SettingsCheck := TNewCheckBox.Create(Form);
    SettingsCheck.Parent := BodyPanel;
    SettingsCheck.Left := 24;
    SettingsCheck.Top := 30;
    SettingsCheck.Width := Form.ClientWidth - 48;
    SettingsCheck.Height := 24;
    SettingsCheck.Caption := 'Remove application settings, history database, and cache';
    SettingsCheck.Checked := True;
    SettingsCheck.Font.Color := clWhite;
    SettingsCheck.Font.Size := 10;

    DownloadsCheck := TNewCheckBox.Create(Form);
    DownloadsCheck.Parent := BodyPanel;
    DownloadsCheck.Left := 24;
    DownloadsCheck.Top := 70;
    DownloadsCheck.Width := Form.ClientWidth - 48;
    DownloadsCheck.Height := 24;
    DownloadsCheck.Caption := 'Do you want to delete the Aurelia Download Manager category folders';
    DownloadsCheck.Checked := False;
    DownloadsCheck.Font.Color := clWhite;
    DownloadsCheck.Font.Size := 10;

    NoteLabel := TNewStaticText.Create(Form);
    NoteLabel.Parent := BodyPanel;
    NoteLabel.Left := 44;
    NoteLabel.Top := 100;
    NoteLabel.Width := Form.ClientWidth - 72;
    NoteLabel.Height := 40;
    NoteLabel.Caption := 'Leave unchecked to keep all your downloaded videos, music, and files safe.';
    NoteLabel.Font.Color := $00F8BD38;
    NoteLabel.Font.Size := 9;
    NoteLabel.WordWrap := True;

    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Width := 100;
    CancelButton.Height := 32;
    CancelButton.Left := Form.ClientWidth - 100 - 16;
    CancelButton.Top := Form.ClientHeight - 52;
    CancelButton.Caption := 'Cancel';
    CancelButton.ModalResult := mrCancel;

    UninstallButton := TNewButton.Create(Form);
    UninstallButton.Parent := Form;
    UninstallButton.Width := 120;
    UninstallButton.Height := 32;
    UninstallButton.Left := Form.ClientWidth - 120 - 120 - 16;
    UninstallButton.Top := Form.ClientHeight - 52;
    UninstallButton.Caption := 'Uninstall Now';
    UninstallButton.Default := True;
    UninstallButton.ModalResult := mrOk;

    if Form.ShowModal() = mrOk then
    begin
      UninstallRemoveSettings := SettingsCheck.Checked;
      UninstallRemoveDownloads := DownloadsCheck.Checked;
    end
    else
      UninstallCancelled := True;

    finally
    Form.Free;
  end;
end;

function GetUserDownloadsDir: String;
var
  DownloadsPath: String;
begin
  if RegQueryStringValue(HKEY_CURRENT_USER,
    'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders',
    '{374DE290-123F-4565-9164-39C4925E467B}', DownloadsPath) then
  begin
    Result := ExpandConstant(DownloadsPath);
  end
  else
    Result := GetEnv('USERPROFILE') + '\Downloads';
end;

function InitializeUninstall(): Boolean;
begin
  UninstallCancelled := False;
  if not UninstallSilent() then
    ShowUninstallOptions();

  StopProcess('AureliaDownloadManager.exe', False);
  StopProcess('AureliaBrowserService.exe', False);
  Sleep(500);
  StopProcess('AureliaDownloadManager.exe', True);
  StopProcess('AureliaBrowserService.exe', True);
  StopProcess('ffmpeg.exe', True);

  Result := not UninstallCancelled;
end;

procedure RemoveDataDirectory(const DirectoryConstant: String);
var
  Directory: String;
begin
  if DirectoryConstant = '' then
    Exit;
  Directory := ExpandConstant(DirectoryConstant);
  if Directory = '' then
    Exit;
  if DirExists(Directory) then
    DelTree(Directory, True, True, True);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then
    Exit;

  if UninstallSilent() then
    Exit;

  StopProcess('AureliaDownloadManager.exe', True);
  StopProcess('ffmpeg.exe', True);

  if UninstallRemoveSettings then
  begin
    RemoveDataDirectory(ExpandConstant('{localappdata}\AureliaDownloadManager'));
    RemoveDataDirectory(ExpandConstant('{userappdata}\AureliaDownloadManager'));
    RemoveDataDirectory(ExpandConstant('{userappdata}\AditSoft Technologies Ltd\Aurelia Download Manager'));
    RemoveDataDirectory(ExpandConstant('{localappdata}\Aurelia'));
    RemoveDataDirectory(GetEnv('USERPROFILE') + '\.download_manager');
    if RegKeyExists(HKCU, 'Software\AditSoft Technologies Ltd.\Aurelia Download Manager') then
      RegDeleteKeyIncludingSubkeys(HKCU,
        'Software\AditSoft Technologies Ltd.\Aurelia Download Manager');
  end;

  // {userprofile}\Downloads\Aurelia Download Manager is preserved unless the user opts in.
  if UninstallRemoveDownloads and (MsgBox('Do you want to delete the Aurelia Download Manager category folders?', mbConfirmation, MB_DEFBUTTON2) = idOK) then
  begin
    RemoveDataDirectory(GetUserDownloadsDir + '\Aurelia Download Manager');
  end;
end;