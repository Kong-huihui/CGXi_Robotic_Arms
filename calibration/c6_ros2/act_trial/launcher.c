/* Native file-manager entry point. Opening the UI never starts a C6 session. */
#define _POSIX_C_SOURCE 200809L
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    char path[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", path, sizeof path - 1);
    if (n > 0 && n < (ssize_t)sizeof path - 1) {
        path[n] = '\0';
        char *slash = strrchr(path, '/');
        if (slash) {
            *slash = '\0';
            if (chdir(path) == 0 && access("calibration/c6_ros2/act_trial/panel.py", R_OK) == 0)
                execl("/usr/bin/python3", "/usr/bin/python3", "-E", "-s", "-B",
                      "calibration/c6_ros2/act_trial/panel.py", (char *)NULL);
        }
    }
    perror("C6 launcher");
    execl("/usr/bin/zenity", "zenity", "--error", "--title=ACT 右臂控制台",
          "--text=启动失败。请将启动程序留在 CGxi 根目录，并确认系统 Python 和面板文件可用。",
          (char *)NULL);
    return 1;
}
