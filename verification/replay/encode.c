/* Standalone offline experiment. This packet layout is not the project's bus protocol. */
#include <stdint.h>
#include <stdio.h>
#include "bms_sensor_sim.h"
#include "bms_filter.h"

_Static_assert(BMS_CELL_COUNT == 12 && BMS_NTC_COUNT == 4 && BMS_SAMPLE_PERIOD_MS == 10,
               "The wire layout assumes 17 inputs at 100 Hz.");

static void put16(uint8_t *out, uint16_t value) {
    out[0] = (uint8_t)value;
    out[1] = (uint8_t)(value >> 8);
}

/* CRC-16/IBM-3740 (CCITT-FALSE): init FFFF, poly 1021, no reflection or xorout. */
static uint16_t crc16(const uint8_t *p, unsigned n) {
    uint16_t crc = 0xffffU;
    for (unsigned i = 0; i < n; ++i) {
        crc ^= (uint16_t)p[i] << 8;
        for (unsigned j = 0; j < 8; ++j)
            crc = (uint16_t)((crc << 1) ^ ((crc & 0x8000U) ? 0x1021U : 0U));
    }
    return crc;
}

static void encode(uint8_t payload[40], const BmsSample *s) {
    const uint32_t sequence = s->sequence;
    put16(payload, (uint16_t)sequence);
    put16(payload+2, (uint16_t)(sequence >> 16));
    for (int i = 0; i < 12; ++i) put16(payload+4+2*i, s->cell_mv[i]);
    put16(payload+28, (uint16_t)s->pack_current_ca);
    for (int i = 0; i < 4; ++i) put16(payload+30+2*i, (uint16_t)s->ntc_dc[i]);
    put16(payload+38, crc16(payload, 38));
}

int main(int argc, char **argv) {
    if (argc != 3) return 1;
    if (crc16((const uint8_t *)"123456789", 9) != 0x29B1U) return 2;
    FILE *log = fopen(argv[1], "wb");
    if (!log) return 3;
    FILE *ref = fopen(argv[2], "wb");
    if (!ref) { fclose(log); return 4; }
    BmsSample raw, filtered;
    BmsFilter filter;
    BmsFilter_Init(&filter);
    BmsSensorSim_Init();
    for (unsigned i = 0; i < 60000U; ++i) {
        BmsSensorSim_Read(i * BMS_SAMPLE_PERIOD_MS, &raw);
        BmsFilter_Apply(&filter, &raw, &filtered);
        /* Independent values before packing, for the Python check. */
        const unsigned t = filtered.timestamp_ms;
        fprintf(ref,"%u,%u",t,(unsigned)filtered.sequence);
        for (int c = 0; c < 12; ++c) fprintf(ref,",%u",(unsigned)filtered.cell_mv[c]);
        fprintf(ref,",%d",filtered.pack_current_ca);
        for (int c = 0; c < 4; ++c) fprintf(ref,",%d",filtered.ntc_dc[c]);
        fputc('\n',ref);
        uint8_t payload[40];
        encode(payload,&filtered);
        for (unsigned frame = 0; frame < 5; ++frame) {
            fprintf(log,"(%u.%06u) vcan0 %03X#",t/1000U,(t%1000U)*1000U,0x500U+frame);
            for (int j = 0; j < 8; ++j) fprintf(log,"%02X",(unsigned)payload[8*frame+j]);
            fputc('\n',log);
        }
    }
    int err = ferror(log) || ferror(ref);
    if (fclose(log) != 0 || fclose(ref) != 0 || err) return 5;
    return 0;
}
