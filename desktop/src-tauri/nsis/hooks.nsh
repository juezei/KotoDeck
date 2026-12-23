!macro NSIS_HOOK_PREINSTALL
  ; In interactive GUI installs (never silent or in-place updates), guard against
  ; manually pasting a shared existing parent directory (e.g. C:\Users\name\software
  ; or a drive root like D:\) by placing KotoDeck into a dedicated subfolder.
  ${IfNot} ${Silent}
  ${AndIf} $UpdateMode <> 1
    StrCpy $0 $INSTDIR
    kotodeck_strip_slash:
    StrCpy $1 $0 1 -1
    StrCmp $1 "\" 0 kotodeck_slash_done
      StrCpy $0 $0 -1
      Goto kotodeck_strip_slash
    kotodeck_slash_done:

    ; Skip if path already ends with \<PRODUCTNAME> (case-insensitive)
    StrCpy $1 "\${PRODUCTNAME}"
    StrLen $2 $1
    IntOp $2 0 - $2
    StrCpy $3 $0 "" $2
    StrCmp $3 $1 kotodeck_dir_ok

    ; Skip if target already looks like an existing KotoDeck installation
    IfFileExists "$0\${MAINBINARYNAME}.exe" kotodeck_dir_ok
    IfFileExists "$0\projects\*.*" kotodeck_dir_ok

    ; Detect drive root (e.g. "D:") or any pre-existing unrelated files/folders inside $0
    StrCpy $6 0
    StrLen $2 $0
    ${If} $2 <= 2
      StrCpy $6 1
    ${Else}
      FindFirst $4 $5 "$0\*.*"
      kotodeck_scan_loop:
      StrCmp $5 "" kotodeck_scan_done
      StrCmp $5 "." kotodeck_scan_next
      StrCmp $5 ".." kotodeck_scan_next
        StrCpy $6 1
        Goto kotodeck_scan_done
      kotodeck_scan_next:
      FindNext $4 $5
      Goto kotodeck_scan_loop
      kotodeck_scan_done:
      ${If} $4 != ""
        FindClose $4
      ${EndIf}
    ${EndIf}

    ${If} $6 = 1
      StrCpy $INSTDIR "$0\${PRODUCTNAME}"
      SetOutPath $INSTDIR
    ${EndIf}
    kotodeck_dir_ok:
  ${EndIf}

  ; On in-place upgrades (interactive, silent /S, or /UPDATE), purge the previous
  ; Sidecar _internal/ directory before extracting the new payload so removed
  ; runtime files (e.g. Tcl/Tk) never linger or break later zero-residue uninstalls.
  IfFileExists "$INSTDIR\${MAINBINARYNAME}.exe" kotodeck_clean_internal 0
  IfFileExists "$INSTDIR\kotodeck-server.exe" kotodeck_clean_internal kotodeck_clean_internal_done
  kotodeck_clean_internal:
    RMDir /r "$INSTDIR\_internal"
  kotodeck_clean_internal_done:
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Notify Windows Shell to refresh desktop/taskbar icon cache after install/upgrade
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; Never remove Sidecar runtime or portable data during in-place upgrades ($UpdateMode = 1).
  ${If} $UpdateMode <> 1
    ; Always purge any leftover PyInstaller _internal/ files from historical upgrades.
    RMDir /r "$INSTDIR\_internal"

    ; Remove portable KotoDeck data folders inside $INSTDIR only when the user
    ; opts into "Delete the application data" (or passes /DELETEAPPDATA).
    ${If} $DeleteAppDataCheckboxState = 1
      StrCpy $0 1
      IfSilent kotodeck_do_purge_data
      ; Match Windows UI language ($LANGUAGE LCID): 2052=zh-CN, 1028=zh-TW, 1041=ja-JP, default=en-US
      ${If} $LANGUAGE = 2052
        StrCpy $1 "确认一并删除 KotoDeck 本地数据目录吗？$\r$\n$\r$\n将永久清空以下数据（无法恢复）：$\r$\n• 游戏库记录与翻译词库 (projects/)$\r$\n• 存档备份压缩包 (saves/)$\r$\n• 软件配置与缓存 (config/, cache/, logs/)$\r$\n$\r$\n选择「否」将仅卸载程序并完整保留上述数据。"
      ${ElseIf} $LANGUAGE = 1028
        StrCpy $1 "確認一併刪除 KotoDeck 本機資料目錄嗎？$\r$\n$\r$\n將永久清空以下資料（無法復原）：$\r$\n• 遊戲庫紀錄與翻譯詞庫 (projects/)$\r$\n• 存檔備份壓縮檔 (saves/)$\r$\n• 軟體設定與快取 (config/, cache/, logs/)$\r$\n$\r$\n選擇「否」將僅解除安裝程式並完整保留上述資料。"
      ${ElseIf} $LANGUAGE = 1041
        StrCpy $1 "KotoDeck のローカルデータも一緒に削除しますか？$\r$\n$\r$\n以下のデータが完全に削除されます（復元不可）：$\r$\n• ゲームライブラリと翻訳辞書 (projects/)$\r$\n• セーブデータのバックアップ (saves/)$\r$\n• 設定とキャッシュ (config/, cache/, logs/)$\r$\n$\r$\n「いいえ」を選ぶと、アプリ本体のみ削除しデータは保持されます。"
      ${Else}
        StrCpy $1 "Also delete local KotoDeck data directories?$\r$\n$\r$\nThis will permanently remove (cannot be undone):$\r$\n• Game library records & translation dictionaries (projects/)$\r$\n• Save backup archives (saves/)$\r$\n• App settings & caches (config/, cache/, logs/)$\r$\n$\r$\nChoose 'No' to uninstall the app only and keep all your data."
      ${EndIf}
      MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "$1" IDYES kotodeck_do_purge_data
      StrCpy $0 0
      kotodeck_do_purge_data:
      ${If} $0 = 1
        RMDir /r "$INSTDIR\projects"
        RMDir /r "$INSTDIR\config"
        RMDir /r "$INSTDIR\saves"
        RMDir /r "$INSTDIR\cache"
        RMDir /r "$INSTDIR\logs"
      ${EndIf}
    ${EndIf}

    ; Remove $INSTDIR only if completely empty (never deletes kept user data).
    RMDir "$INSTDIR"
  ${EndIf}
!macroend
