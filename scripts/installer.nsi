Unicode true
RequestExecutionLevel user
ManifestDPIAware true
SetCompress off
CRCCheck force
!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!include x64.nsh
!include WordFunc.nsh
!insertmacro VersionCompare
Name "林枢 LinShu"
Caption "林枢 LinShu   |   v${VERSION}"
OutFile "dist\LinShu-Setup-${VERSION}-x64.exe"
BrandingText "LinShu   ·   本地模型控制中心"
InstallDir "$LOCALAPPDATA\Programs\LinShu"
VIProductVersion "${NUMERIC}"
VIAddVersionKey "ProductName" "LinShu"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "林枢安装向导"
VIAddVersionKey "LegalCopyright" "LinShu contributors"
!define ARP "Software\Microsoft\Windows\CurrentVersion\Uninstall\LinShu"
!define MUI_ICON "src\linshu.ico"
!define MUI_UNICON "src\linshu.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "欢迎安装林枢"
!define MUI_WELCOMEPAGE_TEXT "本地模型管理、体验和 Agent 接入。$\r$\n$\r$\n安装包不含模型权重，不启动或修改 AstrBot。$\r$\n$\r$\n首次安装可选择文件夹，模型和配置存放在 Data 中。升级保留数据和上一版主程序。$\r$\n$\r$\n升级前请从系统托盘彻底退出林枢。"
!insertmacro MUI_PAGE_WELCOME
!define MUI_DIRECTORYPAGE_TEXT_TOP "建议使用空间充足的独立 LinShu 目录。升级时使用原安装位置。"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\林枢.exe"
!define MUI_FINISHPAGE_RUN_TEXT "打开林枢"
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!define MUI_FINISHPAGE_SHOWREADME_TEXT "创建桌面快捷方式"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION MakeShortcut
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "卸载应用，保留 Data 中的模型、配置、日志和回滚版本。"
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Var Lab
Var Params
Var Stage
Var Prior
Var Existing
Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_ICONSTOP "需要 64 位 Windows。" /SD IDOK
        Abort
    ${EndIf}
    SetRegView 64
    ${GetParameters} $Params
    ClearErrors
    ${GetOptions} $Params "/SANDBOX" $0
    ${IfNot} ${Errors}
        StrCpy $Lab 1
    ${EndIf}
    ClearErrors
    ${GetOptions} $Params "/UPDATE" $0
    ${IfNot} ${Errors}
        StrCpy $Prior $INSTDIR
        Return
    ${EndIf}
    ${If} $Lab = 1
        Return
    ${EndIf}
    ReadRegStr $Existing HKCU "${ARP}" "InstallLocation"
    ${If} $Existing != ""
    ${AndIf} ${FileExists} "$Existing\LinShu.install"
        StrCpy $INSTDIR $Existing
        StrCpy $Prior $Existing
    ${ElseIf} $INSTDIR != "$LOCALAPPDATA\Programs\LinShu"
        Return
    ${ElseIf} ${FileExists} "E:\*.*"
        StrCpy $INSTDIR "E:\LinShu"
    ${ElseIf} ${FileExists} "D:\*.*"
        StrCpy $INSTDIR "D:\LinShu"
    ${EndIf}
FunctionEnd
Function MakeShortcut
    SetOutPath "$INSTDIR"
    CreateShortCut "$DESKTOP\林枢.lnk" "$INSTDIR\林枢.exe" "" "$INSTDIR\林枢.exe" 0
    WriteRegDWORD HKCU "${ARP}" "DesktopLink" 1
FunctionEnd
Function .onVerifyInstDir
    ${If} $Prior != ""
    ${AndIf} $INSTDIR != $Prior
        Abort
    ${EndIf}
