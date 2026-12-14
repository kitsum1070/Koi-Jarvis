@echo off
:: quick-git: pull, stage everything, commit and push in one go.
::   Double-click: shows the changes, Enter commits with an auto message and pushes.
::   Terminal:     quick-git.bat "Your message"   (no prompt, closes on success)
:: Re-running with a clean tree pushes any commits left over from a failed push.
::
:: Safety checks, silent unless they find something:
::   files over 100 MB, keys, .env files and AI assistant files are left out of the commit
::   added text that looks like a key, a token or your user folder path stops the commit
::     (double-click: type yes to commit anyway)
::   more than 20 deleted files: shown before you confirm; a message argument stops instead
::   a branch whose history the remote does not share (e.g. a backup of an old private
::     repo) is never pushed
::   commits that exist only on your personal branch never go to the public remote
setlocal DisableDelayedExpansion
for /f "tokens=2 delims=:." %%C in ('chcp') do set "oldcp=%%C"
chcp 65001 >nul
pushd "%~dp0"

:: GitHub rejects any file over 100 MB
set "LIMIT=104857600"

:: Never committed; they stay on disk. Edit this list to taste.
set PRIVATE_FILES=":(icase,glob)**/.env" ":(icase,glob)**/.env.*" ":(exclude,icase,glob)**/.env.example" ":(exclude,icase,glob)**/.env.sample" ":(exclude,icase,glob)**/.env.template" ":(icase,glob)**/*.pem" ":(icase,glob)**/*.key" ":(icase,glob)**/*.p12" ":(icase,glob)**/*.pfx" ":(icase,glob)**/*.kdbx" ":(icase,glob)**/id_rsa*" ":(icase,glob)**/id_ed25519*" ":(icase,glob)**/id_ecdsa*" ":(icase,glob)**/credentials*.json" ":(icase,glob)**/client_secret*.json" ":(icase,glob)**/CLAUDE.md" ":(icase,glob)**/.claude/**" ":(icase,glob)**/.claude-plugin/**" ":(icase,glob)**/.mcp.json"

:: AWS, GitHub, OpenAI, Anthropic, Slack and Google keys, and private key blocks
set "SECRET_RE=AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,}|sk-(proj-|ant-)?[A-Za-z0-9_-]{32,}|xox[abprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
set "DELETE_WARN=20"

:: Your private branch and the remote that is public
set "PERSONAL_BRANCH=personal"
set "PUBLIC_REMOTE=origin"
set "FIND=%SystemRoot%\System32\find.exe"

:: Unquoted on purpose: the quotes around the message keep & and | inside it
set argMsg=%*
if defined argMsg set "argMsg=%argMsg:"=%"
set "isInteractive=1"
if defined argMsg set "isInteractive="
if defined isInteractive cls

:: ================== Repo checks ==================
git rev-parse --is-inside-work-tree >nul 2>&1
if errorlevel 1 goto :NotRepo
for /f "delims=" %%T in ('git rev-parse --show-toplevel') do cd /d "%%T"
for /f "delims=" %%D in ('git rev-parse --git-path rebase-merge') do if exist "%%D" goto :PullConflict
for /f "delims=" %%D in ('git rev-parse --git-path rebase-apply') do if exist "%%D" goto :PullConflict

set "branch="
for /f "delims=" %%B in ('git branch --show-current') do set "branch=%%B"
if not defined branch goto :Detached

set "upstream="
for /f "delims=" %%U in ('git rev-parse --abbrev-ref --symbolic-full-name "@{u}" 2^>nul') do set "upstream=%%U"
:: Push where git push would: the branch's push remote, then its upstream remote
set "remote="
for /f "delims=" %%R in ('git config "branch.%branch%.pushRemote"') do set "remote=%%R"
if not defined remote for /f "delims=" %%R in ('git config remote.pushDefault') do set "remote=%%R"
if not defined remote if defined upstream for /f "delims=" %%R in ('git config "branch.%branch%.remote"') do set "remote=%%R"
if defined remote goto :RemoteKnown
for /f "delims=" %%R in ('git remote') do if not defined remote set "remote=%%R"
git remote get-url origin >nul 2>&1 && set "remote=origin"
:RemoteKnown
set "remoteUrl=none"
if defined remote for /f "delims=" %%L in ('git remote get-url "%remote%"') do set "remoteUrl=%%L"

