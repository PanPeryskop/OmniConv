#ifndef AppVersion
  #define AppVersion "7.1.0"
#endif
#ifndef Stage
  #define Stage "build\stage"
#endif
#ifndef Images
  #define Images "build\images"
#endif
#define HasXpi FileExists(Stage + "\extension\omniconv.xpi")
#define Wizard(Name) Images + "\wizard-" + Name + "-100.bmp," + Images + "\wizard-" + Name + "-125.bmp," + Images + "\wizard-" + Name + "-150.bmp," + Images + "\wizard-" + Name + "-175.bmp," + Images + "\wizard-" + Name + "-200.bmp," + Images + "\wizard-" + Name + "-225.bmp," + Images + "\wizard-" + Name + "-250.bmp"
#define Small(Name) Images + "\small-" + Name + "-100.bmp," + Images + "\small-" + Name + "-125.bmp," + Images + "\small-" + Name + "-150.bmp," + Images + "\small-" + Name + "-175.bmp," + Images + "\small-" + Name + "-200.bmp," + Images + "\small-" + Name + "-225.bmp," + Images + "\small-" + Name + "-250.bmp"

[Setup]
AppId={{8E3B4C1A-6F2D-4B7E-9A51-3C0D2E7F9B14}
AppName=OmniConv
AppVersion={#AppVersion}
AppVerName=OmniConv {#AppVersion}
AppPublisher=PanPeryskop
AppPublisherURL=https://github.com/PanPeryskop/OmniConv
AppSupportURL=https://github.com/PanPeryskop/OmniConv/issues
DefaultDirName={localappdata}\Programs\OmniConv
DefaultGroupName=OmniConv
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=OmniConv_Setup_{#AppVersion}
SetupIconFile={#Stage}\app\static\ico.ico
UninstallDisplayIcon={app}\app\static\ico.ico
UninstallDisplayName=OmniConv
WizardStyle=modern dynamic
WizardImageFile={#Wizard("light")}
WizardImageFileDynamicDark={#Wizard("dark")}
WizardSmallImageFile={#Small("light")}
WizardSmallImageFileDynamicDark={#Small("dark")}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=no
RestartApplications=no
UsePreviousTasks=yes
ExtraDiskSpaceRequired=2000000000
ShowLanguageDialog=auto

[Languages]
Name: "pl"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[CustomMessages]
pl.GroupApp=Aplikacja:
pl.GroupAi=AI w LM Studio:
pl.TaskGpu=Szybki OCR na karcie NVIDIA (ok. 3 GB więcej)
pl.TaskFfmpeg=FFmpeg do audio i wideo
pl.TaskLmStudio=Zainstaluj LM Studio
pl.TaskModels=Modele AI dobrane do sprzętu (pobierane w tle)
pl.TaskAutostart=Uruchamiaj OmniConv razem z Windows
pl.MachineTitle=Twój komputer
pl.MachineSubtitle=Instalator sprawdził sprzęt i dobrał ustawienia.
pl.MachineIntro=Na następnej stronie możesz odznaczyć to, czego nie chcesz.
pl.LineGpu=Karta graficzna:  %1
pl.LineGpuVram=%1 (%2 GB)
pl.LineNoGpu=brak karty NVIDIA, OCR i AI na procesorze
pl.LineOtherGpu=%1 (%2 GB), OCR na procesorze
pl.LineRam=Pamięć RAM:  %1 GB
pl.LineHave=Już zainstalowane:  %1
pl.LineNeed=Doinstaluję:  %1
pl.LineNone=nic
pl.LineModels=Modele AI w LM Studio:
pl.RoleOcr=OCR zdjęć i skanów
pl.RoleMain=Tekst, edytor PDF, poprawki OCR, fiszki Anki
pl.StateHave=już pobrany
pl.StateGet=do pobrania
pl.StateEnv=ustawiony przez Ciebie w .env
pl.StateMain=główny model też widzi obrazy
pl.StateNone=za słaby sprzęt, pominięty
pl.LineDownload=Do pobrania: ok. %1 GB, w tle po instalacji. OmniConv działa od razu, funkcje AI ruszą po pobraniu.
pl.LineNoDownload=Wszystkie modele są już pobrane.
pl.Step_uv=Przygotowanie uv…
pl.Step_python=Instalowanie Pythona i bibliotek (może potrwać kilka minut)…
pl.Step_ffmpeg=Instalowanie FFmpeg…
pl.Step_lmstudio=Instalowanie LM Studio…
pl.Step_server=Uruchamianie serwera LM Studio…
pl.Step_models=Ustawianie modeli AI…
pl.StepCount=Krok %1 z %2
pl.SetupFailed=Nie udało się przygotować OmniConv (krok: %1).%n%nSzczegóły: %2%n%nPo naprawieniu problemu uruchom „Napraw OmniConv” z menu Start.
pl.SetupWarn=OmniConv jest gotowy, ale nie udało się: %1.%n%nSzczegóły: %2%n%nMożesz to powtórzyć przez „Napraw OmniConv” w menu Start.
pl.RepairShortcut=Napraw OmniConv
pl.RunFirefox=Zainstaluj rozszerzenie OmniConv w Firefoksie
pl.AskDeleteData=Usunąć też Twoje dane OmniConv (historię, pliki wynikowe i ustawienia)?%n%nLM Studio i pobrane modele zostaną.
en.GroupApp=App:
en.GroupAi=AI in LM Studio:
en.TaskGpu=Fast OCR on the NVIDIA card (about 3 GB more)
en.TaskFfmpeg=FFmpeg for audio and video
en.TaskLmStudio=Install LM Studio
en.TaskModels=AI models picked for this PC (downloaded in the background)
en.TaskAutostart=Start OmniConv with Windows
en.MachineTitle=Your computer
en.MachineSubtitle=Setup checked the hardware and picked the settings.
en.MachineIntro=You can untick anything you don't want on the next page.
en.LineGpu=Graphics card:  %1
en.LineGpuVram=%1 (%2 GB)
en.LineNoGpu=no NVIDIA card, OCR and AI run on the CPU
en.LineOtherGpu=%1 (%2 GB), OCR runs on the CPU
en.LineRam=Memory:  %1 GB
en.LineHave=Already installed:  %1
en.LineNeed=Will install:  %1
en.LineNone=nothing
en.LineModels=AI models in LM Studio:
en.RoleOcr=OCR of photos and scans
en.RoleMain=Text, PDF editor, OCR fixes, Anki flashcards
en.StateHave=already downloaded
en.StateGet=to download
en.StateEnv=set by you in .env
en.StateMain=the main model reads images too
en.StateNone=hardware too weak, skipped
en.LineDownload=To download: about %1 GB, in the background after setup. OmniConv works right away, AI features start once the download finishes.
en.LineNoDownload=All models are already downloaded.
en.Step_uv=Preparing uv…
en.Step_python=Installing Python and libraries (may take a few minutes)…
en.Step_ffmpeg=Installing FFmpeg…
en.Step_lmstudio=Installing LM Studio…
en.Step_server=Starting the LM Studio server…
en.Step_models=Setting up AI models…
en.StepCount=Step %1 of %2
en.SetupFailed=OmniConv could not be prepared (step: %1).%n%nDetails: %2%n%nAfter fixing the problem, run "Repair OmniConv" from the Start menu.
en.SetupWarn=OmniConv is ready, but this did not work: %1.%n%nDetails: %2%n%nYou can retry with "Repair OmniConv" in the Start menu.
en.RepairShortcut=Repair OmniConv
en.RunFirefox=Install the OmniConv extension in Firefox
en.AskDeleteData=Also delete your OmniConv data (history, output files and settings)?%n%nLM Studio and the downloaded models stay.
de.GroupApp=App:
de.GroupAi=KI in LM Studio:
de.TaskGpu=Schnelle Texterkennung auf der NVIDIA-Karte (etwa 3 GB mehr)
de.TaskFfmpeg=FFmpeg für Audio und Video
de.TaskLmStudio=LM Studio installieren
de.TaskModels=KI-Modelle passend zum Computer (werden im Hintergrund geladen)
de.TaskAutostart=OmniConv mit Windows starten
de.MachineTitle=Dein Computer
de.MachineSubtitle=Das Setup hat die Hardware geprüft und die Einstellungen gewählt.
de.MachineIntro=Auf der nächsten Seite kannst du abwählen, was du nicht möchtest.
de.LineGpu=Grafikkarte:  %1
de.LineGpuVram=%1 (%2 GB)
de.LineNoGpu=keine NVIDIA-Karte, Texterkennung und KI laufen auf dem Prozessor
de.LineOtherGpu=%1 (%2 GB), Texterkennung auf dem Prozessor
de.LineRam=Arbeitsspeicher:  %1 GB
de.LineHave=Schon installiert:  %1
de.LineNeed=Wird installiert:  %1
de.LineNone=nichts
de.LineModels=KI-Modelle in LM Studio:
de.RoleOcr=Texterkennung für Fotos und Scans
de.RoleMain=Text, PDF-Editor, OCR-Korrektur, Anki-Karten
de.StateHave=schon geladen
de.StateGet=wird geladen
de.StateEnv=von dir in .env festgelegt
de.StateMain=das Hauptmodell liest auch Bilder
de.StateNone=Hardware zu schwach, übersprungen
de.LineDownload=Download: etwa %1 GB, im Hintergrund nach der Installation. OmniConv läuft sofort, die KI-Funktionen starten nach dem Download.
de.LineNoDownload=Alle Modelle sind schon geladen.
de.Step_uv=uv wird vorbereitet…
de.Step_python=Python und Bibliotheken werden installiert (das kann einige Minuten dauern)…
de.Step_ffmpeg=FFmpeg wird installiert…
de.Step_lmstudio=LM Studio wird installiert…
de.Step_server=Der LM-Studio-Server wird gestartet…
de.Step_models=KI-Modelle werden eingerichtet…
de.StepCount=Schritt %1 von %2
de.SetupFailed=OmniConv konnte nicht vorbereitet werden (Schritt: %1).%n%nEinzelheiten: %2%n%nBehebe das Problem und starte danach „OmniConv reparieren“ im Startmenü.
de.SetupWarn=OmniConv ist bereit, aber das hat nicht geklappt: %1.%n%nEinzelheiten: %2%n%nDu kannst es mit „OmniConv reparieren“ im Startmenü wiederholen.
de.RepairShortcut=OmniConv reparieren
de.RunFirefox=OmniConv-Erweiterung in Firefox installieren
de.AskDeleteData=Auch deine OmniConv-Daten löschen (Verlauf, Ergebnisse und Einstellungen)?%n%nLM Studio und die geladenen Modelle bleiben.
es.GroupApp=Aplicación:
es.GroupAi=IA en LM Studio:
es.TaskGpu=OCR rápido con la tarjeta NVIDIA (unos 3 GB más)
es.TaskFfmpeg=FFmpeg para audio y vídeo
es.TaskLmStudio=Instalar LM Studio
es.TaskModels=Modelos de IA elegidos para este equipo (se descargan en segundo plano)
es.TaskAutostart=Iniciar OmniConv con Windows
es.MachineTitle=Tu ordenador
es.MachineSubtitle=El instalador ha comprobado el equipo y ha elegido los ajustes.
es.MachineIntro=En la página siguiente puedes desmarcar lo que no quieras.
es.LineGpu=Tarjeta gráfica:  %1
es.LineGpuVram=%1 (%2 GB)
es.LineNoGpu=sin tarjeta NVIDIA, el OCR y la IA usan el procesador
es.LineOtherGpu=%1 (%2 GB), el OCR usa el procesador
es.LineRam=Memoria:  %1 GB
es.LineHave=Ya instalado:  %1
es.LineNeed=Se instalará:  %1
es.LineNone=nada
es.LineModels=Modelos de IA en LM Studio:
es.RoleOcr=OCR de fotos y escaneos
es.RoleMain=Texto, editor de PDF, corrección del OCR, tarjetas de Anki
es.StateHave=ya descargado
es.StateGet=por descargar
es.StateEnv=elegido por ti en .env
es.StateMain=el modelo principal también lee imágenes
es.StateNone=equipo demasiado limitado, omitido
es.LineDownload=Descarga: unos %1 GB, en segundo plano después de la instalación. OmniConv funciona enseguida y las funciones de IA, cuando termine la descarga.
es.LineNoDownload=Todos los modelos están ya descargados.
es.Step_uv=Preparando uv…
es.Step_python=Instalando Python y las bibliotecas (puede tardar unos minutos)…
es.Step_ffmpeg=Instalando FFmpeg…
es.Step_lmstudio=Instalando LM Studio…
es.Step_server=Iniciando el servidor de LM Studio…
es.Step_models=Preparando los modelos de IA…
es.StepCount=Paso %1 de %2
es.SetupFailed=No se ha podido preparar OmniConv (paso: %1).%n%nDetalles: %2%n%nCuando resuelvas el problema, ejecuta "Reparar OmniConv" desde el menú Inicio.
es.SetupWarn=OmniConv está listo, pero esto no ha funcionado: %1.%n%nDetalles: %2%n%nPuedes repetirlo con "Reparar OmniConv" en el menú Inicio.
es.RepairShortcut=Reparar OmniConv
es.RunFirefox=Instalar la extensión de OmniConv en Firefox
es.AskDeleteData=¿Eliminar también tus datos de OmniConv (historial, resultados y ajustes)?%n%nLM Studio y los modelos descargados se quedan.

[Tasks]
Name: "gpu"; Description: "{cm:TaskGpu}"; GroupDescription: "{cm:GroupApp}"; Check: HasNvidia
Name: "ffmpeg"; Description: "{cm:TaskFfmpeg}"; GroupDescription: "{cm:GroupApp}"; Check: NeedsFfmpeg
Name: "autostart"; Description: "{cm:TaskAutostart}"; GroupDescription: "{cm:GroupApp}"
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:GroupApp}"
Name: "lmstudio"; Description: "{cm:TaskLmStudio}"; GroupDescription: "{cm:GroupAi}"; Check: NeedsLmStudio
Name: "models"; Description: "{cm:TaskModels}"; GroupDescription: "{cm:GroupAi}"; Check: HasModelPlan

[Files]
Source: "{#Stage}\installer\setup.ps1"; Flags: dontcopy
Source: "{#Stage}\app\model_catalog.json"; Flags: dontcopy
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\installer"

[Icons]
Name: "{group}\OmniConv"; Filename: "{sys}\wscript.exe"; Parameters: "//nologo ""{app}\start.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\app\static\ico.ico"
Name: "{group}\{cm:RepairShortcut}"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\setup.ps1"" -Mode install -AppDir ""{app}""{code:RepairSwitches}"; WorkingDir: "{app}"; IconFilename: "{app}\app\static\ico.ico"
Name: "{group}\{cm:UninstallProgram,OmniConv}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\OmniConv"; Filename: "{sys}\wscript.exe"; Parameters: "//nologo ""{app}\start.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\app\static\ico.ico"; Tasks: desktopicon
Name: "{userstartup}\OmniConv"; Filename: "{sys}\wscript.exe"; Parameters: "//nologo ""{app}\start.vbs"" --autostart"; WorkingDir: "{app}"; IconFilename: "{app}\app\static\ico.ico"; Tasks: autostart

[Run]
Filename: "{sys}\wscript.exe"; Parameters: "//nologo ""{app}\start.vbs"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,OmniConv}"; Flags: postinstall nowait skipifsilent
#if HasXpi
Filename: "{code:FirefoxExe}"; Parameters: """{app}\extension\omniconv.xpi"""; Description: "{cm:RunFirefox}"; Flags: postinstall nowait skipifsilent; Check: HasFirefox
#endif

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\installer"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\scripts"
Type: filesandordirs; Name: "{app}\extension"

[Code]
var
  Info: TStringList;
  SetupWarn, SetupFailedStep: String;

function PowerShellExe: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

function InfoValue(const Key: String): String;
var
  I, P: Integer;
begin
  Result := '';
  if Info = nil then Exit;
  for I := 0 to Info.Count - 1 do
  begin
    P := Pos('=', Info[I]);
    if (P > 0) and (Copy(Info[I], 1, P - 1) = Key) then
    begin
      Result := Copy(Info[I], P + 1, Length(Info[I]));
      Exit;
    end;
  end;
end;

function PreviousAppDir: String;
begin
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E3B4C1A-6F2D-4B7E-9A51-3C0D2E7F9B14}_is1', 'InstallLocation', Result) then
    Result := '';
end;

procedure Detect;
var
  Code: Integer;
  OutFile, AppDir: String;
begin
  Info := TStringList.Create;
  ExtractTemporaryFile('setup.ps1');
  ExtractTemporaryFile('model_catalog.json');
  OutFile := ExpandConstant('{tmp}\detect.txt');
  AppDir := RemoveBackslashUnlessRoot(PreviousAppDir);
  if (AppDir = '') or not DirExists(AppDir) then
    AppDir := ExpandConstant('{tmp}');
  Exec(PowerShellExe, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\setup.ps1') + '" -Mode detect -AppDir "' + AppDir + '" -Out "' + OutFile + '"',
    ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code);
  if FileExists(OutFile) then
    Info.LoadFromFile(OutFile);
  Log('Detected: ' + Info.CommaText);
end;

function HasNvidia: Boolean;
begin
  Result := InfoValue('nvidia') = '1';
end;

function NeedsFfmpeg: Boolean;
begin
  Result := InfoValue('ffmpeg') <> '1';
end;

function NeedsLmStudio: Boolean;
begin
  Result := InfoValue('lmstudio') <> '1';
end;

function HasModelPlan: Boolean;
begin
  Result := (InfoValue('model_ocr') <> '') or (InfoValue('model_main') <> '');
end;

function HasFirefox: Boolean;
begin
  Result := (InfoValue('firefox') <> '') and FileExists(InfoValue('firefox'));
end;

function FirefoxExe(Param: String): String;
begin
  Result := InfoValue('firefox');
end;

function JoinList(const Items: TArrayOfString): String;
var
  I: Integer;
begin
  Result := '';
  for I := 0 to GetArrayLength(Items) - 1 do
  begin
    if Result <> '' then
      Result := Result + ', ';
    Result := Result + Items[I];
  end;
  if Result = '' then
    Result := CustomMessage('LineNone');
end;

procedure AddTo(var Items: TArrayOfString; const Value: String);
begin
  SetArrayLength(Items, GetArrayLength(Items) + 1);
  Items[GetArrayLength(Items) - 1] := Value;
end;

function ModelLine(const Role, Name: String): String;
var
  Key, State, Text: String;
begin
  Key := InfoValue('model_' + Role);
  State := InfoValue('state_' + Role);
  if Key = '' then
    Text := CustomMessage('StateNone')
  else if State = 'have' then
    Text := Key + '  (' + CustomMessage('StateHave') + ')'
  else if State = 'env' then
    Text := Key + '  (' + CustomMessage('StateEnv') + ')'
  else if State = 'main' then
    Text := CustomMessage('StateMain')
  else
    Text := Key + '  (' + CustomMessage('StateGet') + ')';
  Result := '   ' + Name + ':  ' + Text;
end;

function MachineText: String;
var
  Have, Need: TArrayOfString;
  Gpu: String;
begin
  if InfoValue('gpu') = '' then
    Gpu := CustomMessage('LineNoGpu')
  else if HasNvidia then
    Gpu := FmtMessage(CustomMessage('LineGpuVram'), [InfoValue('gpu'), InfoValue('vram')])
  else if InfoValue('vram') <> '0' then
    Gpu := FmtMessage(CustomMessage('LineOtherGpu'), [InfoValue('gpu'), InfoValue('vram')])
  else
    Gpu := InfoValue('gpu') + ' — ' + CustomMessage('LineNoGpu');
  if InfoValue('uv') = '1' then AddTo(Have, 'uv') else AddTo(Need, 'uv, Python');
  if InfoValue('ffmpeg') = '1' then AddTo(Have, 'FFmpeg') else AddTo(Need, 'FFmpeg');
  if InfoValue('lmstudio') = '1' then AddTo(Have, 'LM Studio') else AddTo(Need, 'LM Studio');
  if HasFirefox then AddTo(Have, 'Firefox');
  Result := FmtMessage(CustomMessage('LineGpu'), [Gpu]) + #13#10 +
    FmtMessage(CustomMessage('LineRam'), [InfoValue('ram')]) + #13#10 +
    FmtMessage(CustomMessage('LineHave'), [JoinList(Have)]) + #13#10 +
    FmtMessage(CustomMessage('LineNeed'), [JoinList(Need)]) + #13#10#13#10 +
    CustomMessage('LineModels') + #13#10 +
    ModelLine('ocr', CustomMessage('RoleOcr')) + #13#10 +
    ModelLine('main', CustomMessage('RoleMain')) + #13#10#13#10;
  if InfoValue('pull') <> '' then
    Result := Result + FmtMessage(CustomMessage('LineDownload'), [InfoValue('download')])
  else
    Result := Result + CustomMessage('LineNoDownload');
end;

function InitializeSetup: Boolean;
begin
  Detect;
  Result := True;
end;

procedure InitializeWizard;
begin
  CreateOutputMsgMemoPage(wpSelectDir, CustomMessage('MachineTitle'), CustomMessage('MachineSubtitle'),
    CustomMessage('MachineIntro'), MachineText);
end;

procedure StopRunningApp;
var
  Code: Integer;
  Dir: String;
begin
  Dir := ExpandConstant('{app}');
  Exec(PowerShellExe, '-NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $_.Path -like ''' + Dir + '\*'' } | Stop-Process -Force"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningApp;
  Result := '';
end;

function FieldValue(const Line, Key: String): String;
var
  Rest: String;
  P: Integer;
begin
  Result := '';
  Rest := ';' + Line + ';';
  P := Pos(';' + Key + '=', Rest);
  if P = 0 then Exit;
  Rest := Copy(Rest, P + Length(Key) + 2, Length(Rest));
  Result := Copy(Rest, 1, Pos(';', Rest) - 1);
end;

procedure OnSetupLine(const S: String; const Error, FirstLine: Boolean);
var
  Line, Step: String;
  Index, Total: Integer;
begin
  Log('setup.ps1: ' + S);
  if Copy(S, 1, 2) <> '@@' then Exit;
  Line := Copy(S, 3, Length(S));
  Step := FieldValue(Line, 'step');
  Index := StrToIntDef(FieldValue(Line, 'index'), 0);
  Total := StrToIntDef(FieldValue(Line, 'total'), 0);
  if FieldValue(Line, 'failed') <> '' then
    SetupFailedStep := FieldValue(Line, 'failed');
  if FieldValue(Line, 'warn') <> '' then
    SetupWarn := FieldValue(Line, 'warn');
  if Step <> '' then
  begin
    WizardForm.StatusLabel.Caption := CustomMessage('Step_' + Step);
    if Total > 0 then
    begin
      WizardForm.FilenameLabel.Caption := FmtMessage(CustomMessage('StepCount'), [IntToStr(Index + 1), IntToStr(Total)]);
      WizardForm.ProgressGauge.Max := Total * 10;
      WizardForm.ProgressGauge.Position := Index * 10 + 3;
    end;
  end;
end;

function RepairSwitches(Param: String): String;
begin
  Result := '';
  if WizardIsTaskSelected('gpu') then Result := Result + ' -Gpu';
  if WizardIsTaskSelected('ffmpeg') then Result := Result + ' -Ffmpeg';
  if WizardIsTaskSelected('lmstudio') then Result := Result + ' -LmStudio';
  if WizardIsTaskSelected('models') then Result := Result + ' -Models';
end;

procedure RunSetupScript;
var
  Params, LogFile: String;
  Code: Integer;
begin
  Params := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\installer\setup.ps1') + '" -Mode install -AppDir "' + ExpandConstant('{app}') + '"' + RepairSwitches('');
  LogFile := ExpandConstant('{app}\logs\install.log');
  SetupWarn := '';
  SetupFailedStep := '';
  WizardForm.ProgressGauge.Position := 0;
  if not ExecAndLogOutput(PowerShellExe, Params, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code, @OnSetupLine) then
    Code := -1;
  WizardForm.ProgressGauge.Position := WizardForm.ProgressGauge.Max;
  if (Code <> 0) or (SetupFailedStep <> '') then
  begin
    if SetupFailedStep = '' then SetupFailedStep := IntToStr(Code);
    SuppressibleMsgBox(FmtMessage(CustomMessage('SetupFailed'), [SetupFailedStep, LogFile]), mbError, MB_OK, IDOK);
  end
  else if SetupWarn <> '' then
    SuppressibleMsgBox(FmtMessage(CustomMessage('SetupWarn'), [SetupWarn, LogFile]), mbInformation, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    RunSetupScript;
end;

procedure RemoveFileMenu;
var
  Types: TArrayOfString;
  Base: String;
  I: Integer;
begin
  Base := 'Software\Classes\SystemFileAssociations';
  if RegGetSubkeyNames(HKCU, Base, Types) then
    for I := 0 to GetArrayLength(Types) - 1 do
      RegDeleteKeyIncludingSubkeys(HKCU, Base + '\' + Types[I] + '\shell\OmniConv');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
  Dir: String;
begin
  Dir := ExpandConstant('{app}');
  if CurUninstallStep = usUninstall then
    Exec(PowerShellExe, '-NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $_.Path -like ''' + Dir + '\*'' } | Stop-Process -Force"',
      '', SW_HIDE, ewWaitUntilTerminated, Code);
  if CurUninstallStep = usPostUninstall then
    RemoveFileMenu;
  if (CurUninstallStep = usPostUninstall) and DirExists(Dir) then
    if SuppressibleMsgBox(CustomMessage('AskDeleteData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(Dir, True, True, True);
end;
