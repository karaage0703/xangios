// Return the power-on test status to UEFI without opening the console.
#include "ports.h"

typedef unsigned long long word;
struct system;

word efi_main(void *image, struct system *system) {
    (void)image;
    (void)system;
    return xos_start() ? (1ULL << 63) | 7 : 0;  // EFI_DEVICE_ERROR or EFI_SUCCESS
}
