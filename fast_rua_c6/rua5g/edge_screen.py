"""Local, read-only display for the PRO 6000. No polling of the model or cameras."""
from collections import deque
from math import isfinite
import sys
import time

from PyQt5.QtCore import Qt, QTimer, QRectF, QPointF, QBuffer, QIODevice
from PyQt5.QtGui import (QColor, QFont, QImageReader, QPainter, QPen, QPixmap)
from PyQt5.QtWidgets import QApplication, QWidget

from demo_bus import Feed


BG, PANEL, BORDER = '#0a121d', '#121f30', '#26394d'
WHITE, SECONDARY, MUTED = '#f1f6fb', '#bdcde1', '#91a9c1'
TEAL, BLUE, AMBER, RED = '#61e4c4', '#71b7ff', '#ffc078', '#ff9285'
PATHS = {'5g': '自建 5G', 'ssh': 'Wi-Fi SSH'}
WIDTH, HEIGHT = 1600, 900
EMPTY = '—'


def number(value):
    if isinstance(value, (int, float)) and isfinite(value) and value >= 0:
        return value
    return None


def size_text(value):
    if number(value) is None:
        return EMPTY
    if value < 1000:
        return f'{value:.0f} B'
    if value < 1_000_000:
        return f'{value / 1000:.2f} KB' if value < 10_000 else f'{value / 1000:.1f} KB'
    return f'{value / 1_000_000:.2f} MB'


def decode_frame(blob):
    """Decode once, only in the monitor process. Keep the latest pair in memory."""
    if not isinstance(blob, (bytes, bytearray)) or not 0 < len(blob) <= 16 * 1024**2:
        return None
    buf = QBuffer()
    buf.setData(bytes(blob))
    buf.open(QIODevice.ReadOnly)
    reader = QImageReader(buf, b'JPEG')
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 12_000_000:
        return None
    img = reader.read()
    return None if img.isNull() else QPixmap.fromImage(img)


def block(p, x, y, w, h, fill=PANEL, radius=14, border=BORDER):
    p.setBrush(QColor(fill))
    p.setPen(QPen(QColor(border), 1) if border else Qt.NoPen)
    p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)


def text(p, x, y, w, h, value, px=20, color=WHITE, bold=False, right=False, mono=False, center=False):
    f = QFont('DejaVu Sans Mono' if mono else 'Noto Sans CJK SC')
    f.setPixelSize(px)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    p.setFont(f)
    p.setPen(QColor(color))
    align = Qt.AlignHCenter if center else (Qt.AlignRight if right else Qt.AlignLeft)
    s = p.fontMetrics().elidedText(str(value), Qt.ElideRight, int(w))
    p.drawText(QRectF(x, y, w, h), Qt.AlignVCenter | align | Qt.TextSingleLine, s)


def line(p, x, y, x2, y2, color=BORDER, width=1):
    p.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x, y), QPointF(x2, y2))


def dot(p, x, y, radius, color):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(x, y), radius, radius)


