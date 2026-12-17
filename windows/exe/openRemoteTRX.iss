; SPDX-License-Identifier: AGPL-3.0-or-later
; Copyright (C) 2026 RF-DIY.COM
;
; Installateur EXE de la station pour Windows (installation express, lot E4a, étape 563 ; cahier
; docs/installation-express-cahier-des-charges.md § 7.1). Fabriqué par scripts/build_windows_exe.py, qui prépare le
; dossier Stage (python, hamlib, freedv, guard, windows) puis appelle ISCC avec /DAppVersion=... /DStage=... /DOutDir=...
; Non signé (décision 7) : une seule autorisation de Windows (UAC).
;
; GARDE DE FIN (cahier § 7.1, leçon de l'essai S0 du Store) : avant de remplacer un fichier (PrepareToInstall) et
; avant de désinstaller (InitializeUninstall), guard\installguard.py arrête la station proprement et relit le poste en
; réception ; émission en cours ou poste qui reste en émission = REFUS, rien n'est touché.

#ifndef AppVersion
  #error AppVersion manquant : lancer scripts/build_windows_exe.py
#endif
#ifndef Stage
  #error Stage manquant : lancer scripts/build_windows_exe.py
#endif
#ifndef OutDir
  #define OutDir "."
#endif

[Setup]
AppId={{6F1D2C1E-7A4B-4E58-9C6B-0B2E9A1D5F31}
AppName=openRemoteTRX
AppVersion={#AppVersion}
AppVerName=openRemoteTRX {#AppVersion}
AppPublisher=RF-DIY.COM
AppPublisherURL=https://bob56fr.github.io/openRemoteTRX/
AppSupportURL=https://bob56fr.github.io/openRemoteTRX/guide/
DefaultDirName={autopf}\openRemoteTRX
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19045
OutputDir={#OutDir}
OutputBaseFilename=openRemoteTRX-Setup-{#AppVersion}
SetupIconFile={#Stage}\windows\openRemoteTRX.ico
UninstallDisplayIcon={app}\windows\openRemoteTRX.ico
UninstallDisplayName=openRemoteTRX
LicenseFile={#Stage}\windows\LICENSE.txt
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Programmes qui tiennent encore un fichier (page d'installation ouverte, indicateur) : fermés par Windows APRÈS la
; garde (PrepareToInstall passe avant cette vérification), jamais relancés.
CloseApplications=force
RestartApplications=no
; bin\ ajouté au PATH du système par post-install.ps1 (étape 566) : terminaux ouverts ENSUITE prévenus
ChangesEnvironment=yes
ShowLanguageDialog=auto

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[CustomMessages]
french.TaskPrivate=Mettre le réseau de la maison en profil « Privé » (nécessaire pour joindre la station depuis le téléphone)
english.TaskPrivate=Set the home network to the « Private » profile (needed to reach the station from the phone)
german.TaskPrivate=Das Heimnetz auf das Profil „Privat“ stellen (nötig, um die Station vom Telefon aus zu erreichen)
spanish.TaskPrivate=Poner la red de casa en el perfil « Privada » (necesario para llegar a la estación desde el teléfono)
brazilianportuguese.TaskPrivate=Colocar a rede de casa no perfil “Privada” (necessário para acessar a estação pelo celular)
french.TaskNoSleep=Ne jamais mettre ce PC en veille quand il est sur secteur (la station doit rester joignable)
english.TaskNoSleep=Never put this PC to sleep when plugged in (the station must stay reachable)
german.TaskNoSleep=Diesen PC am Netzstrom nie in den Energiesparmodus versetzen (die Station muss erreichbar bleiben)
spanish.TaskNoSleep=No suspender nunca este PC cuando está enchufado (la estación debe seguir accesible)
brazilianportuguese.TaskNoSleep=Nunca colocar este PC em suspensão quando estiver na tomada (a estação deve continuar acessível)
french.TaskTray=Afficher l'indicateur de la station près de l'horloge
english.TaskTray=Show the station indicator next to the clock
german.TaskTray=Die Stationsanzeige neben der Uhr anzeigen
spanish.TaskTray=Mostrar el indicador de la estación junto al reloj
brazilianportuguese.TaskTray=Mostrar o indicador da estação ao lado do relógio
french.GroupWindows=Réglages de Windows :
english.GroupWindows=Windows settings:
german.GroupWindows=Windows-Einstellungen:
spanish.GroupWindows=Ajustes de Windows:
brazilianportuguese.GroupWindows=Configurações do Windows:
french.RunPage=Ouvrir la page d'installation (détection du poste, mot de passe)
english.RunPage=Open the setup page (rig detection, password)
german.RunPage=Die Installationsseite öffnen (Geräteerkennung, Passwort)
spanish.RunPage=Abrir la página de instalación (detección del equipo, contraseña)
brazilianportuguese.RunPage=Abrir a página de instalação (detecção do transceptor, senha)
french.RunStart=Démarrer la station
english.RunStart=Start the station
german.RunStart=Die Station starten
spanish.RunStart=Iniciar la estación
brazilianportuguese.RunStart=Iniciar a estação
french.GuardTransmitting=Le poste est EN ÉMISSION : finissez l'émission, puis relancez l'installation. Rien n'a été modifié.
english.GuardTransmitting=The rig is TRANSMITTING: finish the transmission, then run the setup again. Nothing was changed.
german.GuardTransmitting=Das Gerät SENDET: Beenden Sie die Sendung und starten Sie die Installation erneut. Nichts wurde geändert.
spanish.GuardTransmitting=El equipo está TRANSMITIENDO: termine la transmisión y vuelva a lanzar la instalación. No se ha cambiado nada.
brazilianportuguese.GuardTransmitting=O transceptor está TRANSMITINDO: termine a transmissão e execute a instalação de novo. Nada foi alterado.
french.GuardNoStop=La station ne s'arrête pas : arrêtez-la dans openRemoteTRX Console (menu 1.2), puis relancez. Rien n'a été modifié.
english.GuardNoStop=The station does not stop: stop it in openRemoteTRX Console (menu 1.2), then try again. Nothing was changed.
german.GuardNoStop=Die Station hält nicht an: Stoppen Sie sie in openRemoteTRX Console (Menü 1.2) und versuchen Sie es erneut. Nichts wurde geändert.
spanish.GuardNoStop=La estación no se detiene: deténgala en openRemoteTRX Console (menú 1.2) y vuelva a intentarlo. No se ha cambiado nada.
brazilianportuguese.GuardNoStop=A estação não para: pare-a no openRemoteTRX Console (menu 1.2) e tente de novo. Nada foi alterado.
french.GuardKeyed=LE POSTE RESTE EN ÉMISSION : remettez-le en réception sur sa face avant. Rien n'a été modifié.
english.GuardKeyed=THE RIG STAYS IN TRANSMIT: put it back to receive on its front panel. Nothing was changed.
german.GuardKeyed=DAS GERÄT BLEIBT AUF SENDUNG: Schalten Sie es an der Frontplatte auf Empfang zurück. Nichts wurde geändert.
spanish.GuardKeyed=EL EQUIPO SIGUE TRANSMITIENDO: vuélvalo a recepción en su panel frontal. No se ha cambiado nada.
brazilianportuguese.GuardKeyed=O TRANSCEPTOR CONTINUA TRANSMITINDO: volte-o para recepção no painel frontal. Nada foi alterado.
french.GuardOther=La vérification de la station a échoué (code %1) : rien n'a été modifié.
english.GuardOther=The station check failed (code %1): nothing was changed.
german.GuardOther=Die Prüfung der Station ist fehlgeschlagen (Code %1): Nichts wurde geändert.
spanish.GuardOther=La comprobación de la estación ha fallado (código %1): no se ha cambiado nada.
brazilianportuguese.GuardOther=A verificação da estação falhou (código %1): nada foi alterado.
french.ZipInstalled=openRemoteTRX est déjà installé par le zip. Désinstallez-le d'abord (Paramètres > Applications > openRemoteTRX) : la configuration est gardée.
english.ZipInstalled=openRemoteTRX is already installed from the zip. Uninstall it first (Settings > Apps > openRemoteTRX): the configuration is kept.
german.ZipInstalled=openRemoteTRX ist bereits aus dem Zip installiert. Deinstallieren Sie es zuerst (Einstellungen > Apps > openRemoteTRX): Die Konfiguration bleibt erhalten.
spanish.ZipInstalled=openRemoteTRX ya está instalado desde el zip. Desinstálelo primero (Configuración > Aplicaciones > openRemoteTRX): la configuración se conserva.
brazilianportuguese.ZipInstalled=O openRemoteTRX já está instalado pelo zip. Desinstale-o primeiro (Configurações > Aplicativos > openRemoteTRX): a configuração é mantida.

[Tasks]
Name: "privatenet"; Description: "{cm:TaskPrivate}"; GroupDescription: "{cm:GroupWindows}"
Name: "nosleep"; Description: "{cm:TaskNoSleep}"; GroupDescription: "{cm:GroupWindows}"
Name: "tray"; Description: "{cm:TaskTray}"; GroupDescription: "{cm:GroupWindows}"

[Files]
Source: "{#Stage}\guard\*"; DestDir: "{app}\guard"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\hamlib\*"; DestDir: "{app}\hamlib"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\freedv\*"; DestDir: "{app}\freedv"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist
Source: "{#Stage}\windows\*"; DestDir: "{app}\windows"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\bin\*"; DestDir: "{app}\bin"; Flags: ignoreversion

[InstallDelete]
; une version précédente ne laisse aucun module Python périmé
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\hamlib"
Type: filesandordirs; Name: "{app}\freedv"
Type: filesandordirs; Name: "{app}\bin"

[Icons]
Name: "{autoprograms}\openRemoteTRX"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoExit -Command ""& '{app}\python\python.exe' -m trxstation.console --config '{commonappdata}\trx-remote\station.toml'; if ($LASTEXITCODE -eq 0) {{ exit }"""; WorkingDir: "{commonappdata}\trx-remote"; IconFilename: "{app}\windows\openRemoteTRX.ico"
Name: "{userstartup}\openRemoteTRX - indicateur"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m trxstation.tray"; WorkingDir: "{commonappdata}\trx-remote"; Tasks: tray

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\windows\post-install.ps1"" -AppDir ""{app}"" {code:PostInstallFlags}"; Flags: runhidden waituntilterminated; StatusMsg: "openRemoteTRX : Windows…"
Filename: "{app}\python\python.exe"; Parameters: "-m trxstation.setup_wizard --express --page --navigateur --output ""{commonappdata}\trx-remote\station.toml"" --ensuite ""schtasks /Run /TN \""TRX distant\"""""; WorkingDir: "{commonappdata}\trx-remote"; Description: "{cm:RunPage}"; Flags: postinstall nowait; Check: not ConfigExists
Filename: "{sys}\schtasks.exe"; Parameters: "/Run /TN ""TRX distant"""; Description: "{cm:RunStart}"; Flags: postinstall runhidden nowait; Check: ConfigExists

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\windows\post-install.ps1"" -AppDir ""{app}"" -Uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "openRemoteTRXCleanup"

[Code]
const
  GUARD_OK = 0;
  GUARD_TRANSMITTING = 3;
  GUARD_NO_STOP = 4;
  GUARD_KEYED = 5;

function ConfigExists: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonappdata}\trx-remote\station.toml'));
end;

function PostInstallFlags(Param: String): String;
begin
  Result := '';
  if WizardIsTaskSelected('privatenet') then Result := Result + ' -PrivateNetwork';
  if WizardIsTaskSelected('nosleep') then Result := Result + ' -NoSleep';
end;

function GuardMessage(Code: Integer): String;
begin
  case Code of
    GUARD_TRANSMITTING: Result := CustomMessage('GuardTransmitting');
    GUARD_NO_STOP: Result := CustomMessage('GuardNoStop');
    GUARD_KEYED: Result := CustomMessage('GuardKeyed');
  else
    Result := FmtMessage(CustomMessage('GuardOther'), [IntToStr(Code)]);
  end;
end;

{ Garde de fin : Python embarqué + installguard.py (bibliothèque standard seule). Code 0 = on peut continuer. }
function RunGuard(PythonExe, Script: String): Integer;
var
  ResultCode: Integer;
begin
  if not Exec(PythonExe, '-I "' + Script + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := -1
  else
    Result := ResultCode;
end;

function ZipInstalled: Boolean;
begin
  Result := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\TRX distant');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Folder: String;
  Code: Integer;
begin
  Result := '';
  if ZipInstalled then
  begin
    Result := CustomMessage('ZipInstalled');
    exit;
  end;
  { garde extraite à part AVANT toute copie : elle tourne même sans version déjà installée }
  ExtractTemporaryFiles('{app}\guard\*');
  Folder := ExpandConstant('{tmp}\') + '{app}\guard\';
  Code := RunGuard(Folder + 'python.exe', Folder + 'installguard.py');
  if Code <> GUARD_OK then
    Result := GuardMessage(Code);
end;

function InitializeUninstall: Boolean;
var
  Code: Integer;
begin
  Result := True;
  Code := RunGuard(ExpandConstant('{app}\guard\python.exe'), ExpandConstant('{app}\guard\installguard.py'));
  if Code <> GUARD_OK then
  begin
    SuppressibleMsgBox(GuardMessage(Code), mbError, MB_OK, IDOK);
    Result := False;
  end;
end;
