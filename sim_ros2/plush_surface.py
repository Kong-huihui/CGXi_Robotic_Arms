"""Photo-fitted short-pile plush, in mm. X crown to soles, Y across, Z towards face."""
import numpy as np
from scipy.interpolate import PchipInterpolator
from pxr import Gf, Sdf, UsdGeom, UsdShade, Vt
from yellow_toy import TOY

# Cross sections from the front and both profiles: X, half width, front, rear.
HEAD = PchipInterpolator(
    [-85,-83,-78,-71,-61,-48,-38,-28,-19,-11,-4,3,7,9],
    [[0,1,1],[16,15,-13],[29,28,-25],[40,36,-35],[46,42,-42],
     [50,45,-47],[52,47,-48],[54,52,-47],[55,54,-45],[54,53,-41],
     [50,49,-36],[43,41,-29],[32,32,-20],[0,5,5]])
BODY = PchipInterpolator(
    [-5,0,6,15,25,36,46,55,62,68,73,76],
    [[0,0,0],[31,28,-26],[39,34,-35],[43,39,-39],[45,43,-41],
     [47,46,-42],[47,47,-42],[46,44,-40],[43,40,-37],[38,34,-30],
     [27,25,-21],[0,2,2]])
COLORS = dict(Honey=(1.,.482,.015), Cream=(.96,.89,.74), Moss=(.17,.19,.028),
              Chestnut=(.185,.052,.019), Stitch=(.43,.127,.028), Leaf=(.26,.51,.041),
              White=(.98,.96,.9), Rose=(.83,.36,.37), Cocoa=(.115,.028,.014))


def unit(a):
    return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1.e-10)


def face(section, x, y):
    width, front, back = np.moveaxis(section(x),-1,0)
    t = y/np.maximum(.001,width)
    z = (front+back)/2 + (front-back)/2*np.sqrt(np.maximum(0.,1-t*t))
    if section is HEAD:
        # Recess the two eyes into the bridge and roll out the lower cheeks.
        z -= 5*np.exp(-((x+44)/11)**2-((abs(y)-25)/12)**2)
        z += 2.6*np.exp(-((x+18)/13)**2-((abs(y)-22)/16)**2)
    else:
        z += 2*np.exp(-((x-48)/20)**2-(y/24)**2)
    return z


def material(stage, name, rgb):
    mat = UsdShade.Material.Define(stage, TOY+"/Looks/Soft"+name)
    sh = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild("Surface"))
    sh.CreateIdAttr("UsdPreviewSurface")
    sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*rgb))
    sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.92)
    sh.CreateOutput("surface", Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(),"surface")
    return mat


def mesh(stage, name, p, tri, mat, normals=None):
    obj = UsdGeom.Mesh.Define(stage, TOY+"/Flat"+name)
    obj.CreateSubdivisionSchemeAttr("none")
    obj.CreateDoubleSidedAttr(not name.startswith("Pile"))
    pts = Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(p*.001, np.float32))
    obj.CreatePointsAttr(pts)
    obj.CreateExtentAttr(UsdGeom.Mesh.ComputeExtent(pts))
    obj.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(tri),3,np.int32)))
    obj.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(tri.ravel().astype(np.int32)))
    if normals is not None:
        obj.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(normals,np.float32)))
        obj.SetNormalsInterpolation("vertex")
    UsdShade.MaterialBindingAPI.Apply(obj.GetPrim()).Bind(mat)


