# SPDX-License-Identifier: BSD-3-Clause
# Copyright(c) 2010-2014 Intel Corporation

# binary name
APP = libdpdkrf.so
TARGET := main
SRCS-APP := ../dpdkrf_lib.c ../drv_if.c ../dpdkrf.c
SRCS :=  main.c dpdkrf_if.c uiPlot.c rxcali.c
#SRCS := upgrade.c dpdkrf.c

# Build using pkg-config variables if possible
ifeq ($(shell pkg-config --exists libdpdk && echo 0),0)

all: $(APP) $(TARGET)

PKGCONF=pkg-config --define-prefix

CFLAGS_app += -O3 $(shell $(PKGCONF) --cflags libdpdk) -DRF_MODE0 -DALLOW_EXPERIMENTAL_API -pthread -shared -fPIC
CFLAGS_t = -O3 $(shell $(PKGCONF) --cflags libdpdk) -DALLOW_EXPERIMENTAL_API -pthread -L . -lm -ldpdkrf -Wl,-rpath=./

PC_FILE := $(shell $(PKGCONF) --path libdpdk)

LDFLAGS = $(shell $(PKGCONF) --libs libdpdk)

INCLUDES = -I. -I..

$(APP): $(SRCS-APP) Makefile $(PC_FILE) 
	$(CC) $(CFLAGS_app) $(INCLUDES) $(SRCS-APP) -o $@ $(LDFLAGS)  

$(TARGET) : $(SRCS) 
	$(CC) $(INCLUDES) $(SRCS) $(LDFLAGS) $(CFLAGS_t) -o $@  


# build:
# 	@mkdir -p $@

.PHONY: clean
clean:
	rm -f ./$(TARGET)
endif