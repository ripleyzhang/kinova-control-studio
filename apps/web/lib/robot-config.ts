export type ArmJoint = {
  label: string;
  name: string;
  min: number;
  max: number;
  home: number;
};

export type RobotProfile = {
  id: string;
  modelName: string;
  urdfUrl: string;
  verification: string;
  baseLink: string;
  flangeLink: string;
  staticJoints?: Readonly<Record<string, number>>;
  joints: readonly [ArmJoint, ArmJoint, ArmJoint, ArmJoint, ArmJoint, ArmJoint];
};

// Limits and position commands use radians. See docs/MODEL_VALIDATION.md.
export const KINOVA_PROFILE = {
  id: "gen3-lite",
  modelName: "Kinova Gen3 Lite",
  urdfUrl: "/robots/gen3-lite/robot.urdf",
  verification: "Reference model",
  baseLink: "base_link",
  flangeLink: "end_effector_link",
  staticJoints: { right_finger_bottom_joint: 0 },
  joints: [
    { label: "J1", name: "joint_1", min: -2.68, max: 2.68, home: 0 },
    { label: "J2", name: "joint_2", min: -2.61, max: 2.61, home: 0 },
    { label: "J3", name: "joint_3", min: -2.61, max: 2.61, home: 0 },
    { label: "J4", name: "joint_4", min: -2.60, max: 2.60, home: 0 },
    { label: "J5", name: "joint_5", min: -2.53, max: 2.53, home: 0 },
    { label: "J6", name: "joint_6", min: -2.60, max: 2.60, home: 0 },
  ],
} satisfies RobotProfile;

// FAIRINO ROS1 fr5v6.urdf limits and fr5v6.srdf Home, pinned in the vendor manifest.
export const FR5_PROFILE = {
  id: "fr5-v6",
  modelName: "FAIRINO FR5",
  urdfUrl: "/robots/fr5-v6/robot.urdf",
  verification: "Official V6 model · Station revision unverified",
  baseLink: "base_link",
  flangeLink: "j6_Link",
  joints: [
    { label: "J1", name: "j1", min: -3.0543, max: 3.0543, home: 0 },
    { label: "J2", name: "j2", min: -4.6251, max: 1.4835, home: -1.4189 },
    { label: "J3", name: "j3", min: -2.8274, max: 2.8274, home: -1.5152 },
    { label: "J4", name: "j4", min: -4.6251, max: 1.4835, home: -0.0015 },
    { label: "J5", name: "j5", min: -3.0543, max: 3.0543, home: 1.6031 },
    { label: "J6", name: "j6", min: -3.0543, max: 3.0543, home: 0.5569 },
  ],
} satisfies RobotProfile;
