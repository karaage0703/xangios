.section .text.boot,"ax"
.global _start
_start:
    msr daifset, #15
    ldr x0, =stack_top
    mov sp, x0
    bl virt_main
    // QEMU virt PSCI SYSTEM_OFF
    mov w0, #8
    movk w0, #0x8400, lsl #16
    hvc #0
1:  wfe
    b 1b
