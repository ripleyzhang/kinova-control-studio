export type Vec3 = [number, number, number];
export type QuaternionTuple = [number, number, number, number];
export type Pose = { position: Vec3; orientation: QuaternionTuple };

export const CELL_ID = "fr5-synthetic-workcell-v1";
export const TABLE_ORIGIN: Vec3 = [0.55, -0.22, 0.27];
export const BOARD_TOP = 0.016;
export const PAPER_TOP = BOARD_TOP + 0.001;
export const TABLE_SIZE: Vec3 = [0.50, 0.44, 0.06];
export const BOARD_SIZE: Vec3 = [0.38, 0.32, BOARD_TOP];
export const PAPER_SIZE: Vec3 = [0.28, 0.24, 0.001];
export const FIXTURE_CENTER: Vec3 = [0.163, 0.09, BOARD_TOP + 0.018];
export const FIXTURE_SIZE: Vec3 = [0.04, 0.085, 0.036];

export const TOOLS = {
  marker: { label: "Marker", length: 0.08, radius: 0.010, color: "#0284c7" },
  dummy: { label: "Dummy probe", length: 0.06, radius: 0.012, color: "#d97706" },
  knife: { label: "Knife preview", length: 0.10, radius: 0.018, color: "#64748b" },
} as const;
export type Tool = keyof typeof TOOLS;
export type Cell = { tool: Tool; fixture: boolean };

export const IK_LIMITS = { position: 0.0005, angle: Math.PI / 720, iterations: 150 };
export const SPEED_LIMIT = 1.0;
export const ACCELERATION_LIMIT = 5.0;
export const COLLISION_STEP = 0.025;
export const OUTPUT_PERIOD = 0.02;
