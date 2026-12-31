.section .text.xos_run,"ax"
.balign 4
.global xos_run
.type xos_run, @function
xos_run:
    // The legacy API still requires a 4096-byte slot.
    lw a2, 0(a0)
    addi a2, a2, -1
    sltiu a2, a2, 682
    bnez a2, xos_run_checked
    li a0, -1
    ret
.size xos_run, . - xos_run

.global xos_run_checked
.type xos_run_checked, @function
xos_run_checked:
    addi sp, sp, -32
    sw s2, 0(sp)
    sw s3, 4(sp)
    sw s4, 8(sp)
    sw s5, 12(sp)
    sw s6, 16(sp)
    sw s7, 20(sp)
    sw s8, 24(sp)

    // Keep the setup of a2, a3 and s5. The table adapter checks count and
    // length, so skip only the old 4 KiB guard. All relative branches in
    // the loop at +0x18 still target the same instructions.
    .option push
    .option norvc
    .incbin "adapters/arch/rv32i/loop.bin", 0, 0x0c
    .incbin "adapters/arch/rv32i/loop.bin", 0x18, 0x70
    j .Lerror                   // +0x88 replaces EBREAK
    .option pop
    li a0, 0                    // +0x8c normal exit
    j .Lreturn
.Lerror:
    li a0, -1
.Lreturn:
    lw s2, 0(sp)
    lw s3, 4(sp)
    lw s4, 8(sp)
    lw s5, 12(sp)
    lw s6, 16(sp)
    lw s7, 20(sp)
    lw s8, 24(sp)
    addi sp, sp, 32
    ret
.size xos_run_checked, . - xos_run_checked
