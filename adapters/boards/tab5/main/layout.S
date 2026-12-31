.section .rodata.layout,"a"
.balign 4
.global layout_start
layout_start:
.incbin XOS_LAYOUT
.global layout_end
layout_end:
