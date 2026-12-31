// Optional development input. A local proposer sees only the committed
// prefix. It supplies candidate IDs and parent indices, never output IDs.
#include <sys/socket.h>
#include <poll.h>
#include <errno.h>
namespace proposals {
static int sent;
static bool transfer(int fd, void *p, size_t n, bool send_data) {
    while (n) {
        if (Flag(cancelled).load(cuda::memory_order_relaxed))
            return false;
        pollfd event{fd, short(send_data ? POLLOUT : POLLIN), 0};
        int rc = poll(&event, 1, 100);
        if ((rc < 0 && errno == EINTR) || !rc)
            continue;
        if (rc < 0 || !(event.revents & event.events))
            return false;
        ssize_t count =
            send_data ? send(fd, p, n, MSG_NOSIGNAL | MSG_DONTWAIT) : recv(fd, p, n, MSG_DONTWAIT);
        if (count < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (count <= 0)
            return false;
        p = (char *)p + count;
        n -= count;
    }
    return true;
}
static bool receive(const Machine *m, const I *initial, I entry, const moving::Span &span) {
    constexpr int h[] = {XOS_PROPOSALS};
    if (entry != h[0])
        return true;
    if (h[1] >= m->ports || h[7] >= m->ports || span.n != 32 || span.p != m->bank[h[1]].ram ||
        span.q != m->bank[h[7]].ram)
        return false;
    auto ids = m->bank[h[1]].ram;
    memset(ids, 0, 32 * sizeof(I));
    const char *setting = getenv("XOS_PROPOSAL_FD");
    if (!setting)
        return true;
    char *end = nullptr;
    long fd = strtol(setting, &end, 10);
    int domain = 0;
    socklen_t size = sizeof(domain);
    if (*end || fd < 3 || fd > INT_MAX || getsockopt(fd, SOL_SOCKET, SO_DOMAIN, &domain, &size) ||
        domain != AF_UNIX)
        return false;
    if (h[2] >= m->registers || h[3] >= m->registers || h[5] >= m->ports)
        return false;
    int first = initial[h[2]], last = initial[h[3]];
    auto &bank = m->bank[h[5]];
    if (first <= sent || first >= h[8] || last < first + 3 || last >= h[8] || !bank.ram ||
        bank.size <= h[4] + unsigned(first))
        return false;
    int header[] = {sent, first, bank.ram[h[4] + first]};
    if (!transfer(fd, header, sizeof(header), true))
        return false;
    for (int j = 9; j < 14; ++j) {
        if (h[j] >= m->ports)
            return false;
        auto &tap = m->bank[h[j]];
        if (!tap.ram || tap.size < first * 6656ull ||
            !transfer(fd, tap.ram + sent * 6656, (first - sent) * 6656ull * sizeof(I), true))
            return false;
    }
    if (!transfer(fd, ids, 32 * sizeof(I), false))
        return false;
    sent = first;
    return true;
}
} // namespace proposals
