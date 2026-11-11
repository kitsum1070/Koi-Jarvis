@echo off
:: quick-git: pull, stage everything, commit and push in one go.
::   Double-click: shows the changes, Enter commits with an auto message and pushes.
::   Terminal:     quick-git.bat "Your message"   (no prompt, closes on success)
:: Re-running with a clean tree pushes any commits left over from a failed push.
setlocal DisableDelayedExpansion
for /f "tokens=2 delims=:." %%C in ('chcp') do set "oldcp=%%C"
chcp 65001 >nul
pushd "%~dp0"

:: GitHub rejects any file over 100 MB
set "LIMIT=104857600"

set "argMsg=%*"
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
set "remote="
for /f "delims=" %%R in ('git remote') do if not defined remote set "remote=%%R"
git remote get-url origin >nul 2>&1 && set "remote=origin"

set "track=%upstream%"
if not defined upstream set "track=no upstream yet"
echo ============================================
echo  Repo:   %CD%
echo  Branch: %branch%  -^>  %track%
echo ============================================

:: ================== Pull ==================
if not defined upstream goto :CheckHistory
echo.
git pull --rebase --autostash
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

git diff --cached --quiet
if not errorlevel 1 goto :NothingToCommit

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

:: Reports a blob in unpushed history that is over the limit
:CheckBlob
call :IsBig %1
if not defined big exit /b
set /a bigInHistory+=1
set "sz=%~1"
echo [TOO BIG] %~2 ^(%sz:~0,-6% MB^)
exit /b

:: Collects up to three file names for the default message
:AddName
set /a count+=1
if %count% GTR 3 exit /b
set "f=%~1"
set "f=%f:/=\%"
for %%N in ("%f%") do set "nm=%%~nxN"
if defined names (set "names=%names%, %nm%") else set "names=%nm%"
exit /b
