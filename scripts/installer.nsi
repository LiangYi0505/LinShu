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
BrandingText "LinShu   /   ${VERSION}"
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
!define MUI_WELCOMEFINISHPAGE_BITMAP "dist\wizard.bmp"
!define MUI_WELCOMEFINISHPAGE_BITMAP_STRETCH FitControl
!define MUI_TEXTCOLOR 183B40
!define MUI_WELCOMEPAGE_TITLE "林枢  LinShu"
!define MUI_WELCOMEPAGE_TEXT ""
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeContent
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE WelcomeNext
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_PRE DirectoryNeeded
!define MUI_DIRECTORYPAGE_TEXT_TOP "请选择空文件夹。模型和设置会保存在这里的 Data 文件夹中，建议选择空间充足的磁盘。"
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "林枢已就绪"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishContent
!define MUI_FINISHPAGE_TITLE "林枢已就绪"
!define MUI_FINISHPAGE_TEXT "从首页选择聊天、画图或使用已有模型。$\r$\n$\r$\n本机已经有模型？不用重复下载。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\林枢.exe"
!define MUI_FINISHPAGE_RUN_TEXT "打开林枢"
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!define MUI_FINISHPAGE_SHOWREADME_TEXT "创建桌面快捷方式"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION MakeShortcut
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "只移除林枢程序。保留 Data 中的模型、配置和日志，以及 Rollback 中的上一版程序。"
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Var Lab
Var Params
Var Stage
Var Prior
Var Existing
Var ChangeDir
Var HeaderFont
Var BodyFont
Var BoldFont

!macro Info Y H Font Color Text
    ${NSD_CreateLabel} 122u ${Y}u 192u ${H}u "${Text}"
    Pop $0
    SetCtlColors $0 "${Color}" "FFFFFF"
    SendMessage $0 ${WM_SETFONT} ${Font} 0
!macroend

Function ChooseFolder
    Pop $0
    StrCpy $ChangeDir 1
    GetDlgItem $0 $HWNDPARENT 1
    System::Call 'user32::PostMessageW(p r0, i ${BM_CLICK}, p 0, p 0)'
FunctionEnd

Function WelcomeContent
    StrCpy $ChangeDir 0
    ${If} $Lab != 1
    ${AndIf} $Prior == ""
    ${AndIf} ${FileExists} "$INSTDIR\LinShu.install"
        StrCpy $Prior $INSTDIR
    ${EndIf}
    ShowWindow $mui.WelcomePage.Title 0
    ShowWindow $mui.WelcomePage.Text 0
    ${If} $HeaderFont == ""
        CreateFont $HeaderFont "Microsoft YaHei UI" 15 700
        CreateFont $BoldFont "Microsoft YaHei UI" 9 700
        CreateFont $BodyFont "Microsoft YaHei UI" 9
    ${EndIf}
    GetDlgItem $1 $HWNDPARENT 1
    ${If} $Prior != ""
        !insertmacro Info 14 22 $HeaderFont 103E44 "升级林枢"
        !insertmacro Info 40 31 $BodyFont 40616A "保留已有模型、设置和组件。$\r$\n本次只更新林枢程序。"
        !insertmacro Info 82 14 $BoldFont 10796D "原安装位置"
        !insertmacro Info 132 14 $BoldFont 10796D "升级前，先退出林枢"
        !insertmacro Info 150 34 $BodyFont 40616A "右键点击系统托盘中的林枢图标，选择退出。旧版程序会备份到 Rollback。"
        ${NSD_SetText} $1 "立即升级"
    ${Else}
        !insertmacro Info 14 22 $HeaderFont 103E44 "安装林枢"
        !insertmacro Info 40 32 $BodyFont 40616A "在电脑上聊天、画图、查资料。$\r$\n不用提前安装 Python 或绘图引擎。"
        !insertmacro Info 82 14 $BoldFont 10796D "安装位置"
        ${NSD_CreateButton} 255u 98u 56u 20u "更改位置"
        Pop $0
        SendMessage $0 ${WM_SETFONT} $BodyFont 0
        ${NSD_OnClick} $0 ChooseFolder
        !insertmacro Info 132 14 $BoldFont 10796D "模型按需下载"
        !insertmacro Info 150 34 $BodyFont 40616A "安装包只含程序。模型和设置默认保存在安装目录的 Data 文件夹里。"
        ${NSD_SetText} $1 "立即安装"
    ${EndIf}
    ${If} $Prior != ""
        ${NSD_CreateText} 122u 99u 188u 18u "$INSTDIR"
        Pop $0
    ${Else}
        ${NSD_CreateText} 122u 99u 128u 18u "$INSTDIR"
        Pop $0
    ${EndIf}
    SendMessage $0 ${EM_SETREADONLY} 1 0
    SendMessage $0 ${WM_SETFONT} $BodyFont 0
    SetCtlColors $0 "21474B" "EFF6F5"
FunctionEnd

Function FinishContent
    SendMessage $mui.FinishPage.Title ${WM_SETFONT} $HeaderFont 0
    SendMessage $mui.FinishPage.Text ${WM_SETFONT} $BodyFont 0
    ${If} $Prior != ""
        ${NSD_SetText} $mui.FinishPage.Title "林枢已更新"
        ${NSD_SetText} $mui.FinishPage.Text "已保留模型和个人设置。$\r$\n$\r$\n上一版程序保存在 Rollback 文件夹。"
    ${EndIf}
    ${If} $Lab == 1
        SendMessage $mui.FinishPage.Run ${BM_SETCHECK} 0 0
        EnableWindow $mui.FinishPage.Run 0
        EnableWindow $mui.FinishPage.ShowReadme 0
    ${EndIf}
FunctionEnd

Function WelcomeNext
    ${If} $Prior == ""
    ${AndIf} ${FileExists} "$INSTDIR\*.*"
    ${AndIfNot} ${FileExists} "$INSTDIR\LinShu.install"
        StrCpy $ChangeDir 1
    ${EndIf}
FunctionEnd

Function DirectoryNeeded
    ${If} $ChangeDir != 1
        Abort
    ${EndIf}
FunctionEnd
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
    ${If} $Lab == 1
        Return
    ${EndIf}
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
