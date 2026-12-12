; Installateur Windows d'Endurance AI Coach (Inno Setup 6), compilé par fabriquer_installateur.ps1 :
;   ISCC.exe /DVersion=1.0.0 /DSource=<programme PyInstaller> /DSortie=<dossier dist> installateur.iss
;
; Installation pour l'utilisateur Windows seul, sans droits administrateur, dans %LOCALAPPDATA%\Programs.
; Les données (base, clés du coach IA, sessions des montres) sont dans %LOCALAPPDATA%\Endurance AI Coach : une mise
; à jour n'y touche pas, la désinstallation propose de les effacer (« Non » par défaut).
; AppId ne doit jamais changer : c'est lui qui fait reconnaître une installation existante lors d'une mise à jour.

#define NomAppli "Endurance AI Coach"
#define ExeAppli "EnduranceAICoach.exe"
#ifndef Version
  #define Version "1.0.0"
#endif
#ifndef Source
  #define Source "..\..\construction\pyinstaller\dist\EnduranceAICoach"
#endif
#ifndef Sortie
  #define Sortie "..\..\dist"
#endif

[Setup]
AppId={{EB3999C2-9CFC-46F2-AC74-B43324C0D9D8}
AppName={#NomAppli}
AppVersion={#Version}
AppVerName={#NomAppli} {#Version}
AppPublisher={#NomAppli}
VersionInfoVersion={#Version}
VersionInfoDescription=Installation de {#NomAppli}
DefaultDirName={autopf}\{#NomAppli}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Sortie}
OutputBaseFilename=EnduranceAICoach-Setup-{#Version}
SetupIconFile=icone.ico
UninstallDisplayIcon={app}\{#ExeAppli}
UninstallDisplayName={#NomAppli}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Même nom que le verrou créé par le programme (lanceur.py) : l'installateur demande de le fermer s'il tourne
AppMutex=EnduranceAICoach
ShowLanguageDialog=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "Créer une icône sur le Bureau"; GroupDescription: "Raccourcis :"

[InstallDelete]
; Une mise à jour remplace tout le programme (jamais les données, rangées ailleurs)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#NomAppli}"; Filename: "{app}\{#ExeAppli}"
Name: "{autodesktop}\{#NomAppli}"; Filename: "{app}\{#ExeAppli}"; Tasks: bureau

[Run]
Filename: "{app}\{#ExeAppli}"; Description: "Ouvrir {#NomAppli}"; Flags: nowait postinstall skipifsilent
; Mise à jour lancée depuis l'application (installation silencieuse, /RELANCER=oui) : elle se rouvre une fois installée
Filename: "{app}\{#ExeAppli}"; Flags: nowait; Check: RelancerApresMiseAJour

[Code]
function RelancerApresMiseAJour: Boolean;
begin
  Result := CompareText(ExpandConstant('{param:RELANCER|non}'), 'oui') = 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Donnees: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Donnees := ExpandConstant('{localappdata}\{#NomAppli}');
    if DirExists(Donnees) then
      if SuppressibleMsgBox(
           'Effacer aussi tes données (séances, profil, clés du coach IA, connexions des montres) ?' + #13#10 + #13#10 +
           'Choisis « Non » pour les retrouver si tu réinstalles l''application.' + #13#10 + #13#10 + Donnees,
           mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
        DelTree(Donnees, True, True, True);
  end;
end;