set "track=%upstream%"
if not defined upstream set "track=no upstream yet"
echo ============================================
echo  Repo:   %CD%
echo  Branch: %branch%  -^>  %track%
echo  Push:   %remoteUrl%
echo ============================================

:: ================== Pull ==================
if not defined upstream goto :CheckHistory
echo.
git pull --rebase=merges --autostash
set "pullRc=%errorlevel%"
:: Never commit conflict markers: stop on unmerged files or a rebase left in progress
for /f "delims=" %%F in ('git diff --name-only --diff-filter^=U') do goto :PullConflict
for /f "delims=" %%D in ('git rev-parse --git-path rebase-merge') do if exist "%%D" goto :PullConflict
for /f "delims=" %%D in ('git rev-parse --git-path rebase-apply') do if exist "%%D" goto :PullConflict
:: Anything else (offline, login) is not fatal
if "%pullRc%"=="0" goto :CheckHistory
echo.
echo [WARNING] Could not pull. Committing locally anyway; the push may fail too.

:: ================== Unpushed history ==================
:CheckHistory
:: Catch oversized files in earlier unpushed commits before adding more on top
if not defined remote goto :Stage
git rev-parse -q --verify HEAD >nul || goto :Stage
set "bigInHistory=0"
for /f "tokens=1,2,*" %%A in ('git rev-list --objects HEAD --not --remotes ^| git cat-file --batch-check^="%%(objecttype) %%(objectsize) %%(rest)"') do if "%%A"=="blob" call :CheckBlob %%B "%%C"
if %bigInHistory% GTR 0 goto :BigInHistory

:: ================== Stage ==================
:Stage
git add -A
if errorlevel 1 goto :Failed

:: Unstage files GitHub would reject, so they never get committed
set "skipped=0"
for /f "delims=" %%F in ('git -c core.quotepath^=false diff --cached --name-only --diff-filter^=AM') do call :CheckSize "%%F"
if %skipped% GTR 0 echo Add the skipped files to .gitignore to stop this warning.

:: Leave keys, .env files and AI assistant files out (they stay on disk)
set "keptOut=0"
for /f "delims=" %%F in ('git -c core.quotepath^=false diff --cached --name-only --no-renames --diff-filter^=ACM -- %PRIVATE_FILES%') do call :KeepOut "%%F"
if %keptOut% GTR 0 echo Add the kept-out files to .gitignore to stop this warning.

git diff --cached --quiet
if not errorlevel 1 goto :NothingToCommit

:: ================== Content checks ==================
:: Stop on added text that looks like a key, a token or your user folder path
set "suspect="
git diff --cached --quiet -G"%SECRET_RE%" || set "suspect=1"
git diff --cached --quiet -S"%USERPROFILE%" || set "suspect=1"
git diff --cached --quiet -S"%USERPROFILE:\=/%" || set "suspect=1"
if not defined suspect goto :CheckDeletes
echo.
echo [CHECK] These files add or remove text that looks like a key, a token or your user folder path:
git -c core.quotepath=false diff --cached --name-only -G"%SECRET_RE%"
git -c core.quotepath=false diff --cached --name-only -S"%USERPROFILE%"
git -c core.quotepath=false diff --cached --name-only -S"%USERPROFILE:\=/%"
if not defined isInteractive goto :SuspectStop
set "go="
set /p "go=Type yes to commit them anyway, or press Enter to stop > "
setlocal EnableDelayedExpansion
if /i "!go!"=="yes" (endlocal & goto :CheckDeletes)
endlocal
goto :SuspectStop

:CheckDeletes
set "deleted=0"
for /f %%N in ('git diff --cached --name-only --diff-filter^=D ^| "%FIND%" /c /v ""') do set "deleted=%%N"
set "deleteNote="
if %deleted% LEQ %DELETE_WARN% goto :Message
if defined isInteractive (set "deleteNote=1" & goto :Message)
echo.
echo [CHECK] This commit deletes %deleted% files. Run without a message to see them and confirm.
git reset -q
goto :Failed

:Message

:: ================== Commit message ==================
:: Default message names the first three changed files
set "count=0"
set "names="
for /f "delims=" %%F in ('git -c core.quotepath^=false diff --cached --name-only') do call :AddName "%%F"
set "defaultMsg=Update %names%"
if %count% GTR 3 set /a more=count-3
if %count% GTR 3 set "defaultMsg=%defaultMsg% and %more% more"

