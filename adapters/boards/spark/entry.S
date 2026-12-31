// AArch64 EL1h, masked interrupts. All CPUs share the same identity map.
// x0 = boot page, x1 = lane, x2 = lane count. Fresh RAM is zero at reset.
#include "layout.h"
.section .text.reset,"ax"
.global _start
_start:
    adr x3, vectors
    msr vbar_el1, x3
    ldr x3, =XOS_MAIL
    sub x3, x3, x1, lsl #XOS_STACK_SHIFT
    mov sp, x3
    adr x3, map
    msr ttbr0_el1, x3
    mov x3, #0xff00
    msr mair_el1, x3
    // 39-bit VA, 40-bit PA, inner shareable, WBWA, 4KiB, TTBR1 disabled
    ldr x3, =0x200803519
    msr tcr_el1, x3
    isb
    tlbi vmalle1
    dsb ish
    isb
    mrs x3, sctlr_el1
    orr x3, x3, #1
    orr x3, x3, #4
    orr x3, x3, #4096
    msr sctlr_el1, x3
    isb
    bl xos_board
trap:
    mrs x3, esr_el1
    orr w3, w3, #0x80000000
    mov x4, #XOS_STOP
    str w3, [x4]
    b trap
.ltorg
.balign 2048
vectors:
.rept 16
    b trap
    .balign 128
.endr
.balign 4096
map:
    .quad 0x0060000000000401
    .quad 0x40000705
.set block,2
.rept 510
    .quad (block << 30) | 0x0060000000000705
    .set block,block+1
.endr
