; Compile against the extracted Windows portable release with
; makensis -DVERSION=0.5.0 -DSOURCE=/absolute/path/to/OpenRevu windows.nsi
Unicode true
RequestExecutionLevel user
Name "OpenRevu ${VERSION}"
OutFile "OpenRevu-${VERSION}-Windows-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\OpenRevu\${VERSION}"
SetCompressor /SOLID lzma
!include MUI2.nsh
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenRevu-${VERSION}"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "OpenRevu"
  SetShellVarContext current
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\OpenRevu\${VERSION}"
  IfFileExists "$INSTDIR\*.*" exists
  IfFileExists "$SMPROGRAMS\OpenRevu ${VERSION}.lnk" exists
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\OpenRevu ${VERSION}.lnk" "$INSTDIR\OpenRevu.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "OpenRevu ${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\OpenRevu.exe"
  WriteRegStr HKCU "${KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  Goto done
  exists:
  MessageBox MB_OK 'OpenRevu ${VERSION} is already installed. Remove that version before reinstalling.' /SD IDOK
  Abort
  done:
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  StrCmp $INSTDIR "$LOCALAPPDATA\Programs\OpenRevu\${VERSION}" +2
  Abort
  Delete "$SMPROGRAMS\OpenRevu ${VERSION}.lnk"
  DeleteRegKey HKCU "${KEY}"
  Delete "$INSTDIR\OpenRevu.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir "$INSTDIR"
SectionEnd
