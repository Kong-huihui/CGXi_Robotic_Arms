
#ifndef DPDKRF_H
#define DPDKRF_H
#include <stdint.h>
#include <unistd.h>
#include <semaphore.h>

#define SAMPLE_PER_PACKAGE 2048

/**
 * init dpdk parameter, start dpdk thread.
 * @param tx_buff
 * 	二维指针，指向4个天线的发射数据buffer。每个buffer应可存储FRAME_SAMPLE_NUM个数据
 * @param rx_buff
 * 	二维指针，指向4个天线的接收数据buffer。
 * @param dpdkLoopCoreId
 *   core ID at which dpdk thread run.
 * @param startDelay_us
 *   dpdk thread start delay, unit is us.
 * @return
 *   -
 */
void Dpdk_device_init(int32_t **tx_buff, int32_t **rx_buff, int bufPackNum, int dpdkLoopCoreId, int startDelay);
/**
 * 驱动回调函数，在接收到整slot的数据后，驱动调用这个函数.函数内容可由用户改写。
 * @param rxSlotIdx
 * 	当前slot号，由驱动传入
 * @param logBuf
 * 	驱动log，用于显示驱动运行信息。
 * @return
 *   - 0
 */
int dpdk_callBack_slot_notify(uint64_t rxSeqN, int *logBuf);

/********************************
 * 用户线程调用，与dpdk_callBack_slot_notify相对应
 */
uint64_t usr_get_slot_number();

/**
 * 驱动回调函数，判断是否有控制帧需要发送。
 * 此函数调用非常频繁，函数内不能做过多处理
 * @param rxSeqN
 * 	当前接收到的包序号，可用于计算slot号和frame号，帮助判断逻辑
 * @return
 *  - 若不需要发射控制帧，返回NULL
 * 	- 若需要发射控制帧，则返回控制帧数据地址
 */
void *dpdk_callback_check_ctrl(uint64_t rxSeqN);

/**
 * 驱动回调函数，在接收到控制帧后，调用此函数处理控制帧数据。
 * @param pData
 * 	接收到的数据buffer，只读
 * @return
 *   - 0
 */
void dpdk_callback_update_ctrl_by_hw(void *pData);

#endif // DPDKRF_H