def create(stage):
    mats = {k: material(stage,k,v) for k,v in COLORS.items()}
    rng = np.random.default_rng(170110)
    shapes = {}
    piles = {}

    def surface(name, p, color="Honey", pile=0., flip=False, group=None):
        rows, cols, _ = p.shape
        a = np.arange((rows-1)*cols)
        b = a+1-cols*((a+1)%cols==0)
        tri = np.vstack([np.stack([a,b,b+cols],1),np.stack([a,b+cols,a+cols],1)])
        p = p.reshape(-1,3)
        if flip:
            tri = tri[:,::-1]
        u,v,w = p[tri].transpose(1,0,2)
        area = np.cross(v-u,w-u)
        good = np.linalg.norm(area,axis=1)>1.e-7
        tri, area = tri[good], area[good]
        n = np.zeros_like(p)
        for i in range(3):
            np.add.at(n,tri[:,i],area)
        n = unit(n)
        if group:
            shapes.setdefault(group,[]).append(p)
        if pile:
            # Subtle irregular stuffing, plus individually combed short fibres.
            x,y,z = p.T
            p = p + n*(.13*np.sin(.42*x+.24*y)*np.sin(.29*z-.27*y)
                       +rng.normal(0,.052,len(p)))[:,None]
            lengths = np.linalg.norm(area,axis=1)/2
            idx = rng.choice(len(tri),int(lengths.sum()*2.3),p=lengths/lengths.sum())
            bary = rng.dirichlet([1.,1.,1.],len(idx))
            roots = (p[tri[idx]]*bary[:,:,None]).sum(1)
            normal = unit((n[tri[idx]]*bary[:,:,None]).sum(1))
            d = rng.normal(0,.46,roots.shape)+[.46,.08,-.06]
            tangent = d-(d*normal).sum(1)[:,None]*normal
            side = unit(np.cross(tangent,normal))*.060
            tip = roots + (normal+.78*tangent)*rng.uniform(.48,1.27,(len(idx),1))*pile
            roots -= .13*normal
            region = "Head" if name == "Head" else "Body" if name in ("Body","Bib") else "Fixed"
            key = region + color
            piles.setdefault((key,color),[]).append((np.stack([roots-side,roots+side,tip],1),normal))
        mesh(stage,name,p,tri,mats[color],n)

    def ring(n):
        return np.arange(n)[None,:]*(2*np.pi/n)

    def shell(name, profile):
        t = ring(152)
        x = np.linspace(profile.x[0],profile.x[-1],133)[:,None]
        width,f,b = np.moveaxis(profile(x),-1,0)
        y = width*np.cos(t)
        z = np.where(np.sin(t)>=0,face(profile,x,y),(f+b)/2+(f-b)/2*np.sin(t))
        # Running centre seam on the back and shallow side seams on the head.
        seam = np.where(np.sin(t)<0,np.exp(-(y/1.1)**2),0.)
        z += .6*seam
        y *= 1-.013*np.exp(-((z+3)/1.4)**2)
        surface(name,np.stack(np.broadcast_arrays(x,y,z),-1),pile=1.,group=name)
    shell("Head",HEAD)
    shell("Body",BODY)

    def oval(name, pos, radii, color="Honey", tilt=0., pile=.8, group=None, power=1.):
        t = ring(56)
        a = np.linspace(-np.pi/2,np.pi/2,37)[:,None]
        data = np.stack(np.broadcast_arrays(np.sin(a), np.cos(a)*np.cos(t), np.cos(a)*np.sin(t)),-1)
        p = np.sign(data)*abs(data)**power*radii
        c,s = np.cos(tilt),np.sin(tilt)
        p = p @ np.array([[c,s,0],[-s,c,0],[0,0,1]])
        surface(name,p+pos,color,pile,group=group)

    # Front patches follow the actual muzzle, rather than protruding spheres.
    def patch(name, profile, x0, y0, rx, ry, h, color, pile=0., skew=0., power=1.):
        t = ring(96)
        r = np.linspace(0.,1.,29)[:,None]
        x = x0+rx*r*np.sign(np.cos(t))*abs(np.cos(t))**power
        y = y0+ry*r*np.sign(np.sin(t))*abs(np.sin(t))**power + skew*(x-x0)
        z = face(profile,x,y)+h+.25*(1-r*r)
        surface(name,np.stack([x,y,z],-1),color,pile,flip=True)

    def stitch(name, keys, color, radius, h=1.2):
        x,y = PchipInterpolator(np.arange(len(keys)),keys)(np.linspace(0,len(keys)-1,40)).T
        center = np.stack([x,y,face(HEAD,x,y)+h],1)
        axis = unit(np.gradient(center,axis=0))
        across = unit(np.cross(axis,[0,0,1]))
        up = np.cross(axis,across)
        t = ring(12)
        size = radius*np.sin(np.linspace(0,np.pi,len(x)))**.35
        p = center[:,None]+size[:,None,None]*(across[:,None]*np.cos(t)[...,None]+up[:,None]*np.sin(t)[...,None])
        surface(name,p,color)

    patch("Bib",BODY,44,0,25.4,34,1.2,"Cream",1.05,power=.91)
    stitch("Frown",[(-37,-5),(-40,-2.8),(-41,0),(-40,2.8),(-37,5)],"Stitch",.78)
    stitch("Forehead",[(-67,-19),(-68,0),(-67,19)],"Stitch",.48,.65)
    for k,(x,z,rx,ry) in enumerate([(-62,-40,11,14),(-36,-46,14,16),(-11,-39,11,13)]):
        oval("Spine"+str(k),(x,0,z),(rx,ry,13),"Moss",group="Spine"+str(k))

    for tag,s in (("A",-1),("B",1)):
        # Embroidered off-white sclera, leaf-green edge, brown iris and catchlight.
        patch("White"+tag,HEAD,-45,26*s,12.3,12.5,1.10,"White",skew=.06*s,power=.81)
        patch("Rim"+tag,HEAD,-45.5,25*s,11.5,10.9,1.63,"Leaf",power=.84)
        patch("Eye"+tag,HEAD,-45.6,24.7*s,10,9.7,2.10,"Cocoa",power=.85)
        patch("Glint"+tag,HEAD,-46,19*s,2.9,2.5,2.65,"White",power=.66)
        patch("Tear"+tag,HEAD,-33.4,34*s,2.7,1.65,1.15,"White",skew=.25*s)
        stitch("Brow"+tag,[(-65,16*s),(-62,18*s),(-60,23*s),(-59.6,28*s)],"Stitch",.93)
        oval("Arm"+tag,(22,s*51,3),(23,13,16),"Honey",s*.70,group="Arm"+tag,power=.90)
        oval("Foot"+tag,(69,s*24,1),(15.4,18,19),"Honey",group="Foot"+tag,power=.63)
        oval("Sole"+tag,(84.1,s*24,1),(.65,11.7,11.6),"Rose",pile=.14)
        for i in range(3):
            oval("Claw"+tag+str(i),(37.5-(i-1)**2,s*(65+2*(i-1)),3+(i-1)*7),
                 (3.7,2.5,3.2),"Chestnut",s*.74,.38,group="Arm"+tag)
            oval("Toe"+tag+str(i),(81.6,s*24+(i-1)*8,16-abs(i-1)*1.5),
                 (3.4,4.1,4.3),"Chestnut",pile=.32,group="Foot"+tag)
    # Curved, tapering tail pointing back and slightly towards the head.
    t = ring(56)
    x, z, r = PchipInterpolator([0,1,2,3,4,5],
        [(50,-30,10),(51,-39,15),(50,-48,14),(47,-56,12),(42,-63,8),(39,-67,0)])(
            np.linspace(0,5,44)).T[:,:,None]
    surface("Tail",np.stack([x+r*np.cos(t),r*np.sin(t),z-.43*r*np.cos(t)],-1),
            pile=1.,flip=True,group="Tail")

    for (key,color), parts in piles.items():
        p,n = map(np.concatenate,zip(*parts))
        mesh(stage,"Pile"+key,p.reshape(-1,3),np.arange(p.size//3).reshape(-1,3),
             mats[color],np.repeat(n,3,axis=0))
    return {name: np.concatenate(rows) for name,rows in shapes.items()}
