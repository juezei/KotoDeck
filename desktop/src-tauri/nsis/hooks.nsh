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
    RMDir /r "$INSTDIR\projects"
    RMDir /r "$INSTDIR\config"
    RMDir /r "$INSTDIR\saves"
    RMDir /r "$INSTDIR\cache"
    RMDir /r "$INSTDIR\logs"
    RMDir "$INSTDIR"
  ${EndIf}
!macroend
