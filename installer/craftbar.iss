; CraftBar-Setup.exe: the web installer of CraftBar (Inno Setup 6).
; Build: installer\fetch_tools.ps1, then ISCC installer\craftbar.iss /DMyVersion=<x.y.z> /O<dist>
; The wizard installs only the setup files ({app}\setup); the components (code, ComfyUI, PhotoCraft, models)
; are downloaded straight into {app} by the bundled engine.ps1, started by the bundled bootstrap.ps1 once it
; has fetched the latest release's component list (components.json: data only; no script is ever downloaded
; and run). The page "Downloading and installing the components" reads the engine's progress every 300 ms.
; Switches: /UPDATE (an existing install: straight to the progress page), /NOMODELS (tests: no models),
; and the standard /DIR=, /SILENT, /VERYSILENT, /LOG=.
; Texts are in lang\fr.isl and lang\en.isl; this file stays ASCII.

#ifndef MyVersion
  #define MyVersion "0.0.0"
#endif

[Setup]
AppId={{8C2F6B1E-5D4A-4E7B-9A31-C0F7E2B4D915}
AppName=CraftBar
AppVersion={#MyVersion}
AppVerName=CraftBar {#MyVersion}
AppPublisher=lampshaaade
AppPublisherURL=https://github.com/lampshaaade/craftbar
AppSupportURL=https://github.com/lampshaaade/craftbar/issues
VersionInfoVersion={#MyVersion}
VersionInfoCompany=lampshaaade
VersionInfoDescription=CraftBar installer
VersionInfoProductName=CraftBar
VersionInfoProductVersion={#MyVersion}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DefaultDirName={code:DefaultDir}
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableDirPage=no
DisableReadyPage=yes
CloseApplications=no
; RedirectionGuard is inherited by the engine and makes uv fail (os error 448) on the junctions it
; creates under .uv; this per-user installer only writes in the folder the user chose.
RedirectionGuard=no
OutputBaseFilename=CraftBar-Setup
UninstallDisplayIcon={app}\CraftBar-Setup.exe
UninstallDisplayName=CraftBar
LicenseFile=..\LICENSE
WizardStyle=modern
ShowLanguageDialog=no
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl,lang\fr.isl"
Name: "en"; MessagesFile: "compiler:Default.isl,lang\en.isl"

[Files]
Source: "bin\uv.exe"; DestDir: "{app}\setup"; Flags: ignoreversion
Source: "bin\7zr.exe"; DestDir: "{app}\setup"; Flags: ignoreversion
Source: "engine.ps1"; DestDir: "{app}\setup"; Flags: ignoreversion
Source: "bootstrap.ps1"; DestDir: "{app}\setup"; Flags: ignoreversion
Source: "desktop.ps1"; DestDir: "{app}\setup"; Flags: ignoreversion
Source: "processes.ps1"; DestDir: "{app}\setup"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "vitmatte"; Description: "{cm:VitmatteTask}"; GroupDescription: "{cm:OptionsGroup}"

[Icons]
Name: "{autoprograms}\CraftBar"; Filename: "{app}\CraftBar\.venv\Scripts\pythonw.exe"; Parameters: "-m craftbar.launch"; WorkingDir: "{app}\CraftBar"; IconFilename: "{app}\PhotoCraft\photocraft.exe"
Name: "{autodesktop}\CraftBar"; Filename: "{app}\CraftBar\.venv\Scripts\pythonw.exe"; Parameters: "-m craftbar.launch"; WorkingDir: "{app}\CraftBar"; IconFilename: "{app}\PhotoCraft\photocraft.exe"; Tasks: desktopicon

[Code]
const
  GB = 1000000000;
  MinFreeGB = 30;
  DRIVE_FIXED = 3;
  ExitBase = 100;
  LB_SETTOPINDEX = $0197;
  BM_CLICK = $00F5;   { setup exit code = 100 + engine exit code when the components are not all installed }
  PROCESS_QUERY_LIMITED_INFORMATION = $1000;
  STILL_ACTIVE = 259;
  ERROR_ACCESS_DENIED = 5;
  NoPidTicks = 100;   { 100 ticks of 300 ms = 30 s without a progress file (or its pid=) after the start }

function GetDriveType(lpRootPathName: String): Longword;
  external 'GetDriveTypeW@kernel32.dll stdcall';
function SetTimer(hWnd, nIDEvent, uElapse, lpTimerFunc: Longword): Longword;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd, uIDEvent: Longword): BOOL;
  external 'KillTimer@user32.dll stdcall';
function OpenProcess(dwDesiredAccess: Longword; bInheritHandle: BOOL; dwProcessId: Longword): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function GetExitCodeProcess(hProcess: THandle; var lpExitCode: Longword): BOOL;
  external 'GetExitCodeProcess@kernel32.dll stdcall';
function CloseHandle(hObject: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

var
  LicPage: TWizardPage;
  LicMemo: TNewMemo;
  LicCheck: TNewCheckBox;
  DirFreeLabel: TNewStaticText;
  PrevDirChange: TNotifyEvent;

  ProgPage: TWizardPage;
  ItemsList: TNewCheckListBox;
  FileLabel, FileStats, TotalStats, StatusLabel: TNewStaticText;
  FileBar, TotalBar: TNewProgressBar;
  CancelBtn, RetryBtn: TNewButton;

  LaunchCheck: TNewCheckBox;
  TimerId: Longword;
  LastRunning: Integer;
  EngineStarted, CancelRequested, UpdateMode: Boolean;
  EngineState, LastText, ProgressPath: String;
  ItemIds: TArrayOfString;
  SilentCode: Integer;
  OwnerPid: Longword;      { bootstrap.ps1's PID, from the pid= line of the progress file }
  TicksWithoutPid: Integer;

  { ComfyUI Desktop already installed (bootstrap.ps1 -Detect) }
  DeskPage: TWizardPage;
  DeskCount: Integer;
  DeskIds, DeskNames, DeskPaths, DeskVersions: TArrayOfString;
  DeskOk: array of Boolean;
  DeskModels: String;
  DeskRadios: array of TNewRadioButton;
  SeparateRadio, ModelsDeskRadio, ModelsOwnRadio: TNewRadioButton;
  PrevDeskId, PrevModelsTo: String;   { /UPDATE: the choice made at installation, from CraftBar\config.toml }

{ ------------------------------------------------------------------ helpers }

function HasSwitch(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
      Result := True;
end;

{ A quoted path for a command line; a trailing backslash would escape the closing quote. }
function QuotePath(const Path: String): String;
begin
  if (Length(Path) > 0) and (Path[Length(Path)] = '\') then
    Result := '"' + Path + '."'
  else
    Result := '"' + Path + '"';
end;

{ 64-bit Windows PowerShell, also from this 32-bit Setup. }
function PowerShellExe: String;
begin
  Result := ExpandConstant('{win}\Sysnative\WindowsPowerShell\v1.0\powershell.exe');
  if not FileExists(Result) then
    Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

function FreeBytes(const Dir: String): Int64;
var
  Free, Total: Int64;
  Drive: String;
begin
  Result := -1;
  Drive := ExtractFileDrive(Dir);
  if Drive = '' then
    Exit;
  if GetSpaceOnDisk64(AddBackslash(Drive), Free, Total) then
    Result := Free;
end;

{ "4,1" (tenths of GB, decimal units as in the mock-up) }
function FormatGB(Bytes: Int64): String;
var
  Tenths: Int64;
begin
  if Bytes < 0 then
    Bytes := 0;
  Tenths := (Bytes + 50000000) div 100000000;
  Result := IntToStr(Tenths div 10) + CustomMessage('DecSep') + IntToStr(Tenths mod 10);
end;

function FormatDuration(Secs: Int64): String;
begin
  if Secs >= 3600 then
    Result := IntToStr(Secs div 3600) + ' h ' + Format('%.2d', [Integer((Secs mod 3600) div 60)]) + ' min'
  else if Secs >= 60 then
    Result := IntToStr(Secs div 60) + ' min ' + Format('%.2d', [Integer(Secs mod 60)]) + ' s'
  else
    Result := IntToStr(Secs) + ' s';
end;

function Permille(Done, Total: Int64): Integer;
begin
  Result := 0;
  if Total > 0 then
  begin
    if Done >= Total then
      Result := 1000
    else if Done > 0 then
      Result := Integer((Done * 1000) div Total);
  end;
end;

{ "4,1 / 9,4 Go", or "21 / 143 Mo" under 1 GB }
function FormatPair(Done, Total: Int64): String;
begin
  if Total < GB then
    Result := IntToStr((Done + 500000) div 1000000) + ' / ' + IntToStr((Total + 500000) div 1000000) + ' ' +
              CustomMessage('UnitMB')
  else
    Result := FormatGB(Done) + ' / ' + FormatGB(Total) + ' ' + CustomMessage('UnitGB');
end;

{ "x / y Go - 38 Mo/s - reste 2 min 20 s" }
function Stats(Done, Total, Speed: Int64): String;
begin
  Result := FormatPair(Done, Total);
  if Speed > 0 then
  begin
    Result := Result + '   ' + #$00B7 + '   ' + IntToStr((Speed + 500000) div 1000000) + ' ' + CustomMessage('UnitMBs');
    if Total > Done then
      Result := Result + '   ' + #$00B7 + '   ' +
        FmtMessage(CustomMessage('TimeLeft'), [FormatDuration((Total - Done) div Speed + 1)]);
  end;
end;

{ A question with its default answer when nobody can answer it: SuppressibleMsgBox only suppresses
  under /SUPPRESSMSGBOXES, and /VERYSILENT alone would otherwise stop on a message box. }
function Ask(const Text: String; Typ: TMsgBoxType; Buttons, Default: Integer): Integer;
var
  Silent: Boolean;
begin
  if IsUninstaller then
    Silent := UninstallSilent
  else
    Silent := WizardSilent;
  if Silent then
  begin
    Log('(silent) ' + Text);
    Result := Default;
  end
  else
    Result := SuppressibleMsgBox(Text, Typ, Buttons, Default);
end;

{ ------------------------------------------------------------------ default folder, checks }

{ The fixed drive with the most free space, any drive other than C: with >= 30 GB free first. }
function DefaultDir(Param: String): String;
var
  I: Integer;
  Root, BestOther, BestAny: String;
  Free, Total, BestOtherFree, BestAnyFree, MinFree: Int64;
begin
  BestOther := '';
  BestAny := '';
  BestOtherFree := -1;
  BestAnyFree := -1;
  MinFree := Int64(MinFreeGB) * GB;
  for I := Ord('C') to Ord('Z') do
  begin
    Root := Chr(I) + ':\';
    if GetDriveType(Root) = DRIVE_FIXED then
      if GetSpaceOnDisk64(Root, Free, Total) then
      begin
        if (I <> Ord('C')) and (Free >= MinFree) and (Free > BestOtherFree) then
        begin
          BestOther := Root;
          BestOtherFree := Free;
        end;
        if Free > BestAnyFree then
        begin
          BestAny := Root;
          BestAnyFree := Free;
        end;
      end;
  end;
  if BestOther <> '' then
    Result := BestOther + 'CraftBar'
  else if BestAny <> '' then
    Result := BestAny + 'CraftBar'
  else
    Result := ExpandConstant('{sd}\CraftBar');
end;

function HasNvidia: Boolean;
begin
  Result := FileExists(ExpandConstant('{win}\Sysnative\nvidia-smi.exe')) or
            FileExists(ExpandConstant('{sys}\nvidia-smi.exe'));
  if not Result and IsWin64 then
    Result := FileExists(ExpandConstant('{commonpf64}\NVIDIA Corporation\NVSMI\nvidia-smi.exe'));
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  SilentCode := 0;
  EngineState := '';
  if not HasNvidia then
  begin
    Log('nvidia-smi not found');
    Result := Ask(CustomMessage('NoNvidia'), mbConfirmation, MB_OKCANCEL, IDOK) = IDOK;
  end;
end;

const
  KeptMarker = 'craftbar-kept.txt';

{ What an uninstall left behind on purpose: the marker it wrote, plus only models, outputs and logs. }
function IsKeptLeftover(const Dir: String): Boolean;
var
  F: TFindRec;
begin
  Result := FileExists(AddBackslash(Dir) + KeptMarker);
  if not Result then
    Exit;
  if FindFirst(AddBackslash(Dir) + '*', F) then
  try
    repeat
      if (F.Name <> '.') and (F.Name <> '..') and (CompareText(F.Name, KeptMarker) <> 0) and
         (CompareText(F.Name, 'models') <> 0) and (CompareText(F.Name, 'outputs') <> 0) and
         (CompareText(F.Name, 'logs') <> 0) then
      begin
        Result := False;
        Break;
      end;
    until not FindNext(F);
  finally
    FindClose(F);
  end;
end;

{ A CraftBar folder: an installation (complete, or interrupted before the code arrived), or what an
  uninstall kept (models, images): a reinstall goes back there and reuses them. }
function InstallExistsIn(const Dir: String): Boolean;
begin
  Result := FileExists(AddBackslash(Dir) + 'CraftBar\pyproject.toml') or
            FileExists(AddBackslash(Dir) + 'setup\engine.ps1') or
            IsKeptLeftover(Dir);
end;

function IsEmptyDir(const Dir: String): Boolean;
var
  F: TFindRec;
begin
  Result := True;
  if FindFirst(AddBackslash(Dir) + '*', F) then
  try
    repeat
      if (F.Name <> '.') and (F.Name <> '..') then
      begin
        Result := False;
        Break;
      end;
    until not FindNext(F);
  finally
    FindClose(F);
  end;
end;

{ An existing folder with other things in it (not a CraftBar installation): CraftBar goes into a
  CraftBar subfolder, so that its uninstaller can never touch what was there. }
function NeedsSubfolder(const Dir: String): Boolean;
begin
  Result := DirExists(Dir) and not IsEmptyDir(Dir) and not InstallExistsIn(Dir);
end;

{ ------------------------------------------------------------------ ComfyUI Desktop }

{ Finds the ComfyUI Desktop installs with bootstrap.ps1 -Detect (count=, install=id|name|path|version|ok,
  models=). Nothing found, or PowerShell failing: DeskCount = 0 and the installation is unchanged. }
procedure DetectDesktop;
var
  Raw: AnsiString;
  Lines, Parts: TStringList;
  I, P, Code, N: Integer;
  Line, Key, Value, OutFile: String;
begin
  DeskCount := 0;
  DeskModels := '';
  try
    ExtractTemporaryFile('bootstrap.ps1');
    ExtractTemporaryFile('desktop.ps1');
    OutFile := ExpandConstant('{tmp}\desktop.txt');
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
                '-NoProfile -ExecutionPolicy Bypass -File ' + QuotePath(ExpandConstant('{tmp}\bootstrap.ps1')) +
                ' -Detect ' + QuotePath(OutFile), '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    begin
      Log('ComfyUI Desktop detection did not run (' + IntToStr(Code) + ')');
      Exit;
    end;
    if not LoadStringFromFile(OutFile, Raw) then
      Exit;
  except
    Log('ComfyUI Desktop detection failed: ' + GetExceptionMessage);
    Exit;
  end;
  Lines := TStringList.Create;
  Parts := TStringList.Create;
  try
    Lines.Text := Utf8Decode(Raw);
    Parts.Delimiter := '|';
    Parts.StrictDelimiter := True;
    N := 0;
    for I := 0 to Lines.Count - 1 do
    begin
      Line := Lines[I];
      P := Pos('=', Line);
      if P = 0 then
        Continue;
      Key := Copy(Line, 1, P - 1);
      Value := Copy(Line, P + 1, Length(Line));
      if Key = 'models' then
        DeskModels := Value
      else if Key = 'install' then
      begin
        Parts.DelimitedText := Value;
        if Parts.Count < 5 then
          Continue;
        SetArrayLength(DeskIds, N + 1);
        SetArrayLength(DeskNames, N + 1);
        SetArrayLength(DeskPaths, N + 1);
        SetArrayLength(DeskVersions, N + 1);
        SetArrayLength(DeskOk, N + 1);
        DeskIds[N] := Parts[0];
        DeskNames[N] := Parts[1];
        DeskPaths[N] := Parts[2];
        DeskVersions[N] := Parts[3];
        DeskOk[N] := Parts[4] = '1';
        N := N + 1;
      end;
    end;
    DeskCount := N;
  finally
    Parts.Free;
    Lines.Free;
  end;
  Log('ComfyUI Desktop installs found: ' + IntToStr(DeskCount));
end;

{ /UPDATE: keep the choice made at installation (written by the engine in CraftBar\config.toml). }
procedure ReadPreviousDesktopChoice;
var
  Raw: AnsiString;
  Lines: TStringList;
  I, P: Integer;
  Line: String;
begin
  PrevDeskId := '';
  PrevModelsTo := 'desktop';
  if not LoadStringFromFile(AddBackslash(WizardForm.PrevAppDir) + 'CraftBar\config.toml', Raw) then
    Exit;
  Lines := TStringList.Create;
  try
    Lines.Text := Utf8Decode(Raw);
    for I := 0 to Lines.Count - 1 do
    begin
      Line := Trim(Lines[I]);
      if Pos('install_id = "', Line) = 1 then
      begin
        PrevDeskId := Copy(Line, 15, Length(Line));
        P := Pos('"', PrevDeskId);
        if P > 0 then
          PrevDeskId := Copy(PrevDeskId, 1, P - 1);
      end
      else if Pos('extra_model_paths = ', Line) = 1 then
        PrevModelsTo := 'craftbar';
    end;
  finally
    Lines.Free;
  end;
end;

{ The Desktop install chosen on the page ('' = a separate ComfyUI). }
function ChosenDesktopId: String;
var
  I: Integer;
begin
  Result := '';
  if UpdateMode then
  begin
    Result := PrevDeskId;
    Exit;
  end;
  for I := 0 to DeskCount - 1 do
    if DeskRadios[I].Checked then
      Result := DeskIds[I];
end;

function ModelsToDesktop: Boolean;
begin
  if UpdateMode then
    Result := PrevModelsTo = 'desktop'
  else
    Result := (DeskModels <> '') and (DeskCount > 0) and ModelsDeskRadio.Checked;
end;

{ Space needed in the install folder: no ComfyUI (2 GB) with Desktop, and no models (about 22 GB) when
  they go to Desktop's folders. }
function NeededGB: Integer;
begin
  Result := MinFreeGB;
  if ChosenDesktopId <> '' then
  begin
    Result := Result - 2;
    if ModelsToDesktop then
      Result := Result - 22;
  end;
end;

procedure DeskChoiceClick(Sender: TObject);
begin
  ModelsDeskRadio.Enabled := (ChosenDesktopId <> '') and (DeskModels <> '');
  ModelsOwnRadio.Enabled := ChosenDesktopId <> '';
  if not ModelsDeskRadio.Enabled then
    ModelsOwnRadio.Checked := True;
end;

procedure CreateDesktopPage;
var
  I, Y: Integer;
  Intro, ModelsLabel: TNewStaticText;
  Panel: TPanel;
  AnyChecked: Boolean;
begin
  DeskPage := CreateCustomPage(LicPage.ID, CustomMessage('DeskTitle'), CustomMessage('DeskDesc'));
  Intro := TNewStaticText.Create(DeskPage);
  Intro.Parent := DeskPage.Surface;
  Intro.Width := DeskPage.SurfaceWidth;
  Intro.WordWrap := True;
  Intro.Caption := CustomMessage('DeskIntro');
  Y := Intro.Top + Intro.Height + ScaleY(10);
  SetArrayLength(DeskRadios, DeskCount);
  AnyChecked := False;
  for I := 0 to DeskCount - 1 do
  begin
    DeskRadios[I] := TNewRadioButton.Create(DeskPage);
    DeskRadios[I].Parent := DeskPage.Surface;
    DeskRadios[I].Top := Y;
    DeskRadios[I].Width := DeskPage.SurfaceWidth;
    DeskRadios[I].Height := ScaleY(20);
    DeskRadios[I].Caption := FmtMessage(CustomMessage('DeskUse'), [DeskNames[I], DeskPaths[I], DeskVersions[I]]);
    if not DeskOk[I] then
    begin
      DeskRadios[I].Caption := DeskRadios[I].Caption + CustomMessage('DeskTooOld');
      DeskRadios[I].Enabled := False;
    end
    else if not AnyChecked then
    begin
      DeskRadios[I].Checked := True;
      AnyChecked := True;
    end;
    DeskRadios[I].OnClick := @DeskChoiceClick;
    Y := Y + ScaleY(24);
  end;
  SeparateRadio := TNewRadioButton.Create(DeskPage);
  SeparateRadio.Parent := DeskPage.Surface;
  SeparateRadio.Top := Y;
  SeparateRadio.Width := DeskPage.SurfaceWidth;
  SeparateRadio.Height := ScaleY(20);
  SeparateRadio.Caption := CustomMessage('DeskSeparate');
  SeparateRadio.Checked := not AnyChecked;
  SeparateRadio.OnClick := @DeskChoiceClick;
  Y := Y + ScaleY(34);

  ModelsLabel := TNewStaticText.Create(DeskPage);
  ModelsLabel.Parent := DeskPage.Surface;
  ModelsLabel.Top := Y;
  ModelsLabel.Width := DeskPage.SurfaceWidth;
  ModelsLabel.Caption := CustomMessage('DeskModels');
  Y := Y + ModelsLabel.Height + ScaleY(6);
  { a radio group of its own: radios sharing a parent exclude each other }
  Panel := TPanel.Create(DeskPage);
  Panel.Parent := DeskPage.Surface;
  Panel.BevelOuter := bvNone;
  Panel.Top := Y;
  Panel.Width := DeskPage.SurfaceWidth;
  Panel.Height := ScaleY(48);
  ModelsDeskRadio := TNewRadioButton.Create(DeskPage);
  ModelsDeskRadio.Parent := Panel;
  ModelsDeskRadio.Width := Panel.Width;
  ModelsDeskRadio.Height := ScaleY(20);
  ModelsDeskRadio.Caption := FmtMessage(CustomMessage('DeskModelsDesktop'), [DeskModels]);
  ModelsDeskRadio.Checked := True;
  ModelsOwnRadio := TNewRadioButton.Create(DeskPage);
  ModelsOwnRadio.Parent := Panel;
  ModelsOwnRadio.Top := ScaleY(24);
  ModelsOwnRadio.Width := Panel.Width;
  ModelsOwnRadio.Height := ScaleY(20);
  ModelsOwnRadio.Caption := CustomMessage('DeskModelsOwn');
  DeskChoiceClick(nil);
end;

{ Arguments of the engine for the Desktop choice (nothing for a separate ComfyUI). }
function DesktopParams: String;
begin
  Result := '';
  if ChosenDesktopId = '' then
    Exit;
  Result := ' -ComfyMode desktop -DesktopId ' + QuotePath(ChosenDesktopId) + ' -ModelsTo ';
  if ModelsToDesktop then
    Result := Result + 'desktop'
  else
    Result := Result + 'craftbar';
end;

{ Uninstall: what CraftBar added at ComfyUI Desktop's (logs\desktop-files.txt): the nodes link is removed
  without following it, the models CraftBar downloaded there are deleted. Nothing else of Desktop's. }
procedure RemoveDesktopFiles;
var
  Raw: AnsiString;
  Lines: TStringList;
  I: Integer;
  Line: String;
begin
  if not LoadStringFromFile(ExpandConstant('{app}\logs\desktop-files.txt'), Raw) then
    Exit;
  Lines := TStringList.Create;
  try
    Lines.Text := Utf8Decode(Raw);
    for I := 0 to Lines.Count - 1 do
    begin
      Line := Lines[I];
      if Pos('junction|', Line) = 1 then
      begin
        { RemoveDir = RemoveDirectory: deletes the link itself, never what it points to }
        if not RemoveDir(Copy(Line, 10, Length(Line))) then
          Log('could not remove ' + Line);
      end
      else if Pos('model|', Line) = 1 then
      begin
        if not DeleteFile(Copy(Line, 7, Length(Line))) then
          Log('could not delete ' + Line);
      end;
    end;
  finally
    Lines.Free;
  end;
end;

procedure UpdateDirFree;
var
  Free: Int64;
  Dir: String;
begin
  Dir := WizardDirValue;
  Free := FreeBytes(Dir);
  if Free >= 0 then
    DirFreeLabel.Caption := FmtMessage(CustomMessage('FreeSpace'), [ExtractFileDrive(Dir), FormatGB(Free), IntToStr(NeededGB)])
  else
    DirFreeLabel.Caption := '';
  if NeedsSubfolder(Dir) then
    DirFreeLabel.Caption := DirFreeLabel.Caption + #13#10 +
      FmtMessage(CustomMessage('DirSubfolder'), [AddBackslash(Dir) + 'CraftBar']);
  if (Free >= 0) and (Free < Int64(NeededGB) * GB) then
    DirFreeLabel.Font.Color := $0000C0
  else
    DirFreeLabel.Font.Color := WizardForm.Font.Color;
end;

procedure DirEditChange(Sender: TObject);
begin
  if PrevDirChange <> nil then
    PrevDirChange(Sender);
  UpdateDirFree;
end;

function CheckDirSpace: Boolean;
var
  Free: Int64;
  Dir: String;
begin
  Result := True;
  Dir := WizardDirValue;
  Free := FreeBytes(Dir);
  if (Free < 0) or (Free >= Int64(NeededGB) * GB) then
    Exit;
  if InstallExistsIn(Dir) then
    Result := Ask(FmtMessage(CustomMessage('LowSpaceUpdate'), [FormatGB(Free), ExtractFileDrive(Dir)]),
                                 mbConfirmation, MB_YESNO, IDYES) = IDYES
  else
  begin
    Ask(FmtMessage(CustomMessage('NotEnoughSpace'), [FormatGB(Free), ExtractFileDrive(Dir), IntToStr(NeededGB)]),
                       mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

{ ------------------------------------------------------------------ engine }

function EngineParams: String;
begin
  Result := '-NoProfile -ExecutionPolicy Bypass -File ' + QuotePath(ExpandConstant('{app}\setup\bootstrap.ps1')) +
            ' -Root ' + QuotePath(ExpandConstant('{app}')) +
            ' -ProgressFile ' + QuotePath(ProgressPath) +
            ' -Lang ' + ActiveLanguage;
  if not WizardIsTaskSelected('vitmatte') then
    Result := Result + ' -Skip vitmatte';
  if HasSwitch('/NOMODELS') then
    Result := Result + ' -NoModels';
  Result := Result + DesktopParams;
end;

procedure PrepareEngineRun;
begin
  ProgressPath := ExpandConstant('{app}\logs\install-progress.txt');
  DeleteFile(ProgressPath);
  DeleteFile(ProgressPath + '.cancel');
  EngineState := 'running';
  LastText := '';
  OwnerPid := 0;
  TicksWithoutPid := 0;
  CancelRequested := False;
  EngineStarted := True;
end;

function ReadProgressState: String;
var
  Raw: AnsiString;
  Lines: TStringList;
  I: Integer;
begin
  Result := '';
  if not LoadStringFromLockedFile(ProgressPath, Raw) then
    Exit;
  Lines := TStringList.Create;
  try
    Lines.Text := Utf8Decode(Raw);
    for I := 0 to Lines.Count - 1 do
      if Copy(Lines[I], 1, 6) = 'state=' then
        Result := Copy(Lines[I], 7, MaxInt);
  finally
    Lines.Free;
  end;
end;

{ Silent mode: blocking run from ssPostInstall. }
procedure RunEngineSilently;
var
  Code: Integer;
begin
  PrepareEngineRun;
  Log('engine: ' + PowerShellExe + ' ' + EngineParams);
  if not Exec(PowerShellExe, EngineParams, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    Log('cannot start PowerShell: ' + SysErrorMessage(Code));
    EngineState := 'error';
    SilentCode := 1;
    Exit;
  end;
  EngineState := ReadProgressState;
  Log('engine exit code ' + IntToStr(Code) + ', state=' + EngineState);
  if Code <> 0 then
    SilentCode := Code
  else if EngineState <> 'done' then
    SilentCode := 1;
end;

{ ------------------------------------------------------------------ progress page }

procedure StopTimer;
begin
  if TimerId <> 0 then
  begin
    KillTimer(0, TimerId);
    TimerId := 0;
  end;
end;

function Glyph(const State: String): String;
begin
  if State = 'done' then
    Result := #$2713
  else if State = 'running' then
    Result := #$25B6
  else if State = 'error' then
    Result := #$2717
  else if State = 'skipped' then
    Result := #$2013
  else
    Result := #$00B7;
end;

procedure ShowStatus(const Text: String; IsError: Boolean);
begin
  StatusLabel.Caption := Text;
  if IsError then
    StatusLabel.Font.Color := $0000C0
  else
    StatusLabel.Font.Color := WizardForm.Font.Color;
end;

procedure SetBarsState(State: TNewProgressBarState);
begin
  FileBar.State := State;
  TotalBar.State := State;
end;

{ Reads the engine's progress file (UTF-8 key=value lines) and refreshes the page. }
procedure RefreshProgress;
var
  Raw: AnsiString;
  Text, Line, Key, Value, State, FileName, Message, Id, ItemLabel, ItemState: String;
  Lines: TStringList;
  I, P, N, Running: Integer;
  FileDone, FileTotal, Speed, AllDone, AllTotal: Int64;
  Ids, Labels, States: TArrayOfString;
  Rebuild: Boolean;
begin
  if not LoadStringFromLockedFile(ProgressPath, Raw) then
    Exit;
  Text := Utf8Decode(Raw);
  if (Text = '') or (Text = LastText) then
    Exit;
  LastText := Text;

  State := ''; FileName := ''; Message := '';
  FileDone := 0; FileTotal := 0; Speed := 0; AllDone := 0; AllTotal := 0;
  N := 0;
  Lines := TStringList.Create;
  try
    Lines.Text := Text;
    for I := 0 to Lines.Count - 1 do
    begin
      Line := Lines[I];
      P := Pos('=', Line);
      if P = 0 then
        Continue;
      Key := Copy(Line, 1, P - 1);
      Value := Copy(Line, P + 1, MaxInt);
      if Key = 'state' then State := Value
      else if Key = 'file' then FileName := Value
      else if Key = 'message' then Message := Value
      else if Key = 'file_done' then FileDone := StrToInt64Def(Value, 0)
      else if Key = 'file_total' then FileTotal := StrToInt64Def(Value, 0)
      else if Key = 'speed' then Speed := StrToInt64Def(Value, 0)
      else if Key = 'all_done' then AllDone := StrToInt64Def(Value, 0)
      else if Key = 'all_total' then AllTotal := StrToInt64Def(Value, 0)
      else if Key = 'pid' then OwnerPid := StrToIntDef(Value, 0)
      else if Key = 'item' then
      begin
        { id|label|state; the label may not contain '|' (the engine keeps ids and states plain) }
        P := Pos('|', Value);
        Id := Copy(Value, 1, P - 1);
        Value := Copy(Value, P + 1, MaxInt);
        P := Length(Value);
        while (P > 0) and (Value[P] <> '|') do
          P := P - 1;
        ItemLabel := Copy(Value, 1, P - 1);
        ItemState := Copy(Value, P + 1, MaxInt);
        SetArrayLength(Ids, N + 1);
        SetArrayLength(Labels, N + 1);
        SetArrayLength(States, N + 1);
        Ids[N] := Id;
        Labels[N] := ItemLabel;
        States[N] := ItemState;
        N := N + 1;
      end;
    end;
  finally
    Lines.Free;
  end;
  if State = '' then
    Exit;
  EngineState := State;

  { the list of steps }
  Rebuild := GetArrayLength(ItemIds) <> N;
  if not Rebuild then
    for I := 0 to N - 1 do
      if ItemIds[I] <> Ids[I] then
        Rebuild := True;
  if Rebuild then
  begin
    ItemsList.Items.Clear;
    for I := 0 to N - 1 do
      ItemsList.AddGroup('', '', 0, nil);
    ItemIds := Ids;
  end;
  Running := -1;
  for I := 0 to N - 1 do
  begin
    ItemsList.ItemCaption[I] := Glyph(States[I]) + '  ' + Labels[I];
    ItemsList.ItemEnabled[I] := States[I] <> 'skipped';
    if States[I] = 'running' then
    begin
      Running := I;
      ItemsList.ItemFontStyle[I] := [fsBold];
      if FileTotal > 0 then
        ItemsList.ItemSubItem[I] := FormatPair(FileDone, FileTotal)
      else
        ItemsList.ItemSubItem[I] := '';
    end
    else
    begin
      ItemsList.ItemFontStyle[I] := [];
      ItemsList.ItemSubItem[I] := '';
    end;
  end;
  { keep the running step in view; no selection: a selected item of an unfocused list loses its text }
  if (Running >= 0) and (Running <> LastRunning) then
  begin
    if Running > 2 then
      SendMessage(ItemsList.Handle, LB_SETTOPINDEX, Running - 2, 0)
    else
      SendMessage(ItemsList.Handle, LB_SETTOPINDEX, 0, 0);
  end;
  LastRunning := Running;

  { the current file and the total }
  if (State = 'running') and (FileName <> '') then
  begin
    FileLabel.Caption := FileName;
    if FileTotal > 0 then
    begin
      FileBar.Style := npbstNormal;
      FileBar.Position := Permille(FileDone, FileTotal);
      FileStats.Caption := Stats(FileDone, FileTotal, Speed);
    end
    else
    begin
      FileBar.Style := npbstMarquee;
      FileStats.Caption := '';
    end;
  end
  else if State = 'running' then
  begin
    FileLabel.Caption := CustomMessage('Preparing');
    FileBar.Style := npbstMarquee;
    FileStats.Caption := '';
  end
  else
  begin
    FileBar.Style := npbstNormal;
    if State = 'done' then
    begin
      FileLabel.Caption := '';
      FileBar.Position := 1000;
    end;
    FileStats.Caption := '';
  end;
  TotalBar.Position := Permille(AllDone, AllTotal);
  if AllTotal > 0 then
    TotalStats.Caption := CustomMessage('TotalLabel') + '   ' + Stats(AllDone, AllTotal, Speed)
  else
    TotalStats.Caption := CustomMessage('TotalLabel');

  { state }
  if State = 'running' then
  begin
    SetBarsState(npbsNormal);
    if CancelRequested then
    begin
      { the engine drops a request older than itself: keep it there until it stops }
      if not FileExists(ProgressPath + '.cancel') then
        SaveStringToFile(ProgressPath + '.cancel', '', False);
      ShowStatus(CustomMessage('Cancelling'), False);
    end
    else
      ShowStatus(Message, False);
    CancelBtn.Visible := True;
    RetryBtn.Visible := False;
    WizardForm.NextButton.Enabled := False;
  end
  else
  begin
    StopTimer;
    CancelBtn.Visible := False;
    WizardForm.NextButton.Enabled := True;
    if State = 'done' then
    begin
      SetBarsState(npbsNormal);
      TotalBar.Position := 1000;
      RetryBtn.Visible := False;
      ShowStatus(CustomMessage('DoneMsg'), False);
    end
    else
    begin
      RetryBtn.Visible := True;
      RetryBtn.Enabled := True;
      if State = 'cancelled' then
      begin
        SetBarsState(npbsPaused);
        ShowStatus(CustomMessage('Cancelled'), False);
      end
      else
      begin
        SetBarsState(npbsError);
        ShowStatus(Message, True);
      end;
    end;
  end;
end;

{ False only when the process is known to be gone (an access-denied process is still there). }
function ProcessAlive(Pid: Longword): Boolean;
var
  H: THandle;
  ExitCode: Longword;
begin
  Result := True;
  H := OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, Pid);
  if H = 0 then
  begin
    Result := DLLGetLastError = ERROR_ACCESS_DENIED;
    Exit;
  end;
  try
    if GetExitCodeProcess(H, ExitCode) then
      Result := ExitCode = STILL_ACTIVE;
  finally
    CloseHandle(H);
  end;
end;

{ PowerShell blocked or killed (antivirus, task manager): no final state will ever come. }
procedure ShowEngineStopped;
begin
  StopTimer;
  EngineState := 'error';
  Log('the install process is gone without a final state (pid ' + IntToStr(OwnerPid) + ')');
  SetBarsState(npbsError);
  FileBar.Style := npbstNormal;
  CancelBtn.Visible := False;
  RetryBtn.Visible := True;
  RetryBtn.Enabled := True;
  WizardForm.NextButton.Enabled := True;
  ShowStatus(FmtMessage(CustomMessage('EngineStopped'), [ExpandConstant('{app}\logs\install.log')]), True);
end;

procedure CheckEngineAlive;
begin
  if EngineState <> 'running' then
    Exit;
  if OwnerPid = 0 then
  begin
    TicksWithoutPid := TicksWithoutPid + 1;
    if TicksWithoutPid >= NoPidTicks then
      ShowEngineStopped;
  end
  else if not ProcessAlive(OwnerPid) then
  begin
    { it may have written its final state just before exiting }
    LastText := '';
    RefreshProgress;
    if EngineState = 'running' then
      ShowEngineStopped;
  end;
end;

procedure OnTimer(Arg1, Arg2, Arg3, Arg4: Longword);
begin
  RefreshProgress;
  CheckEngineAlive;
end;

procedure StartEngine;
var
  ErrorCode: Integer;
begin
  PrepareEngineRun;
  SetArrayLength(ItemIds, 0);
  ItemsList.Items.Clear;
  LastRunning := -1;
  FileLabel.Caption := CustomMessage('Preparing');
  FileBar.Style := npbstMarquee;
  FileStats.Caption := '';
  TotalBar.Position := 0;
  TotalStats.Caption := '';
  SetBarsState(npbsNormal);
  ShowStatus('', False);
  CancelBtn.Visible := True;
  CancelBtn.Enabled := True;
  RetryBtn.Visible := False;
  WizardForm.NextButton.Enabled := False;
  Log('engine: ' + PowerShellExe + ' ' + EngineParams);
  if not ShellExec('', PowerShellExe, EngineParams, ExpandConstant('{app}'), SW_HIDE, ewNoWait, ErrorCode) then
  begin
    EngineState := 'error';
    ShowStatus(FmtMessage(CustomMessage('StartFailed'), [SysErrorMessage(ErrorCode)]), True);
    CancelBtn.Visible := False;
    RetryBtn.Visible := True;
    WizardForm.NextButton.Enabled := True;
    Exit;
  end;
  if TimerId = 0 then
    TimerId := SetTimer(0, 0, 300, CreateCallback(@OnTimer));
end;

procedure CancelBtnClick(Sender: TObject);
begin
  if EngineState <> 'running' then
    Exit;
  if MsgBox(CustomMessage('ConfirmCancel'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    Exit;
  CancelRequested := True;
  SaveStringToFile(ProgressPath + '.cancel', '', False);
  CancelBtn.Enabled := False;
  ShowStatus(CustomMessage('Cancelling'), False);
end;

procedure RetryBtnClick(Sender: TObject);
begin
  StartEngine;
end;

procedure CreateProgressPage;
var
  W, H, Y, BtnW, BtnH: Integer;
begin
  ProgPage := CreateCustomPage(wpInstalling, CustomMessage('ProgTitle'), '');
  W := ProgPage.SurfaceWidth;
  H := ProgPage.SurfaceHeight;
  BtnW := WizardForm.CancelButton.Width;
  BtnH := WizardForm.CancelButton.Height;

  ItemsList := TNewCheckListBox.Create(ProgPage);
  ItemsList.Parent := ProgPage.Surface;
  ItemsList.Left := 0;
  ItemsList.Top := 0;
  ItemsList.Width := W;
  ItemsList.Height := H - ScaleY(124) - BtnH;
  ItemsList.Flat := True;
  ItemsList.ShowLines := False;
  ItemsList.WantTabs := False;

  Y := ItemsList.Top + ItemsList.Height + ScaleY(8);
  FileLabel := TNewStaticText.Create(ProgPage);
  FileLabel.Parent := ProgPage.Surface;
  FileLabel.Left := 0;
  FileLabel.Top := Y;
  FileLabel.Width := W;
  FileLabel.AutoSize := False;
  FileLabel.Height := ScaleY(16);
  FileLabel.ShowAccelChar := False;

  FileBar := TNewProgressBar.Create(ProgPage);
  FileBar.Parent := ProgPage.Surface;
  FileBar.Left := 0;
  FileBar.Top := Y + ScaleY(18);
  FileBar.Width := W;
  FileBar.Height := ScaleY(14);
  FileBar.Min := 0;
  FileBar.Max := 1000;

  FileStats := TNewStaticText.Create(ProgPage);
  FileStats.Parent := ProgPage.Surface;
  FileStats.Left := 0;
  FileStats.Top := Y + ScaleY(35);
  FileStats.Width := W;
  FileStats.AutoSize := False;
  FileStats.Height := ScaleY(16);
  FileStats.Alignment := taRightJustify;
  FileStats.ShowAccelChar := False;

  TotalStats := TNewStaticText.Create(ProgPage);
  TotalStats.Parent := ProgPage.Surface;
  TotalStats.Left := 0;
  TotalStats.Top := Y + ScaleY(56);
  TotalStats.Width := W;
  TotalStats.AutoSize := False;
  TotalStats.Height := ScaleY(16);
  TotalStats.ShowAccelChar := False;

  TotalBar := TNewProgressBar.Create(ProgPage);
  TotalBar.Parent := ProgPage.Surface;
  TotalBar.Left := 0;
  TotalBar.Top := Y + ScaleY(74);
  TotalBar.Width := W;
  TotalBar.Height := ScaleY(14);
  TotalBar.Min := 0;
  TotalBar.Max := 1000;

  CancelBtn := TNewButton.Create(ProgPage);
  CancelBtn.Parent := ProgPage.Surface;
  CancelBtn.Width := BtnW;
  CancelBtn.Height := BtnH;
  CancelBtn.Left := W - BtnW;
  CancelBtn.Top := H - BtnH;
  CancelBtn.Caption := CustomMessage('CancelBtn');
  CancelBtn.OnClick := @CancelBtnClick;

  RetryBtn := TNewButton.Create(ProgPage);
  RetryBtn.Parent := ProgPage.Surface;
  RetryBtn.Width := BtnW;
  RetryBtn.Height := BtnH;
  RetryBtn.Left := W - BtnW;
  RetryBtn.Top := H - BtnH;
  RetryBtn.Caption := CustomMessage('RetryBtn');
  RetryBtn.OnClick := @RetryBtnClick;
  RetryBtn.Visible := False;

  StatusLabel := TNewStaticText.Create(ProgPage);
  StatusLabel.Parent := ProgPage.Surface;
  StatusLabel.Left := 0;
  StatusLabel.Top := TotalBar.Top + TotalBar.Height + ScaleY(6);
  StatusLabel.Width := W - BtnW - ScaleX(10);
  StatusLabel.AutoSize := False;
  StatusLabel.WordWrap := True;
  StatusLabel.Height := H - StatusLabel.Top;
  StatusLabel.ShowAccelChar := False;
end;

{ ------------------------------------------------------------------ licence page, folder page }

procedure LicCheckClick(Sender: TObject);
begin
  WizardForm.NextButton.Enabled := LicCheck.Checked;
end;

procedure CreateLicencePage;
var
  Intro: TNewStaticText;
begin
  LicPage := CreateCustomPage(wpLicense, CustomMessage('LicTitle'), CustomMessage('LicDesc'));

  Intro := TNewStaticText.Create(LicPage);
  Intro.Parent := LicPage.Surface;
  Intro.Left := 0;
  Intro.Top := 0;
  Intro.Width := LicPage.SurfaceWidth;
  Intro.WordWrap := True;
  Intro.Caption := CustomMessage('LicLabel');

  LicCheck := TNewCheckBox.Create(LicPage);
  LicCheck.Parent := LicPage.Surface;
  LicCheck.Left := 0;
  LicCheck.Width := LicPage.SurfaceWidth;
  LicCheck.Height := ScaleY(20);
  LicCheck.Top := LicPage.SurfaceHeight - LicCheck.Height;
  LicCheck.Caption := CustomMessage('LicAccept');
  LicCheck.OnClick := @LicCheckClick;

  LicMemo := TNewMemo.Create(LicPage);
  LicMemo.Parent := LicPage.Surface;
  LicMemo.Left := 0;
  LicMemo.Top := Intro.Top + Intro.Height + ScaleY(6);
  LicMemo.Width := LicPage.SurfaceWidth;
  LicMemo.Height := LicCheck.Top - LicMemo.Top - ScaleY(8);
  LicMemo.ReadOnly := True;
  LicMemo.ScrollBars := ssVertical;
  LicMemo.WordWrap := True;
  LicMemo.Text := CustomMessage('LicText');
end;

procedure CreateDirFreeLabel;
begin
  DirFreeLabel := TNewStaticText.Create(WizardForm);
  DirFreeLabel.Parent := WizardForm.SelectDirPage;
  DirFreeLabel.Left := WizardForm.DirEdit.Left;
  DirFreeLabel.Top := WizardForm.DirEdit.Top + WizardForm.DirEdit.Height + ScaleY(12);
  DirFreeLabel.Width := WizardForm.SelectDirPage.Width - DirFreeLabel.Left;
  DirFreeLabel.ShowAccelChar := False;
  { Inno's own line counts only the setup files (a few MB): misleading here }
  WizardForm.DiskSpaceLabel.Visible := False;
  PrevDirChange := WizardForm.DirEdit.OnChange;
  WizardForm.DirEdit.OnChange := @DirEditChange;
end;

{ ------------------------------------------------------------------ wizard events }

function EngineDone: Boolean;
begin
  Result := EngineState = 'done';
end;

procedure CreateLaunchCheck;
begin
  LaunchCheck := TNewCheckBox.Create(WizardForm);
  LaunchCheck.Parent := WizardForm.FinishedPage;
  LaunchCheck.Left := WizardForm.FinishedLabel.Left;
  LaunchCheck.Width := WizardForm.FinishedLabel.Width;
  LaunchCheck.Height := ScaleY(20);
  LaunchCheck.Caption := CustomMessage('LaunchCraftBar');
  LaunchCheck.Checked := True;
  LaunchCheck.Visible := False;
end;

procedure LaunchCraftBar;
var
  ErrorCode: Integer;
begin
  if not ShellExec('', ExpandConstant('{app}\CraftBar\.venv\Scripts\pythonw.exe'), '-m craftbar.launch',
                   ExpandConstant('{app}\CraftBar'), SW_SHOWNORMAL, ewNoWait, ErrorCode) then
    Log('could not launch CraftBar: ' + SysErrorMessage(ErrorCode));
end;

procedure InitializeWizard;
begin
  UpdateMode := HasSwitch('/UPDATE') and (WizardForm.PrevAppDir <> '');
  if UpdateMode then
    ReadPreviousDesktopChoice
  else
    DetectDesktop;
  CreateLicencePage;
  if DeskCount > 0 then
    CreateDesktopPage;
  CreateDirFreeLabel;
  CreateProgressPage;
  CreateLaunchCheck;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := UpdateMode and ((PageID = wpWelcome) or (PageID = wpLicense) or (PageID = LicPage.ID) or
                            (PageID = wpSelectDir) or (PageID = wpSelectTasks));
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = LicPage.ID then
    WizardForm.NextButton.Enabled := LicCheck.Checked or WizardSilent
  else if CurPageID = wpSelectDir then
    UpdateDirFree
  else if CurPageID = wpSelectTasks then
    { no Ready page: the tasks page starts the installation }
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall)
  else if CurPageID = wpReady then
  begin
    { Inno shows the Ready page when no page came before it (/UPDATE): go straight on }
    if UpdateMode then
      PostMessage(WizardForm.NextButton.Handle, BM_CLICK, 0, 0);
  end
  else if CurPageID = wpFinished then
  begin
    { going back would only show the progress page again }
    WizardForm.BackButton.Visible := False;
    if EngineStarted and (EngineState <> 'done') then
      WizardForm.FinishedLabel.Caption := CustomMessage('FinishedIncomplete');
    { our own "Launch CraftBar" box: a [Run] postinstall entry would be set up when wpInstalling ends,
      before the components exist, and Inno does not show its list after a page that follows wpInstalling }
    LaunchCheck.Top := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height + ScaleY(16);
    LaunchCheck.Visible := EngineDone;
    if not EngineDone then
      LaunchCheck.Checked := False;
  end
  else if CurPageID = ProgPage.ID then
  begin
    ProgPage.Description := FmtMessage(CustomMessage('ProgDesc'), [ExpandConstant('{app}')]);
    if WizardSilent then
      Exit;
    if not EngineStarted then
      StartEngine
    else
      WizardForm.NextButton.Enabled := EngineState <> 'running';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = LicPage.ID) and not WizardSilent then
    Result := LicCheck.Checked
  else if CurPageID = wpSelectDir then
  begin
    if NeedsSubfolder(WizardDirValue) then
    begin
      Log('folder ' + WizardDirValue + ' is not empty: installing into its CraftBar subfolder');
      WizardForm.DirEdit.Text := AddBackslash(WizardDirValue) + 'CraftBar';
      if not WizardSilent then
      begin
        { stay on the page: the user sees the folder actually used }
        UpdateDirFree;
        Result := False;
        Exit;
      end;
    end;
    Result := CheckDirSpace;
  end
  else if (CurPageID = ProgPage.ID) and not WizardSilent and (EngineState <> 'done') then
    Result := MsgBox(CustomMessage('LeaveUnfinished'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Src, Dest: String;
begin
  if CurStep = ssPostInstall then
  begin
    { this folder is an installation again }
    DeleteFile(ExpandConstant('{app}\') + KeptMarker);
    // the installer keeps a copy of itself in the install folder: CraftBar runs it for its updates
    Src := ExpandConstant('{srcexe}');
    Dest := ExpandConstant('{app}\CraftBar-Setup.exe');
    if CompareText(Src, Dest) <> 0 then
      if not CopyFile(Src, Dest, False) then
        Log('could not copy ' + Src + ' to ' + Dest);
    if WizardSilent then
      RunEngineSilently;
  end
  else if CurStep = ssDone then
  begin
    { after Finish; never in silent mode }
    if not WizardSilent and EngineDone and LaunchCheck.Checked then
      LaunchCraftBar;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if SilentCode <> 0 then
    Result := ExitBase + SilentCode
  else if EngineStarted and (EngineState <> 'done') then
  begin
    if EngineState = 'error' then Result := ExitBase + 1
    else if EngineState = 'need_close_photocraft' then Result := ExitBase + 3
    else Result := ExitBase + 2;
  end;
end;

procedure DeinitializeSetup;
begin
  StopTimer;
  { the wizard is closed while the engine still runs: ask it to stop (partial files are kept) }
  if EngineStarted and (EngineState = 'running') and (ProgressPath <> '') then
    SaveStringToFile(ProgressPath + '.cancel', '', False);
end;

{ ------------------------------------------------------------------ uninstall }

function RunProcessHelper(const Action: String): Integer;
var
  Code: Integer;
begin
  Result := 0;
  if not FileExists(ExpandConstant('{app}\setup\processes.ps1')) then
    Exit;
  if Exec(PowerShellExe, '-NoProfile -ExecutionPolicy Bypass -File ' +
          QuotePath(ExpandConstant('{app}\setup\processes.ps1')) + ' -Root ' + QuotePath(ExpandConstant('{app}')) +
          ' -Action ' + Action, '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Result := Code;
end;

function InitializeUninstall: Boolean;
begin
  Result := True;
  { never close PhotoCraft ourselves: the user saves their work first }
  while RunProcessHelper('photocraft') = 1 do
  begin
    if UninstallSilent then
    begin
      Log('PhotoCraft is running: uninstall stopped');
      Result := False;
      Exit;
    end;
    if MsgBox(CustomMessage('UninstPhotoCraftOpen'), mbInformation, MB_OKCANCEL) <> IDOK then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

procedure DeleteDir(const Name: String);
var
  Path: String;
begin
  Path := ExpandConstant('{app}\') + Name;
  if DirExists(Path) then
    if not DelTree(Path, True, True, True) then
      Log('could not delete ' + Path);
end;

{ The top-level folders this installation created (bootstrap.ps1 records them in setup\created.txt;
  a folder that was there before is never listed). Only those are deleted. }
function WasCreated(const Name: String): Boolean;
var
  Lines: TArrayOfString;
  I: Integer;
begin
  Result := False;
  if LoadStringsFromFile(ExpandConstant('{app}\setup\created.txt'), Lines) then
    for I := 0 to GetArrayLength(Lines) - 1 do
      if CompareText(Trim(Lines[I]), Name) = 0 then
        Result := True;
end;

procedure DeleteCreatedDir(const Name: String);
begin
  if WasCreated(Name) then
    DeleteDir(Name)
  else if DirExists(ExpandConstant('{app}\') + Name) then
    Log('kept ' + Name + ': not created by this installation');
end;

{ Something stays in the folder (kept models or images, or files of the user): a marker lists it, so
  that a reinstall in this folder recognises it as CraftBar's instead of going into a subfolder. }
procedure WriteKeptMarker;
var
  F: TFindRec;
  Text: String;
begin
  Text := '';
  if FindFirst(ExpandConstant('{app}\*'), F) then
  try
    repeat
      { the uninstaller's own files are still there now and go away after this step }
      if (F.Name <> '.') and (F.Name <> '..') and (CompareText(F.Name, KeptMarker) <> 0) and
         (CompareText(Copy(F.Name, 1, 5), 'unins') <> 0) then
        Text := Text + F.Name + #13#10;
    until not FindNext(F);
  finally
    FindClose(F);
  end;
  if Text <> '' then
    SaveStringToFile(ExpandConstant('{app}\') + KeptMarker, Text, False);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DeleteModels, DeleteOutputs: Boolean;
begin
  if CurUninstallStep = usUninstall then
  begin
    DeleteModels := False;
    DeleteOutputs := False;
    { models: asked only if this installation downloaded them; kept when nobody can answer }
    if WasCreated('models') and DirExists(ExpandConstant('{app}\models')) then
    begin
      if UninstallSilent then
        Log('(silent) models kept')
      else
        DeleteModels := MsgBox(CustomMessage('UninstModels'), mbConfirmation, MB_YESNO) = IDYES;
    end;
    if WasCreated('outputs') and DirExists(ExpandConstant('{app}\outputs')) then
      DeleteOutputs := Ask(CustomMessage('UninstOutputs'), mbConfirmation,
                           MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
    RunProcessHelper('stop');
    RemoveDesktopFiles;
    DeleteCreatedDir('CraftBar');
    DeleteCreatedDir('ComfyUI');
    DeleteCreatedDir('PhotoCraft');
    DeleteCreatedDir('.uv');
    DeleteCreatedDir('downloads');
    DeleteCreatedDir('logs');
    DeleteCreatedDir('photocraft-bridge');
    DeleteFile(ExpandConstant('{app}\CraftBar-Setup.exe'));
    if DeleteModels then
      DeleteDir('models');
    if DeleteOutputs then
      DeleteDir('outputs');
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    { the setup folder's files are removed by the uninstaller itself; drop what is left }
    DeleteDir('setup');
    if not RemoveDir(ExpandConstant('{app}')) then
      WriteKeptMarker;
  end;
end;
