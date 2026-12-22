#!/bin/bash

modprobe vfio-pci
dpdk-devbind.py -b vfio-pci 01:00.0 01:00.1 
