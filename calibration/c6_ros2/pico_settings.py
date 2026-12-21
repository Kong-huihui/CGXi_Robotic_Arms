"""Shared control settings for the Qt panel and the isolated ROS process."""
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile


@dataclass(frozen=True)
class Settings:
    translation: int = 50
    rotation: int = 5
    hz: int = 20
    table_aligned: bool = False
    forward_deg: float = 0.
    right_deg: float = 0.

    def __post_init__(self):
        for name, value, low, high in (("translation", self.translation, 0, 100),
                                       ("rotation", self.rotation, 0, 100),
                                       ("hz", self.hz, 1, 30)):
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} must be an integer from {low} to {high}")
        if type(self.table_aligned) is not bool or any(
                type(v) not in (int, float) or not -180 <= v <= 180
                for v in (self.forward_deg, self.right_deg)):
            raise ValueError("方向标定无效，角度范围为 −180° 至 180°")
        if self.table_aligned and math.cos(math.radians(self.forward_deg-self.right_deg)) < .5:
            raise ValueError("请核对前伸和右移的顺序与角度，两方向夹角需在 30° 至 150° 之间")

    @property
    def table_axes_deg(self):
        return (self.forward_deg, self.right_deg) if self.table_aligned else None

    @property
    def period(self):
        return 1. / self.hz

    def arguments(self):
        args = ["--translation-percent", str(self.translation),
                "--rotation-percent", str(self.rotation), "--hz", str(self.hz)]
        if self.table_aligned:
            args.extend(["--table-axes-deg", str(self.forward_deg), str(self.right_deg)])
        return args

    @classmethod
    def load(cls, path):
        if not path.exists():
            return cls()
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or set(data) not in (
                {"translation", "rotation", "hz"}, set(asdict(cls()))):
            raise ValueError("invalid settings file")
        return cls(**data)

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                json.dump(asdict(self), stream, indent=2)
                stream.flush()
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
