"""Inference targets shared by the desktop control panel and simulation CLI."""
from typing import NamedTuple


class Server(NamedTuple):
    host: str
    root: str
    gpu: int


H100 = Server("operator@h100.example.invalid", "/home/operator/CGxi", 1)
RTX = Server("operator@rtx.example.invalid", "/srv/robot/CGxi", 0)


def simulation_server(host):
    return RTX if host in (RTX.host, RTX.host.split("@")[1]) else H100
