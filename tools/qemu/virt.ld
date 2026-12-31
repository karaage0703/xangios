ENTRY(_start)
SECTIONS {
    . = 0x40080000;
    .text : { *(.text.boot) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    /* Keep writable memory off the code page even when .bss is empty. */
    . = ALIGN(0x10000);
    .bss (NOLOAD) : { *(.bss .bss.*) }
    .stack (NOLOAD) : ALIGN(16) {
        . += 16384;
        stack_top = .;
    }
    /DISCARD/ : { *(.comment) *(.note*) }
}
