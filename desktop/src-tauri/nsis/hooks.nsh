!macro NSIS_HOOK_POSTINSTALL
  ; Notify Windows Shell to refresh desktop/taskbar icon cache after install/upgrade
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; Remove portable KotoDeck data folders inside $INSTDIR only when the user
  ; opts into "Delete the application data" (or passes /DELETEAPPDATA), and
  ; never during in-place upgrades ($UpdateMode = 1).
  ${If} $DeleteAppDataCheckboxState = 1
  ${AndIf} $UpdateMode <> 1
    StrCpy $0 1
    IfSilent kotodeck_do_purge_data
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 \
      "确认一并删除 KotoDeck 本地数据目录吗？$\r$\n$\r$\n将永久清空以下数据（无法恢复）：$\r$\n• 游戏库记录与翻译词库 (projects/)$\r$\n• 存档备份压缩包 (saves/)$\r$\n• 软件配置与缓存 (config/, cache/, logs/)$\r$\n$\r$\n选择「否」将仅卸载程序并完整保留上述数据。" \
      IDYES kotodeck_do_purge_data
    StrCpy $0 0
    kotodeck_do_purge_data:
    ${If} $0 = 1
      RMDir /r "$INSTDIR\projects"
      RMDir /r "$INSTDIR\config"
      RMDir /r "$INSTDIR\saves"
      RMDir /r "$INSTDIR\cache"
      RMDir /r "$INSTDIR\logs"
      RMDir "$INSTDIR"
    ${EndIf}
  ${EndIf}
!macroend
