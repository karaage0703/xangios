#include "ports.h"

/* QEMU virt PL011, polling the transmit-full flag. */
#define UART_DR (*(volatile unsigned *)0x09000000)
#define UART_FR (*(volatile unsigned *)0x09000018)

void virt_main(void) {
    if (xos_start()) {
        while (UART_FR & (1u << 5))
            ;
        UART_DR = '!';
    }
}
