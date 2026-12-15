#include "bms_pack.h"

static void put_le16(uint8_t *dst, uint16_t value)
{
    dst[0] = (uint8_t)value;
    dst[1] = (uint8_t)(value >> 8);
}

/* CRC-16/CCITT-FALSE, non-reflected, initial 0xffff, final XOR 0. */
static uint16_t crc_byte(uint16_t crc, uint8_t byte)
{
    crc ^= (uint16_t)((uint16_t)byte << 8);
    for (unsigned bit = 0; bit < 8; ++bit) {
        const unsigned poly = (crc & 0x8000u) ? 0x1021u : 0u;
        crc = (uint16_t)(((unsigned)crc << 1) ^ poly);
    }
    return crc;
}

void bms_pack(const uint16_t cells_mv[12], const int16_t ntc_dC[4],
              int16_t current_dA, uint32_t seq, uint8_t payloads[5][8])
{
    for (unsigned i = 0; i < 12; ++i)
        put_le16(&payloads[i / 4][2 * (i % 4)], cells_mv[i]);
    for (unsigned i = 0; i < 4; ++i)
        put_le16(&payloads[3][2 * i], (uint16_t)ntc_dC[i]);
    put_le16(&payloads[4][0], (uint16_t)current_dA);
    put_le16(&payloads[4][2], (uint16_t)seq);
    put_le16(&payloads[4][4], (uint16_t)(seq >> 16));

    /* Cover the first 38 payload bytes in transmission order, excluding IDs. */
    uint16_t crc = 0xffffu;
    for (unsigned i = 0; i < 38; ++i)
        crc = crc_byte(crc, payloads[i / 8][i % 8]);
    put_le16(&payloads[4][6], crc);
}
