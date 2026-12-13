@echo off
rem Re-run UE AgentKit setup for this project (change agents, settings, regenerate, doctor, uninstall).
setlocal DisableDelayedExpansion
call "%~dp0setup\ue_agentkit_setup.cmd" %* & call exit /b %%ERRORLEVEL%%
