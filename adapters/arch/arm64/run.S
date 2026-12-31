.text
.p2align 2
.global xos_run
xos_run:
    // x0 = 4096-byte program, x1 = temporary cells
    ldr w9, [x0]
    sub w2, w9, #1
    cmp w2, #681
    b.hi .Lfailure
    // The table adapter already checked all records including the count.
.global xos_run_checked
xos_run_checked:
    ldr w9, [x0]
    add x8, x0, #4
    mov x10, x1
.Lloop:
    .incbin "adapters/arch/arm64/loop.bin"
    .space 112 - (. - .Lloop)
    mov w0, #0
    ret
    .space 144 - (. - .Lloop)
.Lfailure:
    mov w0, #-1
    ret
