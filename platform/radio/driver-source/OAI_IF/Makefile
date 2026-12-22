# SPDX-License-Identifier: BSD-3-Clause
# Copyright(c) 2010-2014 Intel Corporation

# binary name
APP = libdpdkrf.so
TARGET := main
SRCS-APP := ../dpdkrf_lib.c ../drv_if.c oai_if.c
SRCS :=  main.c  # udp_server.c
#SRCS := upgrade.c dpdkrf.c

# Build using pkg-config variables if possible
ifeq ($(shell pkg-config --exists libdpdk && echo 0),0)

all: $(APP) $(TARGET)

PKGCONF=pkg-config --define-prefix

# 可选：make PYTHON_GUI=1 时加 -DPYTHON_GUI（sweep/antenna 频率确认逻辑在 drv_if.c 的 #ifdef PYTHON_GUI 内）
ifdef PYTHON_GUI
GUI_CFLAGS = -DPYTHON_GUI
endif

CFLAGS_app += -O2 $(shell $(PKGCONF) --cflags libdpdk) -DALLOW_EXPERIMENTAL_API $(GUI_CFLAGS) -pthread -shared -fPIC
CFLAGS_t = -O2 $(shell $(PKGCONF) --cflags libdpdk) -DALLOW_EXPERIMENTAL_API $(GUI_CFLAGS) -pthread -L . -lm -ldpdkrf -Wl,-rpath=./

LDFLAGS = $(shell $(PKGCONF) --libs libdpdk)

INCLUDES = -I. -I..

$(APP): $(SRCS-APP) Makefile
	$(CC) $(CFLAGS_app) $(INCLUDES) $(SRCS-APP) -o $@ $(LDFLAGS)  

$(TARGET) : $(SRCS) 
	$(CC) $(INCLUDES) $(SRCS) $(LDFLAGS) $(CFLAGS_t) -o $@  


# build:
# 	@mkdir -p $@

.PHONY: clean
clean:
	rm -f ./$(TARGET) ./$(APP)
endif
# Verified AVX2 migration hosts; appended after generic pkg-config CPU selection.
CFLAGS_app += -march=haswell