echo.
git -c core.quotepath=false status --short
if defined deleteNote (echo. & echo [CHECK] This commit deletes %deleted% files ^(the D lines above^).)

set "commitMsg=%argMsg%"
if defined commitMsg goto :Commit

echo.
setlocal EnableDelayedExpansion
echo Message: !defaultMsg!
endlocal
echo [Enter] commit and push    [q] quit    or type your own message
set "commitMsg="
set /p "commitMsg=> "

setlocal EnableDelayedExpansion
if /i "!commitMsg!"=="q" (endlocal & goto :Cancelled)
endlocal
if not defined commitMsg set "commitMsg=%defaultMsg%"

:: ================== Commit ==================
:Commit
:: Message goes through a file so quotes, & and ! survive
set "msgFile=%TEMP%\quick-git-msg-%RANDOM%.txt"
setlocal EnableDelayedExpansion
> "!msgFile!" echo(!commitMsg!
endlocal
git commit -q -F "%msgFile%"
set "rc=%errorlevel%"
del "%msgFile%" >nul 2>&1
if not "%rc%"=="0" goto :CommitFailed
echo.
git log -1 --format="Committed %%h: %%s"

:: ================== Push ==================
:Push
if not defined remote goto :NoRemote
:: Never push a history the remote does not share: it would publish all of it
set "remoteHasRefs="
for /f %%R in ('git for-each-ref --count^=1 "refs/remotes/%remote%"') do set "remoteHasRefs=1"
if defined remoteHasRefs for /f %%C in ('git rev-list --max-parents^=0 HEAD --not --remotes^="%remote%"') do goto :Unrelated

:: Commits that are only on the personal branch never go to the public remote
if /i not "%remote%"=="%PUBLIC_REMOTE%" goto :PushNow
if /i "%branch%"=="%PERSONAL_BRANCH%" goto :PersonalToPublic
git show-ref --verify --quiet "refs/heads/%PERSONAL_BRANCH%" || goto :PushNow
:: Commits made on personal form the first-parent line of its local and remote copies.
:: On each line the oldest unpublished commit is an ancestor of every newer one.
set "leakLine="
for /f %%L in ('git for-each-ref "--format=%%(refname)" "refs/heads/%PERSONAL_BRANCH%" "refs/remotes/*/%PERSONAL_BRANCH%"') do if not defined leakLine call :CheckOwnLine %%L
if defined leakLine goto :PersonalLeak

:PushNow
echo.
if defined upstream (git push) else (git push -u "%remote%" "%branch%")
if errorlevel 1 goto :PushFailed
goto :Success

:: ================== Outcomes ==================
:NothingToCommit
echo.
echo Nothing new to commit.
git rev-parse -q --verify HEAD >nul || goto :Success
if not defined upstream goto :Push
set "ahead=0"
for /f %%N in ('git rev-list --count "@{u}..HEAD"') do set "ahead=%%N"
if "%ahead%"=="0" (echo Everything is up to date. & goto :Success)
echo Found %ahead% earlier commit^(s^) not pushed yet.
goto :Push

:BigInHistory
echo.
echo [ERROR] Unpushed commits contain the files above, which GitHub will reject. Nothing was committed.
if not defined isInteractive goto :BigHelp
if not defined upstream goto :BigHelp
echo Press [f] to fix: undo the unpushed commits ^(your files stay as they are^),
echo skip the big files and commit everything else again.
set "fix="
set /p "fix=[f] fix    [Enter] quit > "
if /i not "%fix%"=="f" goto :BigHelp
git reset -q --soft "%upstream%"
echo.
goto :Stage

:BigHelp
set "resetTo=%upstream%"
if not defined resetTo set "resetTo=^<last pushed commit^>"
echo To fix by hand: add the files to .gitignore, run  git reset --soft %resetTo%
echo then run this script again.
goto :Failed

:SuspectStop
git reset -q
echo.
echo Nothing was committed. Remove that text or add the file to .gitignore, then run this again.
if not defined isInteractive echo To commit it anyway, double-click quick-git and type yes.
goto :Failed

:Unrelated
echo.
echo [ERROR] "%branch%" has history that %remote% does not have ^(a different first commit^).
echo Pushing it would publish all of that history, so nothing was pushed.
echo Commits stay local. Switch back with: git switch main
goto :Failed

:PersonalToPublic
echo.
echo [ERROR] "%branch%" is your personal branch and %remote% is public, so nothing was pushed.
echo Commits stay local. Give it a private remote once, for example:
echo   git push -u private %branch%
goto :Failed

:PersonalLeak
echo.
echo [ERROR] "%branch%" contains these commits made on "%PERSONAL_BRANCH%" that %remote% does not have:
set "shown=0"
for /f %%C in ('git rev-list --first-parent --topo-order --reverse %leakLine% --not --remotes^="%remote%"') do call :ShowLeak %%C || goto :LeakListed
:LeakListed
echo Nothing was pushed. Copy only the commits you want public onto main with git cherry-pick.
goto :Failed

:NotRepo
echo [ERROR] Not inside a git repository: %CD%
goto :Failed

:Detached
echo [ERROR] Detached HEAD. Check out a branch first.
goto :Failed

:PullConflict
echo.
echo [ERROR] Unresolved pull conflict. Nothing was committed. Conflicted files:
git -c core.quotepath=false diff --name-only --diff-filter=U
echo Fix the ^<^<^<^<^<^<^< markers in those files, then:
echo   if a rebase is in progress, run "git add -A" and "git rebase --continue"
echo   if git says your changes were stashed, run "git stash drop"
echo and run this script again.
goto :Failed

:CommitFailed
echo.
echo [ERROR] Commit failed ^(see above^). Your changes are still staged.
goto :Failed

:PushFailed
echo.
echo [ERROR] Push failed ^(see above^). The commit is saved locally.
echo Fix the cause ^(internet, login, rejected file^) and run this script again to push it.
goto :Failed

:NoRemote
echo.
echo No remote is set up, so the commit stays local.
goto :Success

:Cancelled
git reset -q
echo Cancelled. Nothing was committed.
set "rc=0"
goto :Exit

:Success
echo.
echo Done.
if defined isInteractive "%SystemRoot%\System32\timeout.exe" /t 5 2>nul
set "rc=0"
goto :Exit

:Failed
echo.
if defined isInteractive pause
set "rc=1"
goto :Exit

:Exit
if defined oldcp chcp %oldcp% >nul
popd
exit /b %rc%

:: ================== Helpers ==================
:: Sets "big" when the size in %1 is over LIMIT (10+ digits skips 32-bit overflow)
:IsBig
set "big="
set "num=%~1"
if not "%num:~9,1%"=="" (set "big=1" & exit /b)
if %num% GTR %LIMIT% set "big=1"
exit /b

:: Unstages a staged file if it is over the limit
:CheckSize
set "f=%~1"
set "f=%f:/=\%"
set "sz="
for %%S in ("%f%") do set "sz=%%~zS"
if not defined sz exit /b
call :IsBig %sz%
if not defined big exit /b
git reset -q -- "%~1"
set /a skipped+=1
echo [SKIPPED] %~1 ^(%sz:~0,-6% MB, over the 100 MB limit^)
exit /b

:: Unstages a file that should never be committed
:KeepOut
git reset -q -- "%~1"
set /a keptOut+=1
echo [KEPT OUT] %~1 ^(key, .env or AI assistant file^)
exit /b

:: Reports a blob in unpushed history that is over the limit
:CheckBlob
call :IsBig %1
if not defined big exit /b
set /a bigInHistory+=1
set "sz=%~1"
echo [TOO BIG] %~2 ^(%sz:~0,-6% MB^)
exit /b

:: Sets "leakLine" to %1 when HEAD holds the oldest unpublished commit made on that ref
:CheckOwnLine
set "oldest="
for /f %%C in ('git rev-list --first-parent --topo-order --reverse %1 --not --remotes^="%remote%"') do if not defined oldest set "oldest=%%C"
if not defined oldest exit /b
git merge-base --is-ancestor %oldest% HEAD && set "leakLine=%1"
exit /b

:: Prints one leaked commit; fails once the list ends or ten are shown
:ShowLeak
if %shown% GEQ 10 exit /b 1
git merge-base --is-ancestor %1 HEAD || exit /b 1
git log -1 --format="  %%h %%s" %1
set /a shown+=1
exit /b 0

:: Collects up to three file names for the default message
:AddName
set /a count+=1
if %count% GTR 3 exit /b
set "f=%~1"
set "f=%f:/=\%"
for %%N in ("%f%") do set "nm=%%~nxN"
if defined names (set "names=%names%, %nm%") else set "names=%nm%"
exit /b
