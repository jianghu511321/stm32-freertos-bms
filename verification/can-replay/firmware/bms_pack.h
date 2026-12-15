#ifndef BMS_PACK_H
#define BMS_PACK_H

#include <stdint.h>

enum {
    BMS_ID_CELLS_1_4  = 0x501,
    BMS_ID_CELLS_5_8  = 0x502,
    BMS_ID_CELLS_9_12 = 0x503,
    BMS_ID_NTC        = 0x504,
    BMS_ID_CURRENT    = 0x505
};

/*
 * Every 10 ms, pack one synchronized snapshot. Start seq at zero and
 * increment it once per snapshot, modulo 2^32. Send payloads[i] as one
 * standard CAN data frame (ID BMS_ID_CELLS_1_4 + i, DLC 8), in order
 * for i = 0..4. The caller handles transport and buffer lifetime.
 *
 * Inputs are already quantized in millivolts, tenths of a degree Celsius
 * and tenths of an ampere. All fields are little-endian.
 */
void bms_pack(const uint16_t cells_mv[12], const int16_t ntc_dC[4],
              int16_t current_dA, uint32_t seq, uint8_t payloads[5][8]);

#endif
