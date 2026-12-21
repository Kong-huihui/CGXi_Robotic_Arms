"""Build a standalone USD of the supplied yellow toy and the dual G6 bench."""
from pathlib import Path
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

ROOT = Path(__file__).resolve().parent
ASSET = ROOT / "CGXi_YellowToy_Handoff.usd"
TOY = "/World/YellowToy"
X, Y = -.148, -.272


def visuals(s):
    """Smooth custom surfaces in mm, modeled from the single three-quarter reference."""
    import math as m
    V = Gf.Vec3d
    finishes = {}
    colors = {"Lemon": (1., .545, .028), "Custard": (1., .735, .325),
              "Toffee": (.29, .143, .032), "Olive": (.185, .38, .102),
              "EyeRim": (.64, .705, .24), "Ink": (.007, .003, .002),
              "Mouth": (.082, .024, .005)}
    for name, color in colors.items():
        mat = UsdShade.Material.Define(s, TOY+"/Looks/"+name)
        sh = UsdShade.Shader.Define(s, mat.GetPath().AppendChild("Surface"))
        sh.CreateIdAttr("UsdPreviewSurface")
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
        sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.31 if name in ("Ink","Olive") else .67)
        sh.CreateOutput("surface", Sdf.ValueTypeNames.Token)
        mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
        finishes[name] = mat

    def bind(obj, name):
        UsdShade.MaterialBindingAPI.Apply(obj.GetPrim()).Bind(finishes[name])
        obj.CreateDisplayColorAttr([Gf.Vec3f(*colors[name])])

    def sphere(name, pos, radii, finish, turn=0.):
        b = UsdGeom.Sphere.Define(s, TOY+"/"+name)
        b.CreateRadiusAttr(1)
        b.AddTranslateOp().Set(V(*pos)*.001)
        if turn:
            b.AddRotateZOp().Set(turn)
        b.AddScaleOp().Set(Gf.Vec3f(*radii)*.001)
        bind(b, finish)

    def mesh(name, rows, finish, wrap=True, cap=True):
        n, h = len(rows[0]), len(rows)
        points = [p for row in rows for p in row]
        normals = []
        faces = []
        for j, row in enumerate(rows):
            for i in range(n):
                ip = (i+1)%n if wrap else min(i+1,n-1)
                im = (i-1)%n if wrap else max(i-1,0)
                u = row[ip] - row[im]
                v = rows[min(j+1,h-1)][i] - rows[max(0,j-1)][i]
                normal = Gf.Cross(u,v).GetNormalized()
                normals.append(Gf.Vec3f(normal))
                if j+1<h and (wrap or i<n-1):
                    a, b = j*n+i, j*n+ip
                    faces.extend((a,b,b+n,a,b+n,a+n))
        if wrap and cap:
            for i in range(1,n-1):
                end = (h-1)*n
                faces.extend((0,i+1,i,end,end+i,end+i+1))
        g = UsdGeom.Mesh.Define(s, TOY+"/"+name)
        pp = Vt.Vec3fArray([Gf.Vec3f(p*.001) for p in points])
        g.CreatePointsAttr(pp)
        g.CreateFaceVertexCountsAttr([3]*(len(faces)//3))
        g.CreateFaceVertexIndicesAttr(faces)
        g.CreateSubdivisionSchemeAttr("none")
        g.CreateNormalsAttr(normals)
        g.SetNormalsInterpolation("vertex")
        g.CreateExtentAttr(UsdGeom.Mesh.ComputeExtent(pp))
        bind(g, finish)

    def spline(keys, k, t):
        a,b,c,d = (keys[max(0,min(len(keys)-1,i))] for i in (k-1,k,k+1,k+2))
        return tuple(y+.5*t*((z-x)+t*((2*x-5*y+4*z-w)+t*(-x+3*y-3*z+w)))
                     for x,y,z,w in zip(a,b,c,d))

    def sample(keys, steps):
        return [spline(keys,k,j/steps) for k in range(len(keys)-1)
                for j in range(steps)] + [keys[-1]]

    def oval(r, a):
        z, x0, y0, rx, ry = r
        return V(x0+rx*m.sin(a),y0-ry*m.cos(a),z)

    def lathe(name, keys, finish="Lemon", count=48):
        rows = sample(keys, 5)
        mesh(name, [[oval(r,m.tau*i/count) for i in range(count)] for r in rows],finish)
        return rows

    def tube(name, keys, finish, count=24):
        path = sample(keys,5)
        centers = [V(*r[:3]) for r in path]
        rows = []
        u = V(0,0,1) if abs((centers[1]-centers[0]).GetNormalized()[2])<.85 else V(0,1,0)
        for j,(p,r) in enumerate(zip(centers,path)):
            tangent = (centers[min(j+1,len(path)-1)]-centers[max(0,j-1)]).GetNormalized()
            v = Gf.Cross(tangent,u).GetNormalized()
            u = Gf.Cross(v,tangent).GetNormalized()
            rows.append([p + r[3]*(u*m.cos(m.tau*i/count)+v*m.sin(m.tau*i/count)) for i in range(count)])
        mesh(name,rows,finish)

    # One continuous pear-shaped torso, neck, muzzle and crown.
    body = lathe("Body", [
        (50,0,1,.4,.4),(50.6,0,1,10,10),(53,0,1,19,20),
        (58,0,.5,28,29),(66,0,.1,36,37.5),(76,0,0,40.4,42),
        (86,0,0,41.1,43.4),(96,0,.7,39.3,41.5),(106,0,1.7,35.5,37),
        (118,0,2.7,30,31),(130,0,2.4,25.8,25.8),(139,0,.8,22,21.6),
        (146,0,-1.5,20.3,19),(152,0,-4.9,20.1,19.8),
        (158,0,-8,20.5,21.5),(163,0,-9.5,20,21),
        (169,0,-10.4,18.1,18.9),(174,0,-11,14.7,15.3),
        (178,0,-11.5,9,9.6),(179.7,0,-11.8,4.1,4.6),(180,0,-12,.25,.25)],count=96)

    def skin(z, angle):
        for a,b in zip(body,body[1:]):
            if a[0]<=z<=b[0]:
                t=(z-a[0])/(b[0]-a[0])
                r=[x+(y-x)*t for x,y in zip(a,b)]
                r[3]+=.14
                r[4]+=.14
                return oval(r,angle)
        raise ValueError(z)

    # Light belly patch laid directly over the curved front surface.
    rows=[]
    for j in range(65):
        t=-.999 + 1.998*j/64
        z=100.5+29.8*t
        width=1.21*(1.-.155*t)*(1-t*t)**.52
        rows.append([skin(z,width*(i/32-1.)) for i in range(65)])
    mesh("CreamBelly",rows,"Custard",False,False)

    for sign,side in ((-1,"L"), (1,"R")):
        def mirror(keys):
            return [(sign*x,y,z,r) for x,y,z,r in keys]
        lathe(side+"Leg",[(z,sign*x,y,w,d) for z,x,y,w,d in [
            (5.,19,6,3,3),(9,19,6,4.2,4.1),(14,19,5,5.1,5.7),
            (24,18,3,8,9.2),(36,17,2,11.6,12.5),(48,16,2,13,13.7),
            (57,15,2,13.4,13.5),(64,15,2,11,11),(68,15,2,4,4)]])
        sphere(side+"Foot",(sign*19,-3.5,5.2),(11.3,19,5.2),"Toffee",sign*7)
        for i in range(3):
            sphere(side+"Toe"+str(i),(sign*(13.4+7.1*i),-18.3+1.6*(i-1)**2,4.25),
                   (4.15,8.4,4.15),"Toffee",sign*(i-1)*10)
        tube(side+"Arm",mirror([
            (22,-1,125,1.5),(25,-2,123,7.8),(28,-2,117,10.6),
            (29,-5,109,10.8),(29,-12,103,10.6),(27,-22,99.8,10.1),
            (24,-30,98.4,9.4),(20,-36.3,97.5,8.1),(16,-40,96.6,6.7),
            (13.5,-41,96,4.)]),"Lemon",32)
        sphere(side+"Palm",(sign*13,-41,96.4),(6.4,4.9,7.1),"Toffee",sign*16)
        for k in range(3):
            z=92.+k*3.65
            tube(side+"Finger"+str(k),mirror([
                (14,-41,z+.4,1.8),(11,-43,z,2.45),(7,-44,z-.4,2.18),
                (4+abs(k-1)*.8,-44.3,z-.6,1.8),(3+abs(k-1)*.8,-44.4,z-.7,.35)]),"Toffee",16)
        tube(side+"Thumb",mirror([(14,-42,99,2.2),(13,-42.6,102,2.6),
            (10.4,-42.7,104.6,2.2),(8.7,-42.6,105.8,.3)]),"Toffee",18)
        # Eyes sit on the outer curve of the face.
        eye = V(sign*12.9,-23.6,169.2)
        out = V(sign*.67,-.74,.04).GetNormalized()
        sphere(side+"EyeRim",eye,(5.7,3.45,5.45),"EyeRim",sign*42)
        sphere(side+"Iris",eye+out*.73,(5.15,3.4,4.99),"Olive",sign*42)
        sphere(side+"Pupil",eye+out*2.63,(3.17,2.2,3.18),"Ink",sign*42)
    tube("Lip",[(-6.6,-28.35,160.15,.18),(-4,-30.18,160.42,1.05),
        (0,-31.12,160.62,1.32),(4,-30.18,160.42,1.05),(6.6,-28.35,160.15,.18)],"Lemon")
    tube("MouthLine",[(-6.6,-29.1,160.15,.04),(-4,-31.15,160.27,.32),
        (0,-32.40,160.34,.44),(4,-31.15,160.27,.32),(6.6,-29.1,160.15,.04)],"Mouth",16)



def build():
    s = Usd.Stage.Open(str(ROOT / "CGXi_Dual_G6_IsaacSim.usd"))
    toy = UsdGeom.Xform.Define(s, TOY)
    toy.AddTranslateOp().Set(Gf.Vec3d(X, Y, .8004))
    p = toy.GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(p)
    mass = UsdPhysics.MassAPI.Apply(p)
    mass.CreateMassAttr(.095)
    mass.CreateCenterOfMassAttr(Gf.Vec3f(0, 0, .093))
    mass.CreateDiagonalInertiaAttr(Gf.Vec3f(.000223, .00022, .000086))
    mass.CreatePrincipalAxesAttr(Gf.Quatf(1))
    p.AddAppliedSchema('PhysxContactReportAPI')
    p.CreateAttribute('physxContactReport:threshold', Sdf.ValueTypeNames.Float).Set(0.)
    p.AddAppliedSchema('PhysxRigidBodyAPI')
    p.CreateAttribute('physxRigidBody:solverPositionIterationCount', Sdf.ValueTypeNames.Int).Set(24)
    p.CreateAttribute('physxRigidBody:solverVelocityIterationCount', Sdf.ValueTypeNames.Int).Set(8)
    UsdGeom.Scope.Define(s, TOY + '/Looks')
    grip = UsdShade.Material.Define(s, TOY + '/Looks/Grip')
    fm = UsdPhysics.MaterialAPI.Apply(grip.GetPrim())
    fm.CreateStaticFrictionAttr(1.0)
    fm.CreateDynamicFrictionAttr(.89)
    fm.CreateRestitutionAttr(0.)

    def skin(prim):
        prim.AddAppliedSchema('PhysxCollisionAPI')
        prim.CreateAttribute('physxCollision:contactOffset', Sdf.ValueTypeNames.Float).Set(.0007)
        prim.CreateAttribute('physxCollision:restOffset', Sdf.ValueTypeNames.Float).Set(0.)

    def hull(name, pos, dims):
        q = UsdGeom.Cube.Define(s, TOY + '/' + name)
        q.CreateSizeAttr(1)
        q.CreatePurposeAttr('guide')
        q.CreateExtentAttr([Gf.Vec3f(-.5), Gf.Vec3f(.5)])
        q.AddTranslateOp().Set(Gf.Vec3d(*pos)*.001)
        q.AddScaleOp().Set(Gf.Vec3f(*dims)*.001)
        UsdPhysics.CollisionAPI.Apply(q.GetPrim())
        UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(grip, materialPurpose='physics')
        skin(q.GetPrim())
    for side, sign in [('Left', -1), ('Right', 1)]:
        hull(side+'FootHull', (sign*19,-3,4.5),(23,40,9))
        hull(side+'LegHull', (sign*18,3,30),(20,22,42))
    hull('HipHull', (0,0,59), (62,63,22))
    hull('BellyHull', (0,0,87.5), (76,86,35))
    hull('ChestHull', (0,0,117), (64,65,24))
    hull('HeadHull', (0,-3,151), (44,39,44))
    hull('TopHull', (0,-5,176), (26,27,6))
    for arm in ('Left','Right'):
        for side in ('Left','Right'):
            for part in ('PadContact','FingerCollision'):
                skin(s.GetPrimAtPath(f'/World/{arm}Arm/AG105_{side}Pad/{part}'))
    visuals(s)
    s.SetEndTimeCode(3600)
    assert s.GetRootLayer().Export(str(ASSET), args={'format':'usdc'})
    print(ASSET)


if __name__ == '__main__':
    build()
