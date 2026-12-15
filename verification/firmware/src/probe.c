/* Host-only caller. All filtering, fault logic and simulator output come from
   the original firmware/App/Src sources, not a floating-point proxy. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "bms_filter.h"
#include "bms_sensor_sim.h"
#include "bms_protection.h"

_Static_assert(BMS_CELL_COUNT == 12 && BMS_NTC_COUNT == 4, "unexpected channel map");
_Static_assert(BMS_SAMPLE_PERIOD_MS == 10, "test fixture requires 100 Hz");

static int simulator(void) {
    BmsFilter f;
    BmsSample x, y;
    BmsProtection bypass, actual;
    BmsFilter_Init(&f);
    BmsSensorSim_Init();
    BmsProtection_Init(&bypass);
    BmsProtection_Init(&actual);
    puts("time_ms,cell5_raw_mv,cell5_filtered_mv,ntc2_raw_dc,ntc2_filtered_dc,raw_flags,filtered_flags");
    for (uint32_t t = 0; t < 2U*BMS_SIM_FAULT_CYCLE_MS; t += BMS_SAMPLE_PERIOD_MS) {
        BmsSensorSim_Read(t, &x);
        BmsFilter_Apply(&f, &x, &y);
        const unsigned raw_flags = BmsProtection_Evaluate(&bypass, &x);
        const unsigned flags = BmsProtection_Evaluate(&actual, &y);
        printf("%u,%u,%u,%d,%d,%u,%u\n", (unsigned)t,
               (unsigned)x.cell_mv[4], (unsigned)y.cell_mv[4],
               x.ntc_dc[1],y.ntc_dc[1],raw_flags,flags);
    }
    return ferror(stdout) ? 1 : 0;
}

/* Input rows are tick index, 12 cell mV, pack cA, four NTC dC.
   Tick zero initializes a new independent trace. */
static int stream(void) {
    unsigned tick, k = 0, next = 0;
    BmsFilter f;
    BmsSample x = {0}, y;
    int v, rc;
    while ((rc=scanf("%u",&tick)) == 1) {
        if (!tick) {
            BmsFilter_Init(&f);
            next = 0;
        } else if (!k || tick != next) return 2;
        next = tick+1;
        x.timestamp_ms = tick*BMS_SAMPLE_PERIOD_MS;
        x.sequence = (uint16_t)tick;
        for (unsigned i=0; i<BMS_CELL_COUNT; i++) {
            if (scanf("%d",&v)!=1 || v<0 || v>UINT16_MAX) return 3;
            x.cell_mv[i]=(uint16_t)v;
        }
        if (scanf("%d",&v)!=1 || v<INT16_MIN || v>INT16_MAX) return 4;
        x.pack_current_ca=(int16_t)v;
        for (unsigned i=0; i<BMS_NTC_COUNT; i++) {
            if (scanf("%d",&v)!=1 || v<INT16_MIN || v>INT16_MAX) return 5;
            x.ntc_dc[i]=(int16_t)v;
        }
        BmsFilter_Apply(&f,&x,&y);
        if (x.sequence!=y.sequence || x.timestamp_ms!=y.timestamp_ms) return 6;
        for (unsigned i=0;i<BMS_CELL_COUNT;i++) printf("%u ", (unsigned)y.cell_mv[i]);
        printf("%d", y.pack_current_ca);
        for (unsigned i=0;i<BMS_NTC_COUNT;i++) printf(" %d",y.ntc_dc[i]);
        putchar('\n');
        k++;
    }
    return rc==EOF && !ferror(stdin) && !ferror(stdout) && k ? 0 : 7;
}
int main(int argc, char **argv) {
    if (argc==2 && !strcmp(argv[1],"simulator")) return simulator();
    if (argc==2 && !strcmp(argv[1],"stream")) return stream();
    return 1;
}
