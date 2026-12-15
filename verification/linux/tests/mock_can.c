/* Link with the original gateway. No CAN, file, or network descriptor is opened.
 * The virtual descriptor serves text fixtures, one frame per standard input line.
 * Payload format: hex ID, decimal DLC, 16 hex digits (including padding).
 * All frames reach ingest(), even those a real socket filter would discard.
 */
#define _DEFAULT_SOURCE
#include <assert.h>
#include <errno.h>
#include <linux/can.h>
#include <linux/can/raw.h>
#include <net/if.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

enum { MOCK_FD = 30001, TEST_INDEX = 17 };
static int checked_filters, checked_bind;

int __wrap_socket(int domain, int type, int protocol)
{
    assert(domain == PF_CAN && type == SOCK_RAW && protocol == CAN_RAW);
    return MOCK_FD;
}

int __wrap_ioctl(int fd, unsigned long request, ...)
{
    va_list ap;
    va_start(ap, request);
    struct ifreq *ifr = va_arg(ap, struct ifreq *);
    va_end(ap);
    assert(fd == MOCK_FD && request == SIOCGIFINDEX);
    assert(!strcmp(ifr->ifr_name, "mock0"));
    ifr->ifr_ifindex = TEST_INDEX;
    return 0;
}

int __wrap_setsockopt(int fd, int level, int opt, const void *data, socklen_t size)
{
    const struct can_filter *filters = data;
    assert(fd == MOCK_FD && level == SOL_CAN_RAW && opt == CAN_RAW_FILTER);
    assert(size == 8 * sizeof(*filters));
    for (unsigned i = 0; i < 8; ++i) {
        assert(filters[i].can_id == 0x300u + i);
        assert(filters[i].can_mask == (CAN_SFF_MASK | CAN_EFF_FLAG | CAN_RTR_FLAG));
    }
    checked_filters = 1;
    return 0;
}

int __wrap_bind(int fd, const struct sockaddr *address, socklen_t len)
{
    struct sockaddr_can a;
    assert(fd == MOCK_FD && len == sizeof(a));
    memcpy(&a, address, sizeof(a));
    assert(a.can_family == AF_CAN && a.can_ifindex == TEST_INDEX && checked_filters);
    checked_bind = 1;
    return 0;
}

ssize_t __wrap_read(int fd, void *buf, size_t size)
{
    struct can_frame f = {0};
    unsigned id, dlc;
    char line[128], data[17];
    assert(fd == MOCK_FD && size == sizeof(f) && checked_bind);
    if (!fgets(line, sizeof(line), stdin)) {
        assert(feof(stdin));
        /* Make the original signal handler terminate the normal gateway loop. */
        raise(SIGTERM);
        errno = EINTR;
        return -1;
    }
    assert(sscanf(line, "%x %u %16s", &id, &dlc, data) == 3);
    assert(dlc <= 8 && strlen(data) == 16);
    f.can_id = id;
    f.len = dlc;
    for (unsigned int i = 0; i < 8; ++i)
        assert(sscanf(data + 2 * i, "%2hhx", &f.data[i]) == 1);
    memcpy(buf, &f, sizeof(f));
    return sizeof(f);
}

int __wrap_close(int fd)
{
    assert(fd == MOCK_FD && checked_bind && checked_filters);
    fputs("checked socket arguments, eight CAN filters and bind arguments\n", stderr);
    return 0;
}
