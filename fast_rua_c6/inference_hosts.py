"""Inference targets shared by the desktop control panel and simulation CLI."""
from typing import NamedTuple


class Server(NamedTuple):
    host: str
    root: str
    gpu: int


H100 = Server("219.223.251.229", "/home/ysy/CGxi", 1)
RTX = Server("yuzhuo@10.249.26.199", "/home/data/yuzhuo/CGxi", 0)


def simulation_server(host):
    return RTX if host in (RTX.host, RTX.host.split("@")[1]) else H100
