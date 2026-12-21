"""Model interface. All calls are data, never evaluated Python."""
import ast
import math
import re

from rua_harness.real.franka.robolab_proxy import Robot

MOTION={"goto","arc","gripper","wait","home"}
OBSERVE={"look","state"}
API="""You are the right C6 in Isaac Sim. Follow the USER instruction exactly.
One Python tool call can contain several literal robot commands, one per line. No variables,
arithmetic, loops or imports. Do not pick anything up unless instructed. Choose the path yourself.
robot.goto(by=(dx,dy,dz)) = relative motion FROM CURRENT TCP. Use by= for distances.
robot.goto(xyz=(x,y,z),pitch=...,yaw=...,roll=...,grip=...) = straight absolute motion.
Omitted angles and grip retain their last values. Pitch 90 down, 0 level. Yaw 0 closes across y.
robot.arc(center=(x,y,z),angle=degrees,axis='z') swings from here around the pivot. Do not go to the center.
robot.gripper('open' or 'close' or fraction 0..1), robot.home() keeps grip, robot.wait(n) in 20 Hz ticks.
Use metres (1 cm = 0.010 m), degrees. Table z=0.800, +Z up. The hand TCP is between the fingertips.
Max width 0.145 m. Use a partial opening for compressible toys, 0.4 gives 0.058 m.
Upper image: fixed. Lower image: wrist. Finish the motion in this cell when possible.
Only if more work requires fresh feedback, end with robot.look() or robot.state() and you get another turn.
Otherwise the cell ends the task. If already done, just call finish()."""


def prompt(task,initial,now,log,feedback=""):
    history="\n".join(log[-14:]) or "None"
    note=feedback or ("You can use the measured vector head or paper directly as the first argument in "
                      "robot.goto, with by= for an offset. Graspable objects require open jaws while "
                      "approaching. Always use measured landmark coordinates exactly.")
    return (f"{API}\nInitial RGB measurements (unchanged reference): {initial}\n"
            f"Actions already attempted in this episode, oldest first:\n{history}\n"
            f"Current measured state: {now}\nUSER instruction: {task}\n"
            f"{note}")


def _literal(node):
    value=ast.literal_eval(node)
    def valid(x):
        if isinstance(x,(list,tuple)):
            return len(x)==3 and all(type(v) in (int,float) and math.isfinite(v) for v in x)
        return (x is None or type(x) is bool or type(x) is str or
                (type(x) in (int,float) and math.isfinite(x)))
    if not valid(value):
        raise ValueError("Expected a finite literal or 3-vector")
    return value


def _dispatch(name,args,kwargs):
    # Only the official Robot proxy is allowed to bind positional and keyword
    # arguments. No controller, socket or robot session is constructed.
    if name=="goto":
        return dict(name=name,xyz=args[0],**kwargs)
    if name=="arc":
        return dict(name=name,center=args[0],angle=args[1],**kwargs)
    if name=="gripper":
        if args[0] is None:
            raise ValueError("Missing opening")
        return dict(name=name,opening=args[0])
    if name=="wait":
        return dict(name=name,n=args[0])
    return dict(name=name)


def decode(text,landmarks=None):
    cells=re.findall(r"<parameter=code>(.*?)</parameter>",text,re.S)
    if len(cells)!=1 or text.count("<function=")!=1 or "<function=python>" not in text:
        raise ValueError("Expected one python(code) tool call")
    parsed=ast.parse(cells[0].strip(),mode="exec")
    robot=Robot(_dispatch)
    actions=[]
    for expr in parsed.body:
        if not isinstance(expr,ast.Expr) or not isinstance(expr.value,ast.Call):
            raise ValueError("Only literal calls are supported")
        call=expr.value
        if isinstance(call.func,ast.Name) and call.func.id=="print" and len(call.args)==1 and not call.keywords:
            call=call.args[0]
        if not isinstance(call,ast.Call) or any(kw.arg is None for kw in call.keywords):
            raise ValueError("Expected a single literal call")
        def literal(a):
            if isinstance(a,ast.Name) and a.id in ("head","paper") and landmarks:
                return landmarks[a.id]
            return _literal(a)
        args=[literal(a) for a in call.args]
        kwargs={k.arg:literal(k.value) for k in call.keywords}
        if len(kwargs)!=len(call.keywords):
            raise ValueError("Duplicate keyword")
        f=call.func
        if isinstance(f,ast.Name) and f.id=="finish":
            command=dict(name="finish")
        elif (isinstance(f,ast.Attribute) and isinstance(f.value,ast.Name) and
              f.value.id=="robot" and f.attr in MOTION | OBSERVE):
            if f.attr=="look" and (args or kwargs):
                raise ValueError("Use robot.look() for both views")
            command=getattr(robot,f.attr)(*args,**kwargs)
        else:
            raise ValueError("Unknown action. Use the Robot API.")
        if actions and actions[-1]["name"] in {"look","finish"}:
            raise ValueError("Observation or finish must be last")
        if type(command.get("dry_run",False)) is not bool:
            raise ValueError("Expected boolean dry_run")
        actions.append(dict(**command,code=ast.unparse(call)))
    if not actions:
        raise ValueError("Empty cell")
    return actions
