// Compile without the SDK binary. Match every field in the ctypes structures.
#include <cstddef>
#include <iostream>
#include "cgx_driver/robotapi.h"
#define MATCH(T, field) std::cout << #T " " #field " " << offsetof(T, field) << "\n"
int main() {
    static_assert(jointCoordinate == 1 && pointTransStop == 0 && MovetriggerbyOnlyRpc == 1);
    static_assert(baseCoordinate == 0 && poseTranMoveToTargetPose == 0);
    static_assert(sizeof(SafetyLimitsValues) == 10 * sizeof(double));
    static_assert(offsetof(SafetyLimitsValues, maxElbowSpeed) == 2 * sizeof(double));
    static_assert(DecStop == 0 && ProgramStop == 103 && Jog == 100 && FALSE == 0);
    static_assert(sizeof(BOOL) == 4 && sizeof(RobotHandle) == 4 && ROB_AXIS_NUM == 6);
    static_assert(sizeof(ModbusMasterConfig) == 9 * sizeof(int));
    static_assert(sizeof(SysVersion) == 11 * sizeof(Version));
    static_assert(Start == 0 && Stop == 1);
    static_assert(rs485_tool_CommSettings == 0 && rs485_1_CommSettings == 1 && rs485_2_CommSettings == 2);
    static_assert(BaudRate115200 == 10 && Modbus_RTU == 1 && no == 0);
    static_assert(ReadInt16 == 2 && WriteInt16 == 3 && sizeof(ModbusAddrMap) == 5 * sizeof(int));
    std::cout << "SerialCommSettings size " << sizeof(SerialCommSettings) << "\n";
    MATCH(SerialCommSettings, baudRate);
    MATCH(SerialCommSettings, parity);
    MATCH(SerialCommSettings, dataBits);
    MATCH(SerialCommSettings, stopBits);
    MATCH(SerialCommSettings, retryNumber);
    MATCH(SerialCommSettings, timeout);
    MATCH(SerialCommSettings, serialCommType);
    MATCH(SerialCommSettings, modbusSlaveNo);
    static_assert(offsetof(ModbusMasterConfig, modbusMasterOperate) == 7 * sizeof(int));
    std::cout << "PathPoint size " << sizeof(PathPoint) << "\n";
    MATCH(PathPoint, pose);
    MATCH(PathPoint, jointpos);
    std::cout << "PathPara size " << sizeof(PathPara) << "\n";
    MATCH(PathPara, index);
    MATCH(PathPara, moveType);
    std::cout << "PathData size " << sizeof(PathData) << "\n";
    MATCH(PathData, pathPoints);
    MATCH(PathData, pathPointsNum);
    MATCH(PathData, moveTime);
    std::cout << "PathDownloadData size " << sizeof(PathDownloadData) << "\n";
    MATCH(PathDownloadData, pathData);
    MATCH(PathDownloadData, pathPara);
    std::cout << "PathRunMsg size " << sizeof(PathRunMsg) << "\n";
    MATCH(PathRunMsg, pathrunstatus);
    MATCH(PathRunMsg, pointIndex);
    std::cout << "PointControlPara size " << sizeof(PointControlPara) << "\n";
    MATCH(PointControlPara, pose);
    MATCH(PointControlPara, jointpos);
    MATCH(PointControlPara, tcpOffset);
    MATCH(PointControlPara, tcpID);
    MATCH(PointControlPara, coordinateType);
    MATCH(PointControlPara, coordinatePose);
    MATCH(PointControlPara, speed);
    MATCH(PointControlPara, acc);
    MATCH(PointControlPara, jerk);
    MATCH(PointControlPara, pointTransType);
    MATCH(PointControlPara, pointTransRadius);
    MATCH(PointControlPara, poseTranType);
    MATCH(PointControlPara, motiontriggerMode);
    std::cout << "RobotStateData size " << sizeof(RobotStateData) << "\n";
    MATCH(RobotStateData, tcpActualPose);
    MATCH(RobotStateData, jointActualPos);
    MATCH(RobotStateData, robotMode);
    MATCH(RobotStateData, robotMoveStatus);
    MATCH(RobotStateData, robotSpeedPercent);
    MATCH(RobotStateData, configurableDigitalOutput);
}
