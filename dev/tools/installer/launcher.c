/* UE AgentKit.exe (9.0): starts the UE AgentKit app with the Python that came with it, then ends.

   Installed layout (tools/installer/installer.nsi):
     <install folder>\UE AgentKit.exe          this program
     <install folder>\runtime\pythonw.exe      the official Python for Windows, with Tk (tools/build_installer.sh)
     <install folder>\app\ue_agentkit_setup.cmd the kit: setup, and the app (--app)
   Command line: runtime\pythonw.exe -I -X utf8 app\ue_agentkit_setup.cmd --app --launcher "<this program>" <our args>
   -I: isolated, so no PYTHON* setting or package of the computer changes how the app runs. Built with mingw-w64
   (tools/build_installer.sh); no C runtime beyond what every Windows has. */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>

#define LONGPATH 32768

static const wchar_t *after_program_name(const wchar_t *cmd)
{
    /* the rest of our own command line, after our program's name (quoted or not) */
    if (*cmd == L'"') {
        cmd++;
        while (*cmd && *cmd != L'"')
            cmd++;
        if (*cmd == L'"')
            cmd++;
    } else {
        while (*cmd && *cmd != L' ' && *cmd != L'\t')
            cmd++;
    }
    while (*cmd == L' ' || *cmd == L'\t')
        cmd++;
    return cmd;
}

static void fail(const wchar_t *why)
{
    MessageBoxW(NULL, why, L"UE AgentKit", MB_OK | MB_ICONERROR);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show)
{
#define CMDMAX 32767

    static wchar_t self[LONGPATH], dir[LONGPATH], python[LONGPATH], kit[LONGPATH], cmd[CMDMAX + 1];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    DWORD n;
    wchar_t *slash;
    const wchar_t *rest;
    (void)inst; (void)prev; (void)args; (void)show;

    n = GetModuleFileNameW(NULL, self, LONGPATH);
    if (n == 0 || n >= LONGPATH) {
        fail(L"UE AgentKit cannot find where it is installed.");
        return 1;
    }
    lstrcpyW(dir, self);
    slash = dir + lstrlenW(dir);
    while (slash > dir && *slash != L'\\')
        slash--;
    *slash = 0;

    if (lstrlenW(dir) + 32 >= LONGPATH) {
        fail(L"UE AgentKit's install folder path is too long.");
        return 3;
    }
    lstrcpyW(python, dir);
    lstrcatW(python, L"\\runtime\\pythonw.exe");
    lstrcpyW(kit, dir);
    lstrcatW(kit, L"\\app\\ue_agentkit_setup.cmd");
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(kit) == INVALID_FILE_ATTRIBUTES) {
        fail(L"UE AgentKit is missing some of its files (runtime\\pythonw.exe or app\\ue_agentkit_setup.cmd).\n\n"
             L"Run the UE AgentKit installer again to repair it.");
        return 2;
    }
    rest = after_program_name(GetCommandLineW());
    if (lstrlenW(python) + lstrlenW(kit) + lstrlenW(self) + lstrlenW(rest) + 64 >= CMDMAX) {
        fail(L"UE AgentKit's command line is too long.");
        return 3;
    }
    lstrcpyW(cmd, L"\"");
    lstrcatW(cmd, python);
    lstrcatW(cmd, L"\" -I -X utf8 \"");
    lstrcatW(cmd, kit);
    lstrcatW(cmd, L"\" --app --launcher \"");
    lstrcatW(cmd, self);
    lstrcatW(cmd, L"\" ");
    lstrcatW(cmd, rest);

    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    ZeroMemory(&pi, sizeof pi);
    if (!CreateProcessW(python, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        fail(L"UE AgentKit could not start its Python (runtime\\pythonw.exe).\n\n"
             L"If a security program blocked it, allow it there, or run the UE AgentKit installer again.");
        return 4;
    }
    AllowSetForegroundWindow(pi.dwProcessId);     /* the app may come to the front: it was started by a click */
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