class EdgeScreen(QWidget):
    """Receive non-blocking local events. F11 toggles full screen, Esc exits it."""
    def __init__(self, feed=None):
        super().__init__()
        self.setWindowTitle('网联具身智能  /  边缘推理    ·    RTX PRO 6000')
        self.setMinimumSize(960, 540)
        self.resize(1440, 810)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.feed = feed if feed is not None else Feed('edge')
        self.closed = self.feed_error = False
        self.session = None
        self.retired = deque(maxlen=16)
        self.last_sample = -1.
        self.gpu_value = None
        self.gpu_history = deque(maxlen=60)
        self.clear_session()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)
        self.tick()

    def clear_session(self):
        self.mode, self.iface = '', ''
        self.last_event = self.received_at = 0.
        self.health = None
        self.current = {}
        self.frames = [None, None]
        self.frame_notice = ['等待终端上传图像'] * 2
        self.count = 0
        self.recent = deque(maxlen=30)
        self.seen = deque(maxlen=512)

    def canvas(self):
        scale = min(self.width() / WIDTH, self.height() / HEIGHT)
        return scale, (self.width() - WIDTH * scale) / 2, (self.height() - HEIGHT * scale) / 2

    def invalidate(self, y, height, x=0, width=WIDTH):
        scale, left, top = self.canvas()
        self.update(QRectF(left + x * scale, top + y * scale, width * scale, height * scale).toAlignedRect())

    def accept_event(self, event):
        if not isinstance(event, dict):
            return
        kind = event.get('kind')
        if kind not in ('health', 'input', 'result'):
            return
        request = str(event.get('request') or '')
        if kind != 'health' and not request:
            return
        session = str(event.get('session') or '')
        if session != self.session:
            if session in self.retired:
                return
            if self.session:
                self.retired.append(self.session)
            self.clear_session()
            self.session = session
            self.update()
        elif self.mode and event.get('mode') and event['mode'] != self.mode:
            if kind == 'result':
                return
            self.clear_session()
            self.update()
        now = time.monotonic()
        if kind == 'health':
            before = (self.health, self.mode, self.iface, now - self.last_event > 5)
            self.health = event.get('status')
            self.mode = event.get('mode') or self.mode
            self.iface = event.get('iface') or self.iface
            self.last_event = now
            if before != (self.health, self.mode, self.iface, False):
                self.invalidate(0, 148)
            return
        # The data feed is intentionally lossy. A late result must never be
        # paired with the next request's photographs, even after a reset.
        if request in self.seen:
            if kind != 'result' or self.current.get('request') != request or self.current.get('kind') == 'result':
                return
        else:
            self.count += 1
            self.seen.append(request)
            self.received_at = now
            self.current = {}
            self.frames = [None, None]
            self.frame_notice = ['本轮未收到预览'] * 2
            frames = event.get('frames')
            if kind == 'input' and isinstance(frames, (tuple, list)) and len(frames) == 2:
                self.frames = [decode_frame(data) for data in frames]
                self.frame_notice = ['预览解码失败' if data else '本轮未上传' for data in frames]
            self.recent.append([number(event.get('wire_up')), None])
            self.invalidate(148, 480)
        self.current.update({k: event[k] for k in (
            'kind', 'request', 'status', 'wire_up', 'hits', 'down') if k in event})
        self.mode = event.get('mode') or self.mode
        self.iface = event.get('iface') or self.iface
        self.last_event = now
        if kind == 'result':
            self.health = event.get('status')
            self.recent[-1][1] = number(event.get('down'))
        self.invalidate(0, 148)
        self.invalidate(628, 250, 808, 762)

    def tick(self):
        if self.closed:
            return
        old_error = self.feed_error
        try:
            events = self.feed.drain()
            self.feed_error = False
        except Exception:
            events = ()
            self.feed_error = True
        for event in events or ():
            self.accept_event(event)
        if old_error != self.feed_error:
            self.invalidate(0, 148)
        now = time.monotonic()
        if now - self.last_sample < 0.95:
            return
        self.last_sample = now
        try:
            gpu = self.feed.gpu()
            valid = gpu is not None and len(gpu) == 3 and all(number(v) is not None for v in gpu)
            self.gpu_value = gpu if valid and gpu[0] <= 100 and gpu[2] > 0 else None
        except Exception:
            self.gpu_value = None
        self.gpu_history.append(self.gpu_value[0] if self.gpu_value else None)
        self.invalidate(0, 148)
        self.invalidate(628, 250, 30, 762)

    def status(self, now):
        if self.feed_error:
            return '监测不可用', RED
        if not self.last_event:
            return '等待接入', MUTED
        if self.current.get('kind') == 'input' and now - self.received_at < 15:
            return '推理中', AMBER
        if now - self.last_event > 5:
            return '链路静默', AMBER
        if self.health == 200:
            return '模型在线', TEAL
        if self.health == 502:
            return '等待模型', AMBER
        return '服务未就绪', RED

    def draw_header(self, p, now):
        # A three-node glyph, echoed by the up/down series below.
        for x, y, x2, y2 in ((40, 54, 56, 30), (56, 30, 73, 54), (40, 54, 73, 54)):
            line(p, x, y, x2, y2, '#487492', 3)
        for x, y, color in ((40, 54, BLUE), (56, 30, TEAL), (73, 54, TEAL)):
            dot(p, x, y, 6, color)
        text(p, 96, 10, 202, 62, '网联具身智能', 31, WHITE, True)
        text(p, 302, 10, 24, 62, '/', 30, MUTED)
        text(p, 333, 10, 200, 62, '边缘推理', 31, TEAL, True)
        text(p, 794, 10, 290, 62, 'Fast-RUA 27B', 24, WHITE, True, right=True)
        line(p, 1111, 29, 1111, 55)
        text(p, 1137, 10, 209, 62, 'RTX PRO 6000', 24, SECONDARY, True)
        state, color = self.status(now)
        block(p, 1375, 20, 193, 45, '#172b38', 22, None)
        dot(p, 1403, 42, 5, color)
        text(p, 1424, 18, 128, 47, state, 21, color, True)
        block(p, 32, 81, 1536, 60, '#101e2e', 11)
        text(p, 54, 81, 66, 60, '链路', 19, MUTED)
        path = PATHS.get(self.mode, '待识别')
        text(p, 121, 81, 154, 60, path, 24, TEAL if self.mode == '5g' else BLUE, True)
        if self.iface and self.iface not in (path, 'SSH'):
            text(p, 277, 81, 170, 60, self.iface, 18, SECONDARY, mono=True)
        line(p, 460, 97, 460, 125)
        text(p, 488, 81, 74, 60, '请求', 19, MUTED)
        rid = self.current.get('request', '')
        text(p, 553, 81, 153, 60, rid[-6:].upper() or EMPTY, 29, WHITE, True, mono=True)
        line(p, 707, 97, 707, 125)
        text(p, 736, 81, 110, 60, '会话请求', 19, MUTED)
        text(p, 849, 81, 100, 60, str(self.count), 25, WHITE, True, mono=True)
        age = int(now - self.received_at) if self.received_at else None
        if not rid:
            detail, ink = '双路图像随推理请求更新', SECONDARY
        elif self.current.get('kind') == 'input' and age >= 15:
            detail, ink = '等待回复超时', RED
        elif self.current.get('kind') == 'result' and self.current.get('status') != 200:
            detail, ink = '请求未成功', RED
        else:
            detail = '按请求更新' if age < 10 else '保留上次请求'
            if number(self.current.get('hits')):
                detail = f"复用 {self.current['hits']} 张历史图   ·   " + detail
            ink = SECONDARY if age < 10 else AMBER
        text(p, 954, 81, 590, 60, detail, 19, ink, right=True)

    def draw_camera(self, p, idx):
        x, y = 32 + 778 * idx, 155
        block(p, x, y, 758, 460)
        text(p, x + 18, y, 90, 48, f'CAM 0{idx + 1}', 17, TEAL, True, mono=True)
        line(p, x + 111, y + 14, x + 111, y + 34)
        text(p, x + 130, y, 270, 48, ('横梁相机', '腕部相机')[idx], 21, WHITE, True)
        area = QRectF(x + 12, y + 48, 734, 400)
        block(p, area.x(), area.y(), area.width(), area.height(), '#080f19', 7, None)
        pix = self.frames[idx]
        if pix is not None:
            text(p, x + 494, y, 245, 48, f'{pix.width()} × {pix.height()}', 17, MUTED, right=True, mono=True)
            ratio = min(area.width() / pix.width(), area.height() / pix.height())
            box = QRectF(0, 0, pix.width() * ratio, pix.height() * ratio)
            box.moveCenter(area.center())
            p.drawPixmap(box, pix, QRectF(pix.rect()))
            return
        mid, cy = area.center().x(), area.center().y() - 32
        # Quiet framing guides distinguish a missing feed from a blank image.
        for sx in (-1, 1):
            for sy in (-1, 1):
                cx, top = mid + sx * 42, cy + sy * 28
                line(p, cx, top, cx - sx * 14, top, '#3c5f7e', 3)
                line(p, cx, top, cx, top - sy * 14, '#3c5f7e', 3)
        line(p, mid - 9, cy, mid + 9, cy, '#577c98', 2)
        line(p, mid, cy - 9, mid, cy + 9, '#577c98', 2)
        text(p, x + 25, cy + 45, 708, 44, self.frame_notice[idx], 23, MUTED, center=True)

    def draw_gpu(self, p):
        block(p, 32, 630, 758, 246)
        line(p, 411, 653, 411, 853)
        text(p, 55, 648, 180, 35, 'GPU 利用率', 21, SECONDARY, True)
        text(p, 246, 648, 142, 35, '近 60 秒', 17, MUTED, right=True)
        gpu = self.gpu_value
        text(p, 55, 687, 333, 55, f'{gpu[0]:.0f}%' if gpu else EMPTY,
             38, TEAL, True, mono=True)
        for y in (764, 808, 852):
            line(p, 55, y, 388, y, '#26394d')
        prev = None
        for i, sample in enumerate(reversed(self.gpu_history)):
            if sample is None:
                prev = None
                continue
            x, y = 388 - 333 * i / 59, 852 - 88 * sample / 100
            if prev is not None:
                line(p, prev[0], prev[1], x, y, TEAL, 2.5)
            if i == 0:
                dot(p, x, y, 4, TEAL)
            prev = (x, y)
        text(p, 434, 648, 170, 35, '显存占用', 21, SECONDARY, True)
        if not gpu:
            text(p, 434, 687, 333, 55, EMPTY, 38, BLUE, True, mono=True)
            text(p, 434, 781, 333, 44, '等待 GPU 数据', 18, MUTED, center=True)
            return
        _, used, total = gpu
        ratio = min(1, used / total)
        text(p, 604, 648, 163, 35, f'{ratio:.1%}', 19, BLUE, True, right=True, mono=True)
        text(p, 434, 687, 333, 55, f'{used / 1024:.1f} GiB', 38, BLUE, True, mono=True)
        block(p, 434, 768, 333, 13, '#273c53', 6, None)
        if ratio > 0:
            block(p, 434, 768, 333 * ratio, 13, BLUE, 6, None)
        text(p, 434, 793, 333, 31, '显存总量', 18, MUTED)
        text(p, 564, 793, 203, 31, f'{total / 1024:.1f} GiB', 18, SECONDARY, right=True, mono=True)
        text(p, 434, 827, 333, 31, '剩余显存', 18, MUTED)
        text(p, 564, 827, 203, 31, f'{max(0, total - used) / 1024:.1f} GiB', 18, SECONDARY,
             right=True, mono=True)

    def draw_traffic(self, p):
        block(p, 810, 630, 758, 246)
        line(p, 1189, 653, 1189, 853)
        for idx, (title, field, color) in enumerate([('上行正文', 'wire_up', TEAL),
                                                     ('下行正文', 'down', BLUE)]):
            x = 833 + 379 * idx
            values = [r[idx] for r in self.recent]
            peak = max((v for v in values if v is not None), default=None)
            text(p, x, 648, 170, 35, title, 21, SECONDARY, True)
            text(p, x + 180, 648, 152, 35, '近 30 次', 17, MUTED, right=True)
            pending = idx == 1 and self.current.get('kind') == 'input'
            value = '···' if pending else size_text(self.current.get(field))
            text(p, x, 687, 332, 55, value, 36, color, True, mono=True)
            for y in (764, 808, 852):
                line(p, x, y, x + 332, y, '#26394d')
            if peak is None:
                text(p, x, 786, 332, 44, '暂无正文数据', 18, MUTED, center=True)
                continue
            for i, value in enumerate(reversed(values)):
                if not value:
                    continue
                h = max(2, 88 * value / peak)
                ink = QColor(color)
                if i:
                    ink.setAlpha(155)
                block(p, x + 324 - i * 11.1, 852 - h, 8, h, ink, 2, None)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), QColor(BG))
            scale, left, top = self.canvas()
            p.translate(left, top)
            p.scale(scale, scale)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            clip = event.region()
            def visible(y, h, x=0, w=WIDTH):
                return clip.intersects(QRectF(left + x * scale, top + y * scale, w * scale, h * scale).toAlignedRect())
            if visible(0, 146):
                self.draw_header(p, time.monotonic())
            if visible(152, 465):
                self.draw_camera(p, 0)
                self.draw_camera(p, 1)
            if visible(628, 250, 30, 762):
                self.draw_gpu(p)
            if visible(628, 250, 808, 762):
                self.draw_traffic(p)
        finally:
            p.end()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F11:
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()
        elif event.key() == Qt.Key_Escape and self.isFullScreen():
            self.showNormal()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        if not self.closed:
            self.closed = True
            self.timer.stop()
            self.feed.close()
        event.accept()


def main():
    app = QApplication([sys.argv[0]])
    screen = EdgeScreen()
    if '--windowed' in sys.argv:
        screen.show()
    else:
        screen.showFullScreen()
    return app.exec_()


if __name__ == '__main__':
    sys.exit(main())
