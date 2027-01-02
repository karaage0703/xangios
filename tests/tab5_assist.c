#include <assert.h>
#include "assist.h"

int main(void)
{
    assert(app_name("0") && app_name("A_b-123") && app_name("12345678901234567890123456789012"));
    assert(!app_name("") && !app_name("_a") && !app_name("-") && !app_name("a.bin"));
    assert(!app_name("a/b") && !app_name("123456789012345678901234567890123"));
    unsigned v[5];
#define PC(s) pc_command(s, 0xabc123, 720, 1280, v)
    assert(PC("@PC1 00abc123 4 719 1279 12 34") && v[3] == 12 && v[4] == 34);
    assert(PC("@PC1 00abc123 8 0 0 0 0"));
    assert(!PC("@PC1 00abc124 8 0 0 0 0"));
    assert(!PC("@PC1 00ABC123 8 0 0 0 0"));
    assert(!PC("@PC1 00abc123 8 1 0 0 0"));
    assert(!PC("@PC1 00abc123 2 0 0 0 0"));
    assert(!PC("@PC1 00abc123 4 0 0 720 0"));
    assert(!PC("@PC1 00abc123 5 0 1280 0 0"));
    assert(!PC("@PC1 00abc123 1 0 0 1 0"));
    assert(!PC("@PC1 00abc123 1 4294967296 0 0 0"));
    assert(!PC("@PC1 00abc123 1 -1 0 0 0"));
    assert(!PC("@PC1 00abc123 1 0 0 0 0 "));
    assert(!PC("@PC1 00abc123 1 0 0 0"));
    return 0;
}