FunctionEnd
Section "林枢"
    SetRegView 64
    SetShellVarContext current
    StrLen $0 $INSTDIR
    ${If} $0 < 4
        Abort "请选择独立文件夹。"
    ${EndIf}
    ${If} $Prior != ""
    ${AndIf} $INSTDIR != $Prior
        Abort "升级时不能更改位置。"
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\LinShu.install"
        FileOpen $0 "$INSTDIR\LinShu.install" r
        FileRead $0 $1
        FileClose $0
        StrCpy $2 $1 7
        ${If} $2 != "LinShu:"
            Abort "不是兼容的 LinShu 安装目录。"
        ${EndIf}
        StrCpy $2 $1 "" 7
        ${VersionCompare} "$2" "${NUMERIC}" $3
        ${If} $3 = 1
            ; Only the exact pre-1.0 build markers 1.11.0.1 through 1.11.0.54
            ; may cross the numbering reset. A newer stable build must still be rejected.
            StrCpy $4 1
            ${Do}
                StrCmp $2 "1.11.0.$4" legacyBeta
                IntOp $4 $4 + 1
            ${LoopWhile} $4 <= 54
            Abort "已安装的版本更新，请勿降级。"
            legacyBeta:
        ${EndIf}
    ${Else}
        ; A Windows wildcard can also match the . and .. entries of an empty directory.
        StrCpy $4 0
        ClearErrors
        FindFirst $0 $1 "$INSTDIR\*"
        ${DoWhile} $1 != ""
            ${If} $1 != "."
            ${AndIf} $1 != ".."
                StrCpy $4 1
                ${ExitDo}
            ${EndIf}
            FindNext $0 $1
        ${Loop}
        FindClose $0
        ClearErrors
        ${If} $4 = 1
        ${OrIf} $Prior != ""
            MessageBox MB_ICONSTOP "目录已有其他文件或缺少安装标志。请选择空文件夹。" /SD IDOK
            Abort
        ${EndIf}
    ${EndIf}
    ${If} $Lab != 1
    ${AndIf} ${FileExists} "$INSTDIR\林枢.exe"
        waitApp:
        System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "LinShu_Model_Manager_Mutex") p.r0'
        ${If} $0 = 0
            System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "LinShu_Public_Library_Mutex") p.r0'
        ${EndIf}
        ${If} $0 != 0
            System::Call 'kernel32::CloseHandle(p r0)'
            MessageBox MB_ICONEXCLAMATION|MB_RETRYCANCEL "请从系统托盘彻底退出林枢，再点击重试。" /SD IDCANCEL IDRETRY waitApp
            Abort
        ${EndIf}
    ${EndIf}
    SetOutPath "$INSTDIR"
    SetOverwrite on
    CreateDirectory "$INSTDIR\Data"
    CreateDirectory "$INSTDIR\Rollback"
    ${If} ${FileExists} "$INSTDIR\Rollback\LinShu.pending.exe"
        ${If} ${FileExists} "$INSTDIR\林枢.exe"
            Abort "检测到上次中断的升级，请先备份并移走 Rollback 里的 LinShu.pending.exe。"
        ${EndIf}
        ClearErrors
        Rename "$INSTDIR\Rollback\LinShu.pending.exe" "$INSTDIR\林枢.exe"
        IfErrors 0 +2
        Abort "未能恢复上次安装，请检查文件占用。"
    ${EndIf}
    ClearErrors
    GetTempFileName $Stage "$INSTDIR"
    IfErrors fail
    File "/oname=$Stage" "dist\林枢·松间.exe"
    IfErrors fail
    ${If} ${FileExists} "$INSTDIR\林枢.exe"
        StrCpy $2 0
        waitRetry:
        ClearErrors
        Rename "$INSTDIR\林枢.exe" "$INSTDIR\Rollback\LinShu.pending.exe"
        IfErrors 0 swapped
        IntOp $2 $2 + 1
        Sleep 250
        IntCmp $2 28 askAgain waitRetry askAgain
        askAgain:
        MessageBox MB_ICONEXCLAMATION|MB_RETRYCANCEL "请从系统托盘彻底退出林枢，再点击重试。" /SD IDCANCEL IDRETRY waitRetry
        Goto fail
    ${EndIf}
    swapped:
    ClearErrors
    Rename "$Stage" "$INSTDIR\林枢.exe"
    ${If} ${Errors}
        Rename "$INSTDIR\Rollback\LinShu.pending.exe" "$INSTDIR\林枢.exe"
        Goto fail
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\Rollback\LinShu.pending.exe"
        Delete "$INSTDIR\Rollback\林枢.previous.exe"
        Rename "$INSTDIR\Rollback\LinShu.pending.exe" "$INSTDIR\Rollback\林枢.previous.exe"
    ${EndIf}
    File "docs\快速开始.txt"
    File "/oname=第三方许可.txt" "dist\ThirdPartyNotices.txt"
    File "/oname=icon.ico" "src\linshu.ico"
    File "/oname=icon.png" "dist\icon.png"
    FileOpen $0 "$INSTDIR\LinShu.install" w
    FileWrite $0 "LinShu:${NUMERIC}"
    FileClose $0
    WriteUninstaller "$INSTDIR\卸载林枢.exe"
    ${If} $Lab != 1
        WriteRegStr HKCU "${ARP}" "DisplayName" "林枢 LinShu"
        WriteRegStr HKCU "${ARP}" "DisplayVersion" "${VERSION}"
        WriteRegStr HKCU "${ARP}" "InstallLocation" "$INSTDIR"
        WriteRegStr HKCU "${ARP}" "DisplayIcon" "$INSTDIR\林枢.exe,0"
        WriteRegStr HKCU "${ARP}" "UninstallString" '"$INSTDIR\卸载林枢.exe"'
        WriteRegDWORD HKCU "${ARP}" "NoModify" 1
        WriteRegDWORD HKCU "${ARP}" "NoRepair" 1
        IfSilent +2
        CreateShortCut "$SMPROGRAMS\林枢.lnk" "$INSTDIR\林枢.exe" "" "$INSTDIR\林枢.exe" 0
    ${EndIf}
    Goto finish
    fail:
    Delete "$Stage"
    SetErrorLevel 2
    Abort "安装未完成，请检查文件占用和磁盘空间。"
    finish:
