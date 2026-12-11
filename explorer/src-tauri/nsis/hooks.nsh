; EU Data Explorer NSIS installer hooks (B7). Included by Tauri's stock NSIS template through
; bundle.windows.nsis.installerHooks. Only the documented hook macros are used.
;
; Uninstall behaviour (never on an update: the updater runs the old uninstaller with /UPDATE):
;   * the program files are removed by the stock section;
;   * the cache below %LOCALAPPDATA%\<bundle id> (snapshot copies, downloaded updates, WebView2
;     data) is always removed - except "pending\", see next point;
;   * unsent changes: if "pending\pending-<user>.json" holds at least one entry the user is asked
;     (Yes = keep, No = delete, Cancel = do not uninstall). A silent uninstall (/S) keeps them;
;   * the settings below %APPDATA%\<bundle id> are removed only if the stock "Delete the
;     application data" checkbox is ticked (or /DELETEAPPDATA is given). The stock wipe is
;     switched off here and redone below so that it can never delete kept changes.
; No admin rights, nothing outside the user profile and HKCU.
;
; Encoding: UTF-8 with BOM (the German/French/Spanish texts contain non-ASCII characters).
; LangString uses the numeric language ids because the language files are loaded after this
; file: 1033 English, 1031 German, 1036 French, 1034 Spanish.

Var EudeHavePending
Var EudeKeepPending
Var EudeDeleteSettings

LangString eudePendingWarning 1033 "There are still changes that have not been sent yet (saved on this computer).$\r$\n$\r$\nYes: keep them (you can send them after installing EU Data Explorer again).$\r$\nNo: delete them.$\r$\nCancel: do not uninstall, so you can send them first."
LangString eudePendingWarning 1031 "Es gibt noch Änderungen, die nicht gesendet wurden (auf diesem Computer gespeichert).$\r$\n$\r$\nJa: behalten (nach einer erneuten Installation von EU Data Explorer können Sie sie senden).$\r$\nNein: löschen.$\r$\nAbbrechen: nicht deinstallieren, damit Sie sie zuerst senden können."
LangString eudePendingWarning 1036 "Des modifications n'ont pas encore été envoyées (enregistrées sur cet ordinateur).$\r$\n$\r$\nOui : les conserver (vous pourrez les envoyer après une nouvelle installation d'EU Data Explorer).$\r$\nNon : les supprimer.$\r$\nAnnuler : ne pas désinstaller, pour pouvoir les envoyer d'abord."
LangString eudePendingWarning 1034 "Todavía hay cambios que no se han enviado (guardados en este equipo).$\r$\n$\r$\nSí: conservarlos (podrá enviarlos tras volver a instalar EU Data Explorer).$\r$\nNo: eliminarlos.$\r$\nCancelar: no desinstalar, para poder enviarlos antes."

!macro NSIS_HOOK_PREUNINSTALL
  StrCpy $EudeHavePending 0
  StrCpy $EudeKeepPending 0
  StrCpy $EudeDeleteSettings 0
  ${If} $UpdateMode <> 1
    ; remember the settings choice, then switch the stock wipe off (done in POSTUNINSTALL)
    StrCpy $EudeDeleteSettings $DeleteAppDataCheckboxState
    StrCpy $DeleteAppDataCheckboxState 0

    ; Which queue files hold entries? The app writes them as pretty JSON; an empty queue is the
    ; line `  "entries": []`, a queue with entries starts `  "entries": [` + newline. A file that
    ; cannot be read, or has no such line, counts as pending (never lose changes by a guess).
    ; The marker is pinned by the test pending_queue_marker_matches_the_installer in
    ; src-tauri/src/update.rs.
    SetShellVarContext current
    ClearErrors
    FindFirst $0 $1 "$LOCALAPPDATA\${BUNDLEID}\pending\pending-*.json"
    ${DoWhile} $1 != ""
      StrCpy $3 1
      ClearErrors
      FileOpen $2 "$LOCALAPPDATA\${BUNDLEID}\pending\$1" r
      ${If} $2 != ""
        ${Do}
          ClearErrors
          FileRead $2 $4
          ${If} ${Errors}
            ${ExitDo}
          ${EndIf}
          StrCpy $5 $4 13 2
          ${If} $5 == '"entries": []'
            StrCpy $3 0
            ${ExitDo}
          ${EndIf}
        ${Loop}
        FileClose $2
      ${EndIf}
      ${If} $3 = 1
        StrCpy $EudeHavePending 1
      ${EndIf}
      FindNext $0 $1
    ${Loop}
    FindClose $0

    ${If} $EudeHavePending = 1
      StrCpy $EudeKeepPending 1
      ; /SD IDYES: a silent uninstall (/S) keeps the changes and shows nothing
      MessageBox MB_YESNOCANCEL|MB_ICONEXCLAMATION|MB_DEFBUTTON1 "$(eudePendingWarning)" /SD IDYES IDYES eude_pending_decided IDNO eude_pending_delete
      ; Cancel: leave everything as it is (exit code 1 = cancelled, see reinstall.nsh)
      SetErrorLevel 1
      Quit
      eude_pending_delete:
      StrCpy $EudeKeepPending 0
      eude_pending_decided:
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    ; the stock "delete app data" block was skipped in PREUNINSTALL: do its work here
    DeleteRegKey HKCU "${MANUPRODUCTKEY}"
    DeleteRegKey /ifempty HKCU "${MANUKEY}"
    SetShellVarContext current
    ${If} $EudeDeleteSettings = 1
      RmDir /r "$APPDATA\${BUNDLEID}"
    ${EndIf}
    ${If} $EudeKeepPending = 1
      ; the cache goes, "pending\" stays
      FindFirst $0 $1 "$LOCALAPPDATA\${BUNDLEID}\*.*"
      ${DoWhile} $1 != ""
        ${If} $1 != "."
        ${AndIf} $1 != ".."
        ${AndIf} $1 != "pending"
          ${If} ${FileExists} "$LOCALAPPDATA\${BUNDLEID}\$1\*.*"
            RmDir /r "$LOCALAPPDATA\${BUNDLEID}\$1"
          ${Else}
            Delete "$LOCALAPPDATA\${BUNDLEID}\$1"
          ${EndIf}
        ${EndIf}
        FindNext $0 $1
      ${Loop}
      FindClose $0
    ${Else}
      RmDir /r "$LOCALAPPDATA\${BUNDLEID}"
    ${EndIf}
  ${EndIf}
!macroend
