"""Small Isaac Sim control panel. All input is applied on the main Kit loop."""
import omni.ui as ui

TEAL=0xffc3e689
PALE=0xffe7e3df
SUB=0xffc2b8ac
WARN=0xff85b9ff
TITLE="CGXi  |  ACT Test"

class TestPanel:
    def __init__(self):
        self.request=None
        self.pending=False
        self.setting=False
        self.fields=[]
        self.edits=[]
        self.window=ui.Window(TITLE,width=384,height=526,position_x=1480,position_y=112,
                              raster_policy=ui.RasterPolicy.NEVER)
        def label(text,color=SUB,size=14):
            return ui.Label(text,height=19,style={"color":color,"font_size":size})
        def button(title,key,edit=False,primary=False):
            style={"background_color":0xff786124,"background_hovered_color":0xff917538,
                   "color":0xffffffff,"font_size":15} if primary else {}
            b=ui.Button(title,clicked_fn=lambda: self.press(key),style=style)
            if edit: self.edits.append(b)
            return b
        with self.window.frame:
            with ui.VStack(height=0,spacing=6):
                with ui.HStack(height=23):
                    self.mode=label("LOADING",TEAL,16)
                    ui.Label("LeRobot ACT   /   20 Hz",alignment=ui.Alignment.RIGHT_CENTER,
                             style={"color":SUB,"font_size":14})
                self.status=label("Preparing three RGB cameras...",PALE)
                ui.Separator(height=3)
                label("TOY   /   Body centre in mm",TEAL)
                with ui.HStack(height=28,spacing=5):
                    for name,low,high,step in (("X",-900,900,1),("Y",-900,900,1),("Lift",0,500,1)):
                        self.field(name,low,high,step)
                label("ROTATION   /   Degrees",TEAL)
                with ui.HStack(height=28,spacing=5):
                    for name in ("Roll","Pitch","Yaw"):
                        self.field(name,-360,360,1)
                with ui.HStack(height=27,spacing=5):
                    button("Upright","stand",True)
                    button("Left side","left",True)
                    button("Right side","right",True)
                with ui.HStack(height=27,spacing=5):
                    button("Face up","up",True)
                    button("Face down","down",True)
                    button("On table","ground",True)
                with ui.HStack(height=28,spacing=5):
                    button("Select toy","select",True)
                    button("Default pose","default",True)
                label("Viewport   /   W  move     E  rotate     Drag fields to edit",SUB,13)
                ui.Separator(height=3)
                with ui.HStack(height=35,spacing=6):
                    self.run=button("Run ACT","run",primary=True)
                    self.pause=button("Pause","pause")
                    self.reset=button("Edit / reset","edit")
                self.progress=label("0.00 s",PALE)
                self.grips=label("Grippers    L  --      R  --",PALE)
                self.result=label("Target    X 205   Y -272 mm    /    < 5 mm",SUB,14)
                ui.Separator(height=3)
                with ui.HStack(height=26,spacing=4):
                    for name,key in (("Front","Close up"),("Wide","Wide"),("Top","Overhead"),
                                     ("Left wrist","Left wrist"),("Right wrist","Right wrist")):
                        button(name,"view:"+key)
        self.stage("LOADING","Loading ACT weights...")

    def field(self,name,lo,hi,step):
        ui.Label(name,width=34 if len(name)>1 else 16)
        field=ui.FloatDrag(min=lo,max=hi,step=step,format="%.1f")
        field.model.add_value_changed_fn(self.changed)
        self.fields.append(field)
        self.edits.append(field)

    def changed(self,_):
        if not self.setting:
            self.pending=True

    def values(self):
        return [field.model.as_float for field in self.fields]

    def set_values(self,pose):
        self.setting=True
        try:
            for field,v in zip(self.fields,pose):
                field.model.set_value(float(v))
        finally:
            self.setting=False
            self.pending=False

    def press(self,key):
        self.request=key

    def stage(self,state,text):
        self.mode.text=state
        self.status.text=text
        self.pause.enabled=state in ("RUNNING","PAUSED")
        self.pause.text="Resume" if state=="PAUSED" else "Pause"
        self.run.enabled=state in ("EDIT","FINISHED")
        self.run.text="Run again" if state=="FINISHED" else "Run ACT"
        self.reset.enabled=state!="LOADING"
        for widget in self.edits: widget.enabled=state=="EDIT"

    def show_result(self,text,ok):
        self.result.text=text
        self.result.style={"color":TEAL if ok else WARN,"font_size":14}
