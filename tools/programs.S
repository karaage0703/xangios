#ifdef _WIN32
.section .rdata,"dr"
#else
.section .rodata.xos,"a"
#endif
.balign 4
.global xos_table
xos_table:
    // XSQT v1 with one self-test. Exercise positive fall-through, negative
    // and zero branches, then subtraction of a negative operand.
    .ascii "XSQT"
    .long 1, 1
    .long 20, 40
    .long 6
    .short 0, 1, 6       // 5 - 3 = 2
    .short 0, 1, 3       // 2 - 3 = -1, skip the next instruction
    .short 0, 0, 6       // unreachable
    .short 2, 2, 5       // 1 - 1 = 0, skip the next instruction
    .short 1, 1, 6       // unreachable
    .short 1, 0, 6       // 3 - (-1) = 4
.global xos_end
xos_end:

#ifdef XOS_ARCADE
.macro slot name, path
.global \name
\name:
    .incbin "\path"
    .if (. - \name) != 4096
    .error "Expected a 4096-byte SUBLEQ program"
    .endif
.endm

slot app_lights, samples/apps/lights.bin
slot app_lines, samples/apps/lines.bin
slot app_rise, samples/apps/rise.bin
#endif
