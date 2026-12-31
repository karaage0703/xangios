#ifndef XOS_GPU_H
#define XOS_GPU_H
#include "../../../adapters/arch/bank_types.h"

enum { XOS_GPU_DEFAULT = 20480, XOS_GPU_MAX = 65536 };

#ifdef __cplusplus
extern "C" {
#endif
int gpu_start(const Machine *machine, unsigned lanes);
#ifdef XOS_PREDECODE
unsigned gpu_prepare(const Buffer *files, const int *descriptors, unsigned count, size_t budget);
#endif
int gpu_launch(const Machine *machine, const I *initial, I entry);
void gpu_begin_request(void);
void gpu_report(void);
void gpu_cancel(void);
#ifdef __cplusplus
}
#endif
#endif
