#include "catalog.h"
#include <dirent.h>
#include <errno.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>

static bool filename(const char *name)
{
    size_t n = strlen(name);
    if (n < 5 || n >= NAME_BYTES || strcasecmp(name + n - 4, ".bin")) return false;
    n -= 4;
    for (size_t i = 0; i < n; i++) {
        char c = name[i];
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
            (c >= '0' && c <= '9') || (i && (c == '-' || c == '_'))) continue;
        return false;
    }
    if (n == 3 && (!strncasecmp(name, "con", 3) || !strncasecmp(name, "prn", 3) ||
                   !strncasecmp(name, "aux", 3) || !strncasecmp(name, "nul", 3))) return false;
    if (n == 4 && name[3] >= '0' && name[3] <= '9' &&
        (!strncasecmp(name, "com", 3) || !strncasecmp(name, "lpt", 3))) return false;
    return true;
}

#define PATH_BYTES 256
static bool regular(const char *dir, const char *name, char *path)
{
    if (!filename(name)) return false;
    int n = snprintf(path, PATH_BYTES, "%s/%s", dir, name);
    struct stat st;
    // The card is FAT. It has no symlinks and folds case for us.
    return n > 0 && n < PATH_BYTES && !stat(path, &st) && S_ISREG(st.st_mode);
}

bool catalog_page(const char *dir, unsigned skip, catalog_t *out)
{
    *out = (catalog_t){0};
    DIR *stream = opendir(dir);
    if (!stream) return false;
    bool ok = true;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(stream);
        if (!entry) { ok = errno == 0; break; }
        char path[PATH_BYTES];
        if (!regular(dir, entry->d_name, path)) continue;
        if (skip) { skip--; continue; }
        if (out->count == ROWS) { out->more = true; break; }
        strcpy(out->names[out->count++], entry->d_name);
    }
    return !closedir(stream) && ok;
}

package_t catalog_open(const char *dir, const char *name)
{
    char path[PATH_BYTES];
    if (regular(dir, name, path)) {
        FILE *f = fopen(path, "rb");
        if (f) {
            long n = fseek(f, 0, SEEK_END) ? -1 : ftell(f);
            package_t src = {.file = f, .bytes = n > 0 ? (size_t)n : 0};
            if (package_workspace(src)) return src;
            fclose(f);
        }
    }
    return (package_t){0};
}
