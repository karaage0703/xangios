#ifdef __APPLE__
.section __TEXT,__const
#define ai_image _ai_image
#define ai_end _ai_end
#else
.section .rodata.ai,"a"
#endif
.balign 4
.global ai_image
ai_image:
    .incbin "apps/ai_panel.xsqt"
.global ai_end
ai_end:
