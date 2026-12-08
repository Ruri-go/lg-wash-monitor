#ifndef AppVersion
  #define AppVersion "1.0.1"
#endif

[Setup]
AppId={{B5B72A32-7CFB-4E57-A54B-29315C9A1672}
AppName=LG Wash Monitor
AppVersion={#AppVersion}
AppPublisher=LG Wash Monitor
AppPublisherURL=https://github.com/Ruri-go/lg-wash-monitor
DefaultDirName={localappdata}\Programs\LGWashMonitor
DefaultGroupName=LG Wash Monitor
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex=Local\LGWashMonitorThinQ
CloseApplications=no
UninstallDisplayIcon={app}\LGWashMonitor.exe
SetupIconFile=.build\LGWashMonitor.ico
OutputDir=dist
OutputBaseFilename=LGWashMonitor-Setup-{#AppVersion}-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "dist\LGWashMonitor.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\LG Wash Monitor"; Filename: "{app}\LGWashMonitor.exe"; WorkingDir: "{app}"
