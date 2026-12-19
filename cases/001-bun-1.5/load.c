// macOS loopback benchmark for server.ts. Four poll loops, 16 sockets each.
// One outstanding request per socket. Count validated completions, not writes.
// The parent runner provides its own gated child PID, never a server found by port.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define N 16
#define T 4
#define SEC 1000000000ULL
typedef unsigned long long U;
static inline U now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return (U)t.tv_sec*SEC+t.tv_nsec;
}
static struct sockaddr_in addr;
static atomic_int ready,go,online;
static U start;
static char req[256];
static int len;
typedef struct { U count[2], fail[2], retry, first, slots, invalid; } Stats;
typedef struct { int state, off, n, seen; U next; char buf[4097]; } Conn;
static Stats stats[T];
// States: 0 connecting, 1 sending, 2 reading the response.
static void *worker(void *arg) {
    Stats *s=arg;
    struct pollfd p[N]={0};
    Conn c[N]={0};
    for (int i=0;i<N;i++) p[i].fd=-1;
    atomic_fetch_add(&ready,1);
    while (!atomic_load(&go)) usleep(50);
    U end=start+11*SEC, split=start+SEC;
    for (;;) {
        U t=now();
        if (t>=end) break;
        int waiting=0;
        for (int i=0;i<N;i++) {
            if (p[i].fd>=0) continue;
            if (t<c[i].next) { waiting=1; continue; }
            int fd=socket(AF_INET,SOCK_STREAM,0);
            if (fd<0 || fcntl(fd,F_SETFL,O_NONBLOCK)<0) {perror("socket"); exit(2);}
            p[i]=(struct pollfd){fd,POLLOUT,0};
            c[i].state=c[i].off=c[i].n=0;
            int r=connect(fd,(struct sockaddr *)&addr,sizeof addr);
            if (r==0) c[i].state=1;
            else if (errno!=EINPROGRESS) {
                if (errno==ECONNREFUSED && !atomic_load(&online)) s->retry++;
                else s->fail[t>=split]++;
                close(fd); p[i].fd=-1; c[i].next=now()+500000; waiting=1;
            }
        }
        int r=poll(p,N,waiting?1:10);
        if (r<0) {if (errno==EINTR) continue; perror("poll"); exit(2);}
        for (int i=0;i<N && r;i++) {
            if (!p[i].revents) continue;
            r--;
            Conn *a=&c[i];
            int fd=p[i].fd,err=0;
            socklen_t elen=sizeof err;
            if (a->state==0) {
                if (getsockopt(fd,SOL_SOCKET,SO_ERROR,&err,&elen)<0 || err) goto bad;
                a->state=1;
            }
            if (a->state==1) {
                ssize_t n=send(fd,req+a->off,len-a->off,0);
                if (n<0 && (errno==EAGAIN || errno==EINTR)) continue;
                if (n<=0) goto bad;
                if ((a->off+=n)==len) { a->state=2; p[i].events=POLLIN; }
                continue;
            }
            ssize_t n=recv(fd,a->buf+a->n,4096-a->n,0);
            if (n<0 && (errno==EAGAIN || errno==EINTR)) continue;
            if (n<=0) goto bad;
            a->n+=n; a->buf[a->n]=0;
            char *h=strstr(a->buf,"\r\n\r\n");
            if (!h) { if (a->n==4096) goto invalid; continue; }
            char *cl=strcasestr(a->buf,"\r\nContent-Length:");
            if (strncmp(a->buf,"HTTP/1.1 200 ",13) || !cl || cl>=h) goto invalid;
            char *ep;
            if (strtol(cl+17,&ep,10)!=11 || strncmp(ep,"\r\n",2)) goto invalid;
            int body=a->n-(int)(h+4-a->buf);
            if (body<11) continue;
            if (body!=11 || memcmp(h+4,"{\"ok\":true}",11)) goto invalid;
            t=now();
            if (t>=end) goto done;
            if (!s->first) { s->first=t; atomic_store(&online,1); }
            if (!a->seen) { a->seen=1; s->slots++; }
            s->count[t>=split]++;
            a->off=a->n=0; a->state=1; p[i].events=POLLOUT;
            continue;
        invalid:
            if (!s->invalid++) fprintf(stderr,"invalid response %.200s\n",a->buf);
        bad:
            t=now();
            if (t>=end) goto done;
            if (err==ECONNREFUSED && !atomic_load(&online)) s->retry++;
            else s->fail[t>=split]++;
            close(fd); p[i].fd=-1; a->next=t+500000;
        }
    }
done:
    for (int i=0;i<N;i++) if (p[i].fd>=0) close(p[i].fd);
    return NULL;
}
int main(int argc,char **argv) {
    // Block the start signal before READY. exec keeps the PID stable for RSS.
    if (argc>=3 && !strcmp(argv[1],"wait")) {
        sigset_t ss,prev; int sig;
        sigemptyset(&ss); sigaddset(&ss,SIGUSR1);
        sigprocmask(SIG_BLOCK,&ss,&prev);
        printf("READY %d\n",getpid()); fflush(stdout);
        alarm(30);
        if (sigwait(&ss,&sig)) return 2;
        sigprocmask(SIG_SETMASK,&prev,NULL);
        execvp(argv[2],argv+2); perror("exec"); return 2;
    }
    if (argc!=3) {
        fprintf(stderr,"Use python3 run.py to start a local test.\n");
        return 2;
    }
    int port=atoi(argv[1]),pid=atoi(argv[2]);
    if (port<1 || port>65535 || pid<=1) return 2;
    // Both load and the gated server must be children of the Python runner.
    struct proc_bsdinfo gate;
    if (proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &gate, sizeof gate) != sizeof gate ||
        gate.pbi_ppid != (unsigned int)getppid() || strcmp(gate.pbi_comm, "load") != 0) {
        fprintf(stderr, "Expected a waiting sibling process created by run.py.\n");
        return 2;
    }
    signal(SIGPIPE,SIG_IGN);
    addr.sin_family=AF_INET; addr.sin_port=htons(port);
    addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    len=snprintf(req,sizeof req,
        "GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: keep-alive\r\n\r\n",port);
    pthread_t th[T];
    for (int i=0;i<T;i++)
        if (pthread_create(&th[i],NULL,worker,&stats[i])) return 2;
    while (atomic_load(&ready)<T) usleep(100);
    start=now();
    if (kill(pid,SIGUSR1)) { perror("kill"); return 2; }
    atomic_store(&go,1);
    // Sample only the service, starting at +1.1 s and ending at +10.9 s.
    U rss[50]={0};
    for (int i=0;i<50;i++) {
        U target=start+SEC+100000000ULL+i*200000000ULL,t;
        while ((t=now())<target) usleep((useconds_t)((target-t)/1000>200000?200000:(target-t)/1000));
        struct proc_taskinfo info;
        if (t<start+11*SEC && proc_pidinfo(pid,PROC_PIDTASKINFO,0,&info,sizeof info)==sizeof info)
            rss[i]=info.pti_resident_size;
    }
    Stats all={0};
    for (int i=0;i<T;i++) {
        pthread_join(th[i],NULL);
        Stats s=stats[i];
        if (s.first && (!all.first || s.first<all.first)) all.first=s.first;
        for (int j=0;j<2;j++) {
            all.count[j]+=s.count[j]; all.fail[j]+=s.fail[j];
        }
        all.retry+=s.retry; all.slots+=s.slots; all.invalid+=s.invalid;
    }
    printf("{\"start_ns\":%llu,\"first_ms\":%.3f,\"cold\":%llu,"
           "\"steady\":%llu,\"cold_fail\":%llu,\"steady_fail\":%llu,"
           "\"retries\":%llu,\"slots\":%llu,\"invalid\":%llu,\"rss\":[",
           start,all.first?(all.first-start)/1e6:-1.,all.count[0],all.count[1],
           all.fail[0],all.fail[1],all.retry,all.slots,all.invalid);
    for(int i=0;i<50;i++) printf("%s%llu",i?",":"",rss[i]);
    puts("]}");
    return !all.count[0] || !all.count[1] || all.slots!=64 || all.invalid;
}
