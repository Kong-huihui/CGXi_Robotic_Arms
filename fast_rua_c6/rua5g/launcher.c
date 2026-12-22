/* Native double-click entry alongside the original C6 console. */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <limits.h>
#include <unistd.h>
#include <string.h>
int main(void) {
    char path[PATH_MAX];
    ssize_t n=readlink("/proc/self/exe",path,sizeof path-1);
    if(n<=0 || n>=(ssize_t)sizeof path-1) return 2;
    path[n]=0;
    char *p=strrchr(path,'/');
    if(!p) return 2;
    *p=0;
    if(chdir(path)!=0) return 2;
    execl("/usr/bin/python3","python3","-E","-s","-B","-u",
          "fast_rua_c6/rua5g/start.py",(char*)NULL);
    perror("Fast-RUA 5G");
    return 1;
}
