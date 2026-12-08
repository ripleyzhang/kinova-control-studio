import unittest

import numpy as np

from simulation.material import MSM


def replay_cut(dt=0.0005, stop=1.2):
    engine = MSM()
    previous = [0, 0, 0.047]
    peak = 0
    for i in range(1, round(stop/dt)+1):
        blade = [0, 0, max(0, 0.047-0.05*i*dt)]
        state = engine.step(previous, blade, dt)
        peak = max(peak, np.linalg.norm(state["reactionN"]))
        previous = blade
    return state, peak


class MaterialTests(unittest.TestCase):
    def test_mass_and_volume_at_rest(self):
        engine = MSM()
        self.assertTrue((engine.mass > 0).all())
        self.assertAlmostEqual(sum(engine.mass), 0.12)
        self.assertAlmostEqual(sum(abs(engine.rest_volume)), 0.00012)
        self.assertEqual(engine.snapshot()["failedBonds"], 0)

    def test_gravity_and_board_support(self):
        engine = MSM(origin=(0,0,0.01))
        engine.board = 0
        initial = engine.x[:,2].mean()
        for _ in range(500):
            state = engine.step(None,None,0.0005)
        self.assertLess(engine.x[:,2].mean(), initial)
        self.assertGreater(engine.x[:,2].min(), -0.002)
        self.assertEqual(state["failedBonds"], 0)

    def test_local_cut_and_mass_conservation(self):
        partial, _ = replay_cut(stop=0.65)
        final, peak = replay_cut()
        self.assertGreater(partial["failedBonds"], 0)
        self.assertLess(partial["failedBonds"], len(partial["damage"]))
        self.assertFalse(partial["separated"])
        self.assertGreater(peak, 0)
        self.assertTrue(final["separated"])
        self.assertEqual(len(final["componentMassKg"]), 2)
        self.assertAlmostEqual(sum(final["componentMassKg"]), 0.12)
        print(f"partial={partial['failedBonds']} full={final['failedBonds']} gap_mm={final['minInterfaceGapM']*1000:.3f} peak_reaction_n={peak:.3f}")

    def test_touching_is_distinct_from_fracture(self):
        engine = MSM()
        engine.damage[:] = 1
        self.assertEqual(len(engine.snapshot()["componentMassKg"]), 2)
        self.assertFalse(engine.snapshot()["separated"])

    def test_invalid_timestep(self):
        with self.assertRaises(ValueError):
            MSM().step(None,None,0.002)

    def test_timestep_refinement(self):
        coarse, _ = replay_cut()
        fine, _ = replay_cut(dt=0.00025)
        self.assertEqual(coarse["failedBonds"], fine["failedBonds"])
        self.assertEqual(coarse["separated"], fine["separated"])
        self.assertAlmostEqual(coarse["minInterfaceGapM"], fine["minInterfaceGapM"], delta=0.002)


if __name__ == "__main__":
    unittest.main()
