#ifndef DRV_IF_H
#define DRV_IF_H

#include <stdint.h>

int ctrl_setFreq(int64_t freq_tx, int64_t freq_rx);
int ctrl_setAttTx(int32_t *att, int mask);
int ctrl_setAttRx(int32_t *att, int mask);
int ctrl_getAttTx(int32_t *att);
int ctrl_getAttRx(int32_t *att);
int ctrl_update();
int ctrl_getTemp(int32_t *temp_p);










#endif // DRV_IF_H