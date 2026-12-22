#ifndef VENDOR_RF_UE_DELAY_H
#define VENDOR_RF_UE_DELAY_H

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* UE only. Leave writer addressing unchanged: the packet reader adds delay. */
static inline int vendor_rf_ue_loop_delay(int original, int data_rate, int attl)
{
    const char *value = getenv("DPDKRF_UE_LOOP_DELAY");
    if (!value || !*value)
        return original;
    if (data_rate != 1 || attl != 0 ||
        (strcmp(value, "1460") && strcmp(value, "1473"))) {
        fprintf(stderr, "DPDKRF_UE_LOOP_DELAY requires dataRate=1, attl=0, value=1460 or 1473\n");
        abort();
    }
    const int selected = !strcmp(value, "1460") ? 1460 : 1473;
    fprintf(stderr, "DPDKRF_UE_LOOP_DELAY effective_samples=%d original_samples=%d\n",
            selected, original);
    return selected;
}

#endif
