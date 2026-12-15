/* Single-thread harness for the original receive, frames_show and stats_show
 * functions. run.py extracts those functions verbatim from linux/kernel/bms_can_monitor.c.
 * Timestamps are synthetic markers for ordering checks, never measurements.
 */
#include <errno.h>
#include <inttypes.h>
#include <linux/can.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint64_t u64;
typedef long long atomic64_t;
struct sk_buff { const void *data; unsigned int len; };
struct seq_file { FILE *stream; };
static u64 synthetic_timestamp;
static u64 ktime_get_ns(void) { return synthetic_timestamp; }
#define can_is_can_skb(skb) ((skb)->len == CAN_MTU)
#define DEFINE_SPINLOCK(x) int x
#define spin_lock_irqsave(lock, flags) do { (void)(lock); (flags) = 0; } while (0)
#define spin_unlock_irqrestore(lock, flags) do { (void)(lock); (void)(flags); } while (0)
#define atomic64_inc(x) (++*(x))
#define atomic64_read(x) (*(x))
#define kcalloc(n, sz, flags) calloc(n, sz)
#define kfree(p) free(p)
#define DEFINE_SHOW_ATTRIBUTE(name)
#define seq_printf(m, ...) fprintf((m)->stream, __VA_ARGS__)
#define seq_putc(m, c) fputc(c, (m)->stream)
#include "ring_core.inc"

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    (void)debugfs_root;
    unsigned n = (unsigned)strtoul(argv[1], NULL, 10);
    for (unsigned i = 0; i < n; ++i) {
        struct can_frame f = { .can_id = 0x300u + (i % 8), .len = 8 };
        for (unsigned j = 0; j < 8; ++j)
            f.data[j] = (u8)(((u64)i) >> (8 * j));
        struct sk_buff skb = { .data = &f, .len = CAN_MTU };
        synthetic_timestamp = 1000000000ULL + (u64)i * 1000;
        bms_can_receive(&skb, NULL);
    }
    struct seq_file stats = { stderr }, frames = { stdout };
    if (stats_show(&stats, NULL) || frames_show(&frames, NULL)) return 3;
    return 0;
}