SectionEnd
Section "Uninstall"
    SetRegView 64
    SetShellVarContext current
    IfFileExists "$INSTDIR\LinShu.install" +2
    Abort
    FileOpen $0 "$INSTDIR\LinShu.install" r
    FileRead $0 $1
    FileClose $0
    StrCpy $2 $1 7
    ${If} $2 != "LinShu:"
        Abort
    ${EndIf}
    ClearErrors
    Delete "$INSTDIR\林枢.exe"
    ${If} ${Errors}
        MessageBox MB_ICONSTOP "请先退出林枢。" /SD IDOK
        Abort
    ${EndIf}
    ReadRegStr $1 HKCU "${ARP}" "InstallLocation"
    ${If} $1 == $INSTDIR
        ReadRegDWORD $2 HKCU "${ARP}" "DesktopLink"
        ${If} $2 = 1
            Delete "$DESKTOP\林枢.lnk"
        ${EndIf}
        Delete "$SMPROGRAMS\林枢.lnk"
        DeleteRegKey HKCU "${ARP}"
    ${EndIf}
    Delete "$INSTDIR\icon.ico"
    Delete "$INSTDIR\icon.png"
    Delete "$INSTDIR\快速开始.txt"
    Delete "$INSTDIR\第三方许可.txt"
    Delete "$INSTDIR\卸载林枢.exe"
    RMDir "$INSTDIR\Rollback"
    RMDir "$INSTDIR\Data"
    ${IfNot} ${FileExists} "$INSTDIR\Data\*.*"
    ${AndIfNot} ${FileExists} "$INSTDIR\Rollback\*.*"
        Delete "$INSTDIR\LinShu.install"
    ${EndIf}
    RMDir "$INSTDIR"
SectionEnd
