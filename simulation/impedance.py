"""Cartesian impedance and staggered wrench transfer for the local simulator."""
import mujoco
import numpy as np

# Synthetic diagonal stiffness and damping in world-aligned coordinates.
STIFFNESS = np.array([2200, 2200, 2200, 95, 95, 95])
DAMPING = np.array([115, 115, 115, 9, 9, 9])
WRENCH_LIMIT = np.array([120, 120, 120, 12, 12, 12])
REACTION_LIMIT = np.array([35, 35, 35, 4, 4, 4])


def site_jacobian(model, data, site):
    jac = np.zeros((6, model.nv))
    mujoco.mj_jacSite(model, data, jac[:3], jac[3:], site)
    return jac


def impedance_torque(model, data, desired, site, pos_ids, vel_ids, q, qd):
    desired.qpos[pos_ids] = q
    mujoco.mj_kinematics(model, desired)
    mujoco.mj_comPos(model, desired)
    jac = site_jacobian(model, data, site)[:, vel_ids]
    ref_jac = site_jacobian(model, desired, site)[:, vel_ids]
    # Shortest SO(3) log: world rotation that takes the actual frame to the desired frame.
    rotation = desired.site_xmat[site].reshape(3, 3) @ data.site_xmat[site].reshape(3, 3).T
    quat = np.empty(4)
    mujoco.mju_mat2Quat(quat, rotation.ravel())
    error_rot = np.empty(3)
    mujoco.mju_quat2Vel(error_rot, quat if quat[0] >= 0 else -quat, 1.0)
    error = np.r_[desired.site_xpos[site] - data.site_xpos[site], error_rot]
    twist_error = ref_jac @ qd - jac @ data.qvel[vel_ids]
    wrench = np.clip(STIFFNESS * error + DAMPING * twist_error, -WRENCH_LIMIT, WRENCH_LIMIT)
    # Joint damping remains bounded even at singularities; no Jacobian inverse.
    return jac.T @ wrench + 2.0 * (qd - data.qvel[vel_ids]), float(np.linalg.norm(error[:3]))


def shift_wrench(force, moment, old_point, new_point):
    """Express the same world-axis wrench about a different reference point."""
    return np.r_[force, moment + np.cross(old_point - new_point, force)]
