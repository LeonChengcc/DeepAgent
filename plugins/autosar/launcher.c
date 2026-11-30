/* Minimal Windows launcher: forwards argv to the bundled Python tool script. */
#include <windows.h>
#include <stdio.h>
#include <string.h>

static const char *PYTHON = HARNESS_PYTHON_PATH;
static const char *SCRIPT = HARNESS_SCRIPT_PATH;

int main(int argc, char **argv) {
    const char *python = getenv("HARNESS_PYTHON");
    if (python == NULL || python[0] == '\0') {
        python = PYTHON;
    }

    char command[32768];
    int written = snprintf(command, sizeof(command), "\"%s\" -X utf8 \"%s\"", python, SCRIPT);
    for (int i = 1; i < argc && written > 0 && written < (int)sizeof(command); i++) {
        int used = snprintf(command + written, sizeof(command) - written, " \"%s\"", argv[i]);
        if (used > 0) {
            written += used;
        }
    }
    if (written <= 0 || written >= (int)sizeof(command)) {
        fprintf(stderr, "launcher: command line too long\n");
        return 125;
    }

    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));

    if (!CreateProcessA(NULL, command, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
        fprintf(stderr, "launcher: CreateProcess failed (%lu)\n", GetLastError());
        return 126;
    }

    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return (int)code;
}
