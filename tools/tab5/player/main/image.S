.section .rodata.xar,"a"
.balign 4
.global xar_start, xar_end
xar_start:
.incbin XANG_IMAGE
xar_end:
#ifdef XANG_REPLAY
.global replay_start, replay_end
replay_start:
.incbin XANG_REPLAY
replay_end:
.byte 0
#endif
