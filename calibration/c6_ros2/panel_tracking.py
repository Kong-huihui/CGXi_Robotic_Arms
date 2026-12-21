"""Display-only, relative to the current grip. Never publishes control data."""
import math
import numpy as np
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QColor, QPainter, QPen, QFont, QPainterPath
from PyQt5.QtWidgets import QWidget, QSizePolicy

SERIES = (("raw", "手柄", "#e5b66d"), ("target", "目标", "#83aaff"), ("actual", "反馈", "#57e4c1"))


def latest_grip(rows):
    result = []
    for row in reversed(rows):
        point = row.get("tracking")
        if not point:
            if result:
                break
            continue
        if result and (result[-1][1]["grip_id"] != point["grip_id"] or
                       not 0 < result[-1][0]-row["started"] <= .25):
            break
        result.append((row["started"], point))
        if result[0][0]-result[-1][0] >= 6:
            break
    return result[::-1]


def delay_ms(samples, unit):
    """Best time shift of the 3D target vector over the trailing 1.5 s.
    Suppress estimates on short, static, ambiguous or poorly matched traces.
    """
    if len(samples) < 12 or samples[-1][0]-samples[0][0] < 2.5:
        return None
    t = np.array([s[0] for s in samples])
    t -= t[-1]
    grid = np.arange(-100, 1)*.025
    def series(key):
        data = np.array([s[1][key+"_"+unit] for s in samples])
        return np.stack([np.interp(grid, t, axis) for axis in data.T], axis=1)
    goal = series("target")
    actual = series("actual")[-61:]
    if unit == "deg" and max(np.linalg.norm(a, axis=1).max() for a in (goal,actual)) >= 175:
        return None
    variance = np.var(actual, axis=0).sum()
    if variance < (1. if unit == "mm" else .25):
        return None
    windows = np.lib.stride_tricks.sliding_window_view(goal, 61, axis=0)
    costs = np.mean(np.sum((windows[::-1]-actual.T)**2, axis=1), axis=1)
    best = int(costs.argmin())
    if best == 40 or costs[best] > variance*.5:
        return None
    if min(costs[abs(np.arange(41)-best) >= 5]) <= costs[best]+.005*variance:
        return None
    return best*25


class Scope(QWidget):
    def __init__(self, unit):
        super().__init__()
        self.unit = unit
        self.setMinimumSize(425, 108)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.cursor = None
        self.data = []

    def set_data(self, samples, axis):
        self.data = []
        for t, sample in samples:
            vectors = [sample[key+"_"+self.unit] for key,_,_ in SERIES]
            self.data.append((t-samples[-1][0], [v[axis] if axis >= 0 else math.hypot(*v) for v in vectors]))
        self.signed = axis >= 0
        self.update()

    def mouseMoveEvent(self, event):
        self.cursor = event.x()
        self.update()

    def leaveEvent(self, event):
        self.cursor = None
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(QFont("DejaVu Sans Mono", 9))
        x,y,w,h = 51,10,self.width()-72,self.height()-34
        peak = max([10. if self.unit=="mm" else 2.] + [abs(v) for _,point in self.data for v in point])
        step = 10**math.floor(math.log10(peak))
        top = math.ceil(peak/step*2)*step/2
        low = -top if self.signed else 0
        def xy(dt,value):
            return QPointF(x+w*(1+dt/6),y+h*(top-value)/(top-low))
        p.fillRect(QRectF(x,y,w,h),QColor("#101923"))
        for j in range(7):
            xx = x+w*j/6
            p.setPen(QColor("#263541"))
            p.drawLine(QPointF(xx,y),QPointF(xx,y+h))
            p.setPen(QColor("#94a7ba"))
            p.drawText(QRectF(xx-22,y+h+3,44,18),Qt.AlignCenter,f"{j-6} s")
        for j in range(3):
            val = top-(top-low)*j/2
            yy = y+j*h/2
            p.setPen(QColor("#405363" if val==0 else "#2b3947"))
            p.drawLine(QPointF(x,yy),QPointF(x+w,yy))
            p.setPen(QColor("#94a7ba"))
            p.drawText(QRectF(0,yy-9,x-8,18),Qt.AlignRight|Qt.AlignVCenter,f"{val:g}")
        if not self.data:
            p.setFont(QFont("Noto Sans CJK SC",10))
            p.setPen(QColor("#9daebf"))
            p.drawText(QRectF(x,y,w,h),Qt.AlignCenter,"等待本次握持的对比数据")
            return
        p.save()
        p.setClipRect(QRectF(x-2,y-4,w+7,h+8))
        for i,(_,_,color) in enumerate(SERIES):
            path=QPainterPath()
            for j,(dt,vs) in enumerate(self.data):
                pt=xy(dt,vs[i])
                (path.lineTo if j else path.moveTo)(pt)
            pen=QPen(QColor(color),2 if i==2 else 1.6)
            if i==1:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.setBrush(QColor(color))
            p.drawEllipse(pt,2.2,2.2)
        p.restore()
        if self.cursor is not None:
            dt,values=min(self.data,key=lambda r:abs(xy(r[0],0).x()-self.cursor))
            xx=xy(dt,0).x()
            p.setPen(QColor("#b4c4d4"))
            p.drawLine(QPointF(xx,y),QPointF(xx,y+h))
            bx=xx+10 if xx<x+w-165 else xx-155
            p.fillRect(QRectF(bx,y,148,82),QColor("#243344"))
            p.drawText(QPointF(bx+9,y+16),f"{dt:+.2f} s")
            p.setFont(QFont("Noto Sans CJK SC",9))
            for i,(_,title,color) in enumerate(SERIES):
                p.setPen(QColor(color))
                p.drawText(QPointF(bx+9,y+35+19*i),f"{title}    {values[i]:+.2f} {'mm' if self.unit=='mm' else '°'}")
