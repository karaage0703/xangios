#ifndef XOS_SPARK_DEVICE_H
#define XOS_SPARK_DEVICE_H
#include "../../../adapters/boards/spark/layout.h"
#include "../inference/gpu.h"

void xos_attach(struct xos_boot *boot, unsigned char *ram, const Buffer *files, unsigned lanes);
int xos_dispatch(I entry);
#endif
