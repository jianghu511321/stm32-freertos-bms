/* Exercise the unmodified firmware application logic, with an explicit logical
 * clock and no scheduler. stdout is transport input. argv[1] is pre-encode truth. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "bms_sensor_sim.h"
#include "bms_filter.h"
#include "bms_protection.h"
#include "bms_can_protocol.h"

_Static_assert(BMS_CAN_FRAME_COUNT == 8 && BMS_SAMPLE_PERIOD_MS == 10,
               "Unexpected sampling or protocol change");
int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *expected = fopen(argv[1], "w");
    if (!expected) return 3;
    BmsFilter filter;
    BmsProtection protection;
    BmsSensorSim_Init();
    BmsFilter_Init(&filter);
    BmsProtection_Init(&protection);
    fprintf(expected, "seq,ms");
    for (unsigned j = 1; j <= BMS_CELL_COUNT; ++j) fprintf(expected, ",c%u_mv", j);
    fprintf(expected, ",current_ca,t1_dc,t2_dc,t3_dc,t4_dc,faults\n");
    for (uint32_t i = 0; i < 37500; ++i) {
        BmsSample raw, filtered;
        BmsSnapshot snapshot;
        BmsCanFrame frames[BMS_CAN_FRAME_COUNT];
        BmsSensorSim_Read(i * BMS_SAMPLE_PERIOD_MS, &raw);
        BmsFilter_Apply(&filter, &raw, &filtered);
        uint16_t flags = BmsProtection_Evaluate(&protection, &filtered);
        BmsSnapshot_Build(&filtered, flags, &snapshot);
        fprintf(expected, "%u,%u", (unsigned)filtered.sequence, (unsigned)filtered.timestamp_ms);
        for (unsigned j = 0; j < BMS_CELL_COUNT; ++j)
            fprintf(expected, ",%u", (unsigned)filtered.cell_mv[j]);
        fprintf(expected, ",%d", (int)filtered.pack_current_ca);
        for (unsigned j = 0; j < BMS_NTC_COUNT; ++j)
            fprintf(expected, ",%d", (int)filtered.ntc_dc[j]);
        fprintf(expected, ",%u\n", (unsigned)flags);
        size_t count = BmsCan_EncodeSnapshot(&snapshot, 0, frames);
        assert(count == 8);
        for (unsigned j = 0; j < count; ++j) {
            const BmsCanFrame *f = &frames[j];
            assert(f->dlc == 8 && f->id == 0x300u + j);
            printf("%03X %u ", (unsigned)f->id, (unsigned)f->dlc);
            for (unsigned b = 0; b < 8; ++b) printf("%02X", (unsigned)f->data[b]);
            putchar('\n');
        }
    }
    int failed = ferror(expected) || ferror(stdout);
    if (fclose(expected) || fflush(stdout)) failed = 1;
    return failed;
}
