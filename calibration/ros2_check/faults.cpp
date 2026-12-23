// Offline call recorder. All controller I/O is defined here, with no vendor library.
#include <atomic>
#include <chrono>
#include <cassert>
#include <cmath>
#include <cstring>
#include <iostream>
#include <memory>
#include <string>
#include <vector>
#include "cgx_driver/robotapi.h"
#define RCLCPP_INFO(...)
#define RCLCPP_ERROR(...)

namespace trajectory_msgs::msg {
struct JointTrajectoryPoint {
    std::vector<double> positions, velocities, accelerations;
};
}
namespace control_msgs::action {
struct FollowJointTrajectory {
    struct Goal {
        struct { std::vector<trajectory_msgs::msg::JointTrajectoryPoint> points; } trajectory;
    };
    struct Result {
        enum { SUCCESSFUL=0, INVALID_GOAL=-1 };
        int error_code = 0;
        std::string error_string;
    };
};
}

struct Log {
    int starts = 0, points = 0, stops = 0, path_reads = 0, motion_reads = 0;
    std::string scenario, outcome;
} trace;

#ifdef FORCE_REPLAY
// Read a prerecorded sample at each simulated download boundary. There is
// no SDK, no robot and no real-time scheduling in this test.
using Clock = std::chrono::steady_clock;
struct Replay {
    double baseline[3], threshold;
    int count = 0, cancel_at = 0;
    bool latched = false;
    Clock::time_point received;
    std::string cause;
    long long local_ns = -1;

    void sample() {
        assert(!latched);
        int valid;
        double fx, fy, fz;
        const bool present = bool(std::cin >> valid >> fx >> fy >> fz);
        received = Clock::now();
        if (!present || !valid) cause="feedback_invalid";
        else if (std::hypot(fx-baseline[0], fy-baseline[1], fz-baseline[2]) > threshold)
            cause="force_change";
        if (!cause.empty()) {
            latched=true;
            cancel_at=trace.points;
        }
    }
} replay;
#endif

namespace rclcpp_action {
template<class T> struct ServerGoalHandle {
    typename T::Goal goal;
    using Result = std::shared_ptr<typename T::Result>;
    const auto* get_goal() { return &goal; }
    bool is_canceling() {
#ifdef FORCE_REPLAY
        return replay.latched;
#else
        return trace.scenario=="pre_cancel" ||
            ((trace.scenario=="cancel" || trace.scenario=="cancel_stop_timeout") && trace.points>=2);
#endif
    }
    void end(const char* outcome) { assert(trace.outcome.empty()); trace.outcome=outcome; }
    void abort(Result r) { assert(r->error_code!=0); end("abort"); }
    void canceled(Result) { end("canceled"); }
    void succeed(Result r) { assert(r->error_code==0); end("success"); }
};
}

CRresult cr_path_action(RobotHandle, int, int command) {
    assert(trace.outcome.empty());
    if (command==0) {
#ifdef FORCE_REPLAY
        if (replay.latched)
            replay.local_ns=std::chrono::duration_cast<std::chrono::nanoseconds>(
                Clock::now()-replay.received).count();
#endif
        ++trace.stops;
        return trace.scenario=="stop_timeout" || trace.scenario=="cancel_stop_timeout"
            ? operate_timeout : sucess;
    }
    ++trace.starts;
    return trace.scenario=="start_timeout" ? operate_timeout : sucess;
}
CRresult cr_path_download(RobotHandle, PathDownloadData) {
    assert(trace.starts==1 && trace.stops==0 && trace.outcome.empty());
    ++trace.points;
#ifdef FORCE_REPLAY
    replay.sample();
#endif
    return trace.scenario=="send_timeout" && trace.points==2 ? operate_timeout : sucess;
}
CRresult cr_path_currentRunStatus_get(RobotHandle, PathRunMsg* state) {
    assert(trace.stops==1 && trace.outcome.empty());
    ++trace.path_reads;
    state->pathrunstatus=trace.scenario=="path_running" ? 1 : 0;
    return trace.scenario=="path_timeout" ? operate_timeout : sucess;
}
CRresult cr_get_robotMoveStatus(RobotHandle, BOOL* moving) {
    assert(trace.stops==1 && trace.outcome.empty());
    ++trace.motion_reads;
    *moving=trace.scenario=="moving";
    return trace.scenario=="motion_timeout" ? operate_timeout : sucess;
}

struct MockController {
    RobotHandle robotHandle = -1;
    std::atomic<bool> reduced_mode_active_{false};
    #include "execute.inc"
};

int main() {
    using Action = control_msgs::action::FollowJointTrajectory;
#ifdef FORCE_REPLAY
    if (!(std::cin >> trace.scenario >> replay.count >> replay.threshold
                   >> replay.baseline[0] >> replay.baseline[1] >> replay.baseline[2])
        || replay.count<6 || replay.count>1200 || replay.count%6!=0) return 2;
    auto handle=std::make_shared<rclcpp_action::ServerGoalHandle<Action>>();
    handle->goal.trajectory.points.resize(replay.count/6+1);
    for (auto& p:handle->goal.trajectory.points) {
        p.positions.resize(6); p.velocities.resize(6); p.accelerations.resize(6);
    }
    MockController c;
    c.execute(handle);
    assert(trace.stops==1);
    if (replay.latched) {
        assert(trace.points==replay.cancel_at && replay.local_ns>=0);
        assert(trace.outcome==(trace.scenario=="normal" ? "canceled" : "abort"));
    } else {
        assert(trace.outcome=="success" && trace.points==replay.count);
    }
    std::cout << (replay.latched ? replay.cause : "quiet") << " " << trace.points
              << " " << trace.stops << " " << trace.outcome << " " << replay.local_ns << "\n";
#else
    for (auto name: {"normal","pre_cancel","cancel","send_timeout","start_timeout",
                     "stop_timeout","cancel_stop_timeout","path_running","path_timeout",
                     "moving","motion_timeout"}) {
        trace=Log{};
        trace.scenario=name;
        auto handle = std::make_shared<rclcpp_action::ServerGoalHandle<Action>>();
        // Two synthetic stationary points. No real trajectory or controller address.
        handle->goal.trajectory.points.resize(2);
        for (auto& p:handle->goal.trajectory.points) {
            p.positions.resize(6); p.velocities.resize(6); p.accelerations.resize(6);
        }
        MockController c;
        c.execute(handle);
        const auto& s=trace.scenario;
        const bool mid_cancel=s=="cancel" || s=="cancel_stop_timeout";
        const bool pre=s=="pre_cancel", fails=s=="send_timeout", timeout=s=="start_timeout";
#ifdef REVIEW
        assert(trace.starts==!pre && trace.stops==!pre);
        assert(trace.points==((pre || timeout) ? 0 : (mid_cancel || fails) ? 2 : 6));
        assert(trace.outcome==(s=="normal" ? "success" : (pre || s=="cancel") ? "canceled" : "abort"));
        if (trace.stops && trace.outcome!="abort") {
            assert(trace.motion_reads==1 && trace.path_reads==1);
        }
#else
        assert(trace.starts==1 && trace.stops==!(mid_cancel || pre || fails || timeout));
        assert(trace.points==(timeout ? 0 : pre ? 1 : (mid_cancel || fails) ? 2 : 6));
        assert(trace.outcome==((pre || mid_cancel) ? "canceled" : (fails || timeout) ? "abort" : "success"));
#endif
        std::cout << s << "," << trace.starts << "," << trace.points << "," << trace.stops
                  << "," << trace.path_reads << "," << trace.motion_reads << "," << trace.outcome << "\n";
    }
#endif
}
