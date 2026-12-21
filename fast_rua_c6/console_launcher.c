/* Native double-click launcher for the local Fast-RUA console. */
#define _POSIX_C_SOURCE 200809L
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    char path[PATH_MAX];
    ssize_t count = readlink("/proc/self/exe", path, sizeof path - 1);
    if (count > 0 && count < (ssize_t)sizeof path - 1) {
        path[count] = '\0';
        char *slash = strrchr(path, '/');
        if (slash) {
            *slash = '\0';
            if (chdir(path) == 0 && access("fast_rua_c6/console.py", R_OK) == 0) {
                execl("/usr/bin/python3", "/usr/bin/python3", "-E", "-s", "-B",
                      "fast_rua_c6/console.py", (char *)NULL);
            }
        }
    }
    perror("Fast-RUA launcher");
    execl("/usr/bin/zenity", "zenity", "--error", "--title=RUA 27B 推理控制台",
          "--text=启动失败。请将启动器放在 CGxi 项目根目录。", (char *)NULL);
    return 1;
}
