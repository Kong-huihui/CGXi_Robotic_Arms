// Humble Servo for a lockstep simulator only. One scene update per joint sample.
#include <moveit_servo/servo.h>
#include <moveit/planning_scene_monitor/planning_scene_monitor.h>
#include <rclcpp/rclcpp.hpp>
#include <std_srvs/srv/trigger.hpp>
#include <std_srvs/srv/set_bool.hpp>

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("servo_node");
  auto params = moveit_servo::ServoParameters::makeServoParameters(node);
  if (!params) return 2;
  auto scene = std::make_shared<planning_scene_monitor::PlanningSceneMonitor>(
      node, "robot_description", "cgxi_monitor");
  if (!scene->getRobotModel()) return 3;
  auto group = scene->getRobotModel()->getJointModelGroup(params->move_group_name);
  if (!group || !group->getSolverInstance() || !group->getSolverInstance()->supportsGroup(group))
    return 4;
  RCLCPP_INFO(node->get_logger(), "IK group %s, tip %s", group->getName().c_str(),
              group->getSolverInstance()->getTipFrame().c_str());
  scene->startStateMonitor(params->joint_topic);
  scene->setStateUpdateFrequency(0.0);
  scene->getStateMonitor()->enableCopyDynamics(true);
  scene->startSceneMonitor(params->monitored_planning_scene_topic);
  scene->providePlanningSceneService();
  moveit_servo::Servo servo(node, params, scene);
  using Start = std_srvs::srv::Trigger;
  auto service = node->create_service<Start>("~/start_servo",
      [&servo](const std::shared_ptr<Start::Request>, std::shared_ptr<Start::Response> result) {
        servo.start();
        result->success = true;
      });
  using Pause = std_srvs::srv::SetBool;
  auto pause = node->create_service<Pause>("~/pause",
      [&servo](const std::shared_ptr<Pause::Request> req, std::shared_ptr<Pause::Response> result) {
        servo.setPaused(req->data);
        result->success = true;
      });
  rclcpp::spin(node);
  rclcpp::shutdown();
}
