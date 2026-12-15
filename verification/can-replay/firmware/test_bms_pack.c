#include "bms_pack.h"

#include <stdio.h>
#include <string.h>

/* Reference vectors were generated independently with Python struct.pack
 * using "<12H5hI" and binascii.crc_hqx(data, 0xffff). */
static int check_sample(void)
{
    uint16_t cells[12];
    const int16_t ntc[4] = {-400, -1, 253, 600};
    const uint8_t expected[5][8] = {
        {0x10, 0x0e, 0x11, 0x0e, 0x12, 0x0e, 0x13, 0x0e},
        {0x14, 0x0e, 0x15, 0x0e, 0x16, 0x0e, 0x17, 0x0e},
        {0x18, 0x0e, 0x19, 0x0e, 0x1a, 0x0e, 0x1b, 0x0e},
        {0x70, 0xfe, 0xff, 0xff, 0xfd, 0x00, 0x58, 0x02},
        {0x2e, 0xfb, 0x78, 0x56, 0x34, 0x12, 0x12, 0x10}
    };
    uint8_t out[5][8];
    for (unsigned i = 0; i < 12; ++i)
        cells[i] = (uint16_t)(3600 + i);
    bms_pack(cells, ntc, -1234, 0x12345678u, out);
    return memcmp(out, expected, sizeof out) == 0;
}

static int check_limits(void)
{
    uint16_t cells[12];
    const int16_t ntc[4] = {INT16_MIN, 0, 1, INT16_MAX};
    const uint8_t expected[5][8] = {
        {0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff},
        {0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff},
        {0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff},
        {0x00, 0x80, 0x00, 0x00, 0x01, 0x00, 0xff, 0x7f},
        {0x00, 0x80, 0xff, 0xff, 0xff, 0xff, 0x4f, 0x3d}
    };
    uint8_t out[5][8];
    for (unsigned i = 0; i < 12; ++i)
        cells[i] = UINT16_MAX;
    bms_pack(cells, ntc, INT16_MIN, UINT32_MAX, out);
    return memcmp(out, expected, sizeof out) == 0;
}

static int check_zero(void)
{
    const uint16_t cells[12] = {0};
    const int16_t ntc[4] = {0};
    const uint8_t expected[5][8] = {[4] = {[6] = 0x5f, [7] = 0x4e}};
    uint8_t out[5][8];
    memset(out, 0xa5, sizeof out);
    bms_pack(cells, ntc, 0, 0, out);
    return memcmp(out, expected, sizeof out) == 0;
}

int main(void)
{
    if (!check_sample() || !check_limits() || !check_zero()) {
        fputs("bms_pack failed a reference vector\n", stderr);
        return 1;
    }
    puts("bms_pack passed 3 reference vectors");
    return 0;
}
