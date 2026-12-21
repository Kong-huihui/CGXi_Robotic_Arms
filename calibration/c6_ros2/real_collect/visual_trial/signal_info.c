#define _GNU_SOURCE
#include <signal.h>
#include <unistd.h>
#include <fcntl.h>
#include <stdint.h>
#include <time.h>
#include <errno.h>
static struct sigaction original;
static int fd=-1;
static void note(int sig, siginfo_t *info, void *context) {
    int e=errno;
    struct timespec t={0};
    clock_gettime(CLOCK_REALTIME,&t);
    int64_t row[8]={t.tv_sec,t.tv_nsec,getpid(),getppid(),sig,info->si_code,info->si_pid,info->si_uid};
    ssize_t count=write(fd,row,sizeof(row));
    (void)count;
    errno=e;
    if(original.sa_flags & SA_SIGINFO) original.sa_sigaction(sig,info,context);
    else original.sa_handler(sig);
}
int install_record(const char *name) {
    if(fd!=-1 || sigaction(SIGTERM,0,&original)!=0 || original.sa_handler==SIG_DFL || original.sa_handler==SIG_IGN) return -1;
    fd=open(name,O_WRONLY|O_CREAT|O_CLOEXEC|O_APPEND,0600);
    if(fd<0) return -1;
    struct sigaction act=original;
    act.sa_flags|=SA_SIGINFO;
    act.sa_sigaction=note;
    return sigaction(SIGTERM,&act,0);
}
