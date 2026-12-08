import type { URDFRobot } from "urdf-loader";
import type { RobotProfile } from "./robot-config";

export function initializeRobot(model: URDFRobot, profile: RobotProfile) {
  for (const { name, min, max, home } of profile.joints) {
    const joint = model.joints[name];
    if (!joint || joint.jointType !== "revolute" || joint.limit.lower !== min || joint.limit.upper !== max) {
      throw new Error(`${profile.urdfUrl} (${name} does not match the configured joint)`);
    }
    if (!Number.isFinite(joint.axis.lengthSq()) || joint.axis.lengthSq() === 0 || !Number.isFinite(home) || home < min || home > max) {
      throw new Error(`${profile.urdfUrl} (${name} has an invalid axis or home angle)`);
    }
  }
  if (!model.links[profile.baseLink] || !model.links[profile.flangeLink]) {
    throw new Error(`${profile.urdfUrl} (configured base or flange link missing)`);
  }
  for (const { name, home } of profile.joints) model.setJointValue(name, home);
  for (const [name, value] of Object.entries(profile.staticJoints ?? {})) model.setJointValue(name, value);
}
