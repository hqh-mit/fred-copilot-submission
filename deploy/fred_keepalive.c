/* Makes the pooled model notice a Pi that vanished without hanging up.
 *
 * dllama opens its connections between the Pis without "keepalive" (the operating system checking that a quiet
 * connection still has someone at the other end). When the root Pi lost power or rebooted, the workers waited on the
 * dead connection all night (8 Dec 2026). This library is loaded next to the unchanged dllama program (LD_PRELOAD)
 * and turns keepalive on for every TCP connection it accepts or opens. A dead one then fails its read, and dllama
 * already resets itself when a read fails.
 *
 * First check after 30 s of silence, then every 10 s; given up after 6 unanswered (about 90 s). A rebooted Pi answers
 * the first check with a reset, so that case is noticed sooner. A Pi that is only busy computing still answers: its
 * operating system replies, not the model program.
 *
 * Build on a Pi:  gcc -O2 -Wall -Wextra -shared -fPIC -o fred-keepalive.so fred_keepalive.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>

static void keep_alive(int fd) {
    int saved = errno; /* the caller reads errno after accept/connect */
    int type = 0, domain = 0;
    socklen_t len = sizeof(type);
    if (getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &len) == 0 && type == SOCK_STREAM) {
        len = sizeof(domain);
        if (getsockopt(fd, SOL_SOCKET, SO_DOMAIN, &domain, &len) == 0 && (domain == AF_INET || domain == AF_INET6)) {
            int on = 1, idle = 30, every = 10, tries = 6;
            setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof(on));
            setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof(idle));
            setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &every, sizeof(every));
            setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &tries, sizeof(tries));
        }
    }
    errno = saved;
}

int accept(int server, struct sockaddr *addr, socklen_t *len) {
    static int (*real)(int, struct sockaddr *, socklen_t *);
    if (!real) real = (int (*)(int, struct sockaddr *, socklen_t *))dlsym(RTLD_NEXT, "accept");
    int fd = real(server, addr, len);
    if (fd >= 0) keep_alive(fd);
    return fd;
}

int accept4(int server, struct sockaddr *addr, socklen_t *len, int flags) {
    static int (*real)(int, struct sockaddr *, socklen_t *, int);
    if (!real) real = (int (*)(int, struct sockaddr *, socklen_t *, int))dlsym(RTLD_NEXT, "accept4");
    int fd = real(server, addr, len, flags);
    if (fd >= 0) keep_alive(fd);
    return fd;
}

int connect(int fd, const struct sockaddr *addr, socklen_t len) {
    static int (*real)(int, const struct sockaddr *, socklen_t);
    if (!real) real = (int (*)(int, const struct sockaddr *, socklen_t))dlsym(RTLD_NEXT, "connect");
    keep_alive(fd);
    return real(fd, addr, len);
}
