#ifndef XANGIOS_PORTS_H
#define XANGIOS_PORTS_H

typedef __INT32_TYPE__ xos_cell;
#ifdef __cplusplus
static_assert(__CHAR_BIT__ == 8, "SUBLEQ requires 8-bit bytes");
#else
_Static_assert(__CHAR_BIT__ == 8, "SUBLEQ requires 8-bit bytes");
#endif

/* Immutable aligned XSQT v1, distinct 24-cell scratch area. Discard on error. */
int xos_run_table(const unsigned char *image, __SIZE_TYPE__ size,
                  __UINT32_TYPE__ id, xos_cell cells[24]);

enum xos_transfer_status {
    XOS_TRANSFER_OK = 0, XOS_TRANSFER_ARGUMENT = 1, XOS_TRANSFER_IMAGE = 2,
    XOS_TRANSFER_CONTROL = 3, XOS_TRANSFER_REJECT = 4, XOS_TRANSFER_BOUNDS = 5,
    XOS_TRANSFER_SLOT = 6, XOS_TRANSFER_LIMIT = 7, XOS_TRANSFER_COPY_LIMIT = 8
};

/* Optional transfer driver. Slot zero controls the other entries of an
 * immutable XSQT. Each buffer has words cells, disjoint from all others.
 * A nonzero return leaves ram unchanged. Scratch is always disposable. */
int xos_transfer(const unsigned char *image, __SIZE_TYPE__ size,
                 xos_cell *ram, xos_cell *scratch, __SIZE_TYPE__ words,
                 __UINT32_TYPE__ fuel);

/* For private copies (e.g. a copy-on-write dictionary). Discard on failure. */
int xos_transfer_work(const unsigned char *image, __SIZE_TYPE__ size,
                      xos_cell *work, __SIZE_TYPE__ words, __UINT32_TYPE__ fuel);

/* A root controller may call other complete controllers. Each gets its
 * own 24 registers and a bounded view of the common work area. Images
 * and descriptors remain immutable and disjoint from work. */
struct xos_stage {
    const unsigned char *image;
    __SIZE_TYPE__ size, start, words;
    __UINT32_TYPE__ fuel;
#if __SIZEOF_POINTER__ == 4
    /* A 32-byte stride avoids a compiler runtime multiply on RV32I. */
    __UINT32_TYPE__ reserved[3];
#endif
};

int xos_chain_work(const unsigned char *root, __SIZE_TYPE__ size,
                   xos_cell *work, __SIZE_TYPE__ words, __UINT32_TYPE__ fuel,
                   const struct xos_stage *stages, __SIZE_TYPE__ count);

/* Optional aggregate copy budget shared by the controller and its children.
 * Pass NULL and zero for a standalone controller. On child fuel exhaustion
 * return the negated one-based stage number so the caller can report its limit. */
int xos_app_work(const unsigned char *image, __SIZE_TYPE__ size,
                 xos_cell *work, __SIZE_TYPE__ words, __UINT32_TYPE__ fuel,
                 const struct xos_stage *stages, __SIZE_TYPE__ count, __UINT32_TYPE__ copies);

/* Run one module on private work. On success return the remaining transfer
 * and copy allowances in budget[0] and budget[1]. Keep both outside work. */
int xos_module_work(const unsigned char *image, __SIZE_TYPE__ size,
                    xos_cell *work, __SIZE_TYPE__ words, __UINT32_TYPE__ budget[2]);

/* Execute the shared SUBLEQ power-on test. Zero means success. */
int xos_start(void);

#endif
