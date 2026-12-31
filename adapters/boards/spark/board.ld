ENTRY(_start)
PHDRS { code PT_LOAD FLAGS(5); data PT_LOAD FLAGS(6); }
SECTIONS {
    . = 0x40000000;
    .text : { KEEP(*(.text.reset)) *(.text*) } :code
    .rodata : { *(.rodata*) } :code
    . = ALIGN(4096);
    .data : { *(.data*) } :data
    .bss : { *(.bss*) *(COMMON) } :data
    ASSERT(. <= 0x40200000, "Spark firmware would overlap CPU stacks")
    /DISCARD/ : { *(.comment) *(.eh_frame*) *(.note*) }
}
