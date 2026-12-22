"""Deterministic checks on language labels, rigid visual geometry and the physical judge."""
import unittest
from types import SimpleNamespace
import numpy as np
from blocks import assess, order, DEFAULTS
from blocks_vision import cube_mesh, COLORS, centers, fit_cubes
from block_tasks import PROMPTS, ZONES, goal_of, starts


class Blocks(unittest.TestCase):
    def test_contact_after_release(self):
        from blocks_series import recontacts
        cubes = np.zeros((120,2,7))
        contacts = np.zeros((480,2,5),bool)
        cubes[:30,1,2] = .92
        contacts[:120,1,:2] = True
        contacts[120:,1,2] = True
        contacts[150:160,1,1] = True  # still settling
        self.assertEqual(recontacts(cubes,contacts),"")
        contacts[230:250,1,1] = True
        cubes[60:,1,0] = .005
        self.assertEqual(recontacts(cubes,contacts),"右指接触蓝块，位移 5.00 mm")
        contacts[:120,1,:2] = False
        self.assertEqual(recontacts(cubes,contacts),"")

    def test_language(self):
        for s in [DEFAULTS[0],"黄色在上，蓝色在下","蓝下黄上","从下到上：蓝、黄",
                  "请把黄方块放在蓝方块上面","Stack yellow on blue"]:
            self.assertEqual(order(s),("黄","蓝"))
        for s in [DEFAULTS[1],"place the blue block on top of the yellow cube","黄在下蓝在上"]:
            self.assertEqual(order(s),("蓝","黄"))
        for s in ("蓝色和黄色","蓝在上蓝在下","黄","先黄后蓝","blue and yellow"):
            with self.assertRaises(ValueError):
                order(s)

    def test_mesh(self):
        for group,color in zip((12,14),COLORS):
            v = cube_mesh(group,color)
            np.testing.assert_allclose(np.ptp(v[:,:3],axis=0),.08)
            self.assertEqual(len(np.unique(v[:,:3],axis=0)),8)
            self.assertEqual(len(np.unique(v[:,3:6],axis=0)),6)
            self.assertTrue((v[:,9]==group).all())

    def test_rgbd_centers(self):
        # Synthetic RGB-D points on the visible top and front of two cubes.
        # Their locations deliberately differ from the USD scene.
        points = np.zeros((42,42,3))
        rgb = np.zeros_like(points,dtype=np.uint8)
        axis = np.linspace(-.04,.04,21)
        for k,(x,y) in enumerate(((.1,-.33),(-.06,-.46))):
            col = slice(k*21,(k+1)*21)
            rgb[:,col] = np.multiply(COLORS[k],255)
            points[:,col,0] = x+axis
            points[:21,col,1] = y+axis[:,None]
            points[:21,col,2] = .88
            points[21:,col,1] = y+.04
            points[21:,col,2] = .84+axis[:,None]
        view = SimpleNamespace(image=rgb,depth=points[:,:,2],valid=lambda:points[:,:,2]>0,
                               back_project=lambda u,v,z:points[v,u])
        self.assertEqual(centers(view),{"黄":[.1,-.33],"蓝":[-.06,-.46]})
        rgb[21:,:21] = 0
        self.assertNotIn("黄",fit_cubes(view))
        with self.assertRaises(ValueError):
            centers(view)

    def setUp(self):
        self.c = np.zeros((180,2,7))
        self.c[:,:,6] = 1
        self.c[:,:,2] = [.92,.84]
        self.h = np.zeros((720,2,5),bool)
        self.h[:,1,2] = True
        self.h[:180,0,:2] = True
        self.h[210:,:,3] = True

    def test_order(self):
        self.assertTrue(assess(self.c,self.h,"黄")["ok"])
        self.assertFalse(assess(self.c,self.h,"蓝")["ok"])
        self.assertTrue(assess(self.c[:,::-1],self.h[:,::-1],"蓝")["ok"])

    def test_destination_language(self):
        self.assertEqual({goal_of(t).key for t in PROMPTS},
            {"stack-A-yellow","stack-A-blue","stack-B-yellow","stack-B-blue","split-AB","split-BA"})
        for t in ["在A区把黄方块叠在蓝方块上","先把蓝色放到A点，再把黄色叠在蓝色上","黄上蓝下，堆叠在A区"]:
            self.assertEqual(goal_of(t),goal_of(PROMPTS[0]))
        for t in ["蓝色放到B区，黄色放到A区","把黄蓝方块分别放到A和B"]:
            self.assertEqual(goal_of(t),goal_of(PROMPTS[2]))
        for t in ["在A区叠放","黄色放A，蓝色放A","黄放B，黄放A","A区黄上黄下","在C区黄上蓝下"]:
            with self.assertRaises(ValueError):
                goal_of(t)

    def test_random_starts(self):
        cases = np.array([starts(seed) for seed in range(100)])
        np.testing.assert_array_equal(cases[4],starts(4))
        self.assertTrue((np.ptp(cases,axis=0)>.06).all())
        self.assertTrue((np.abs(cases[:,0,0]-cases[:,1,0])>=.15-1e-8).all())
        for x,y in ZONES.values():
            self.assertTrue((np.linalg.norm(cases-[x,y],axis=-1)>.17).all())

    def test_two_cube_goals(self):
        for prompt in PROMPTS:
            goal = goal_of(prompt)
            c,h = self.c.copy(),self.h.copy()
            c[:,:,:2] = goal.centers
            c[:60,:,2] = .95
            h[:240] = False
            h[:200,:,:2] = True
            if goal.top=="蓝":
                c,h = c[:,::-1],h[:,::-1]
            elif not goal.top:
                c[60:,:,2] = .84
                h[240:,:,2] = True
                h[240:,:,3] = False
            for other in map(goal_of,PROMPTS):
                self.assertEqual(assess(c,h,other.top,other)["ok"],goal==other)
            h[:200,1,:2] = False
            self.assertFalse(assess(c,h,goal.top,goal)["ok"])

    def test_physics_required(self):
        for change in ("no_pick","no_support","holding","tilted","drifting","off_center","not_stacked"):
            c,h = self.c.copy(),self.h.copy()
            if change=="no_pick":
                h[:180,0,:2] = False
            elif change=="no_support":
                h[:,:,3] = False
            elif change=="holding":
                h[-60:,0,0] = True
            elif change=="tilted":
                c[:,0,3] = .15
            elif change=="drifting":
                c[-120,0,0] = .002
            elif change=="off_center":
                c[:,0,1] = .009
            elif change=="not_stacked":
                c[:,0,2] = .84
            self.assertFalse(assess(c,h,"黄")["ok"],change)


if __name__=="__main__":
    unittest.main()
