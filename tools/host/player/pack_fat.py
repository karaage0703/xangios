"""Pack a flat player library using ESP-IDF 5.4.4 FatFs (IDF_PATH and host cc)."""

import argparse
import ctypes
import itertools
import os
import re
import stat
import struct
import subprocess
import tempfile
from pathlib import Path

LIMIT = 13 * 1024 * 1024
CLUSTER = 4096
ROOT_ENTRIES = 224  # ESP-IDF f_mkfs limit for FAT12


def check_directory(path):
    for part in (*reversed(path.parents), path):
        if not stat.S_ISDIR(part.lstat().st_mode):
            raise ValueError(f"expected directory without links: {part}")


def check_package(data):
    # Match openPackage's envelope checks. The caller runs the WASM loader.
    if len(data) < 28 or data[:4] != b"XAZ4":
        return False
    size, width, height, prefix = struct.unpack_from("<4I", data, 4)
    if (width, height) not in ((1280, 720), (720, 1280)):
        return False
    if (
        not 28 <= prefix <= min(size, 5 << 20)
        or prefix % 4
        or size % 4
        or size > 1 << 30
    ):
        return False
    pages = (size + 65535) // 65536
    first = 24 + 4 * pages
    if len(data) < first:
        return False
    offsets = struct.unpack_from(f"<{pages + 1}I", data, 20)
    return (
        offsets[0] == first
        and offsets[-1] == len(data)
        and all(0 < b - a <= 65600 for a, b in itertools.pairwise(offsets))
    )


def read_apps(directory):
    check_directory(directory)
    files = {}
    seen = set()
    used = 0
    for path in directory.iterdir():
        name = path.stem
        if (
            path.suffix.lower() != ".bin"
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", name)
            or re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", name.lower())
        ):
            raise ValueError(f"invalid app name: {path.name}")
        if name.lower() in seen:
            raise ValueError(f"ambiguous app name: {name}")
        seen.add(name.lower())
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"expected regular file without links: {path}")
        used += (info.st_size + CLUSTER - 1) // CLUSTER * CLUSTER
        if used > LIMIT or len(files) >= ROOT_ENTRIES:
            raise ValueError("library too large")
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as src:
            current = os.fstat(src.fileno())
            if not os.path.samestat(info, current) or current.st_nlink != 1:
                raise ValueError(f"changed input: {path}")
            data = src.read(info.st_size + 1)
        if len(data) != info.st_size or not check_package(data):
            raise ValueError(f"invalid XAZ4 package: {path.name}")
        files[path.name] = data
    if not files:
        raise ValueError("empty library")
    return files, used


# Single-threaded RAM disk for the same FatFs implementation as the target.
# fatfsgen.py in IDF 5.4.4 lowercases long names.
CONFIG = """
#define CONFIG_FATFS_VOLUME_COUNT 1
#define CONFIG_FATFS_LFN_STACK 1
#define CONFIG_FATFS_MAX_LFN 64
#define CONFIG_FATFS_CODEPAGE 437
#define CONFIG_WL_SECTOR_SIZE 4096
"""

DRIVER = r"""
#include <string.h>
#include <diskio.h>

PARTITION VolToPart[] = {{0, 0}};
static FATFS fs;
static BYTE *disk;
static LBA_t sectors;
static DSTATUS status;

int ff_mutex_create(int v) { return 1; }
void ff_mutex_delete(int v) {}
int ff_mutex_take(int v) { return 1; }
void ff_mutex_give(int v) {}
DWORD get_fattime(void) { return (40u << 25) | (1 << 21) | (1 << 16); }
DSTATUS disk_initialize(BYTE d) { return status; }
DSTATUS disk_status(BYTE d) { return status; }
DRESULT disk_ioctl(BYTE d, BYTE cmd, void *p) {
    if (cmd == GET_SECTOR_COUNT) *(LBA_t *)p = sectors;
    else if (cmd == GET_SECTOR_SIZE) *(WORD *)p = 512;
    else if (cmd != CTRL_SYNC && cmd != CTRL_TRIM) return RES_PARERR;
    return RES_OK;
}
DRESULT disk_read(BYTE d, BYTE *p, LBA_t s, UINT n) {
    if (s >= sectors || n > sectors - s) return RES_PARERR;
    memcpy(p, disk + s*512, n*512);
    return RES_OK;
}
DRESULT disk_write(BYTE d, const BYTE *p, LBA_t s, UINT n) {
    if (s >= sectors || n > sectors - s) return RES_PARERR;
    if (status & STA_PROTECT) return RES_WRPRT;
    memcpy(disk + s*512, p, n*512);
    return RES_OK;
}

int format_disk(BYTE *image, UINT bytes, UINT entries, UINT cluster) {
    BYTE work[4096];
    MKFS_PARM options = {FM_FAT | FM_SFD, 2, 1, entries, cluster};
    disk = image;
    sectors = bytes / 512;
    FRESULT r = f_mkfs("", &options, work, sizeof work);
    return r ? r : f_mount(&fs, "", 1);
}
int put(const char *name, const BYTE *data, UINT size) {
    FIL file;
    UINT n;
    FRESULT r = f_open(&file, name, FA_WRITE | FA_CREATE_NEW);
    if (r) return r;
    r = f_write(&file, data, size, &n);
    if (r || n != size) return FR_DENIED;
    return f_close(&file);
}

static FF_DIR root;
int reopen(void) {
    status = STA_PROTECT;
    FRESULT r = f_mount(&fs, "", 1);
    return r ? r : f_opendir(&root, "/");
}
int verify_next(const char *name, const BYTE *data, UINT size) {
    FILINFO info;
    FIL file;
    BYTE buf[4096];
    if (f_readdir(&root, &info) || strcmp(info.fname, name) || info.fsize != size)
        return 0;
    if (f_open(&file, name, FA_READ)) return 0;
    while (size) {
        UINT n, want = size < sizeof buf ? size : sizeof buf;
        if (f_read(&file, buf, want, &n) || n != want || memcmp(buf, data, n))
            return 0;
        size -= n;
        data += n;
    }
    return f_close(&file) == FR_OK;
}
"""


def build(files, used):
    if not os.getenv("IDF_PATH"):
        raise ValueError("set IDF_PATH to the ESP-IDF 5.4.4 checkout")
    src = Path(os.environ["IDF_PATH"]) / "components/fatfs/src"
    if not (src / "ff.c").is_file():
        raise ValueError(f"missing ESP-IDF FatFs sources: {src}")
    # With 4 KiB clusters even 13 MiB needs only 3328 clusters (FAT12).
    # Boot sector, two FATs of at most 10 sectors each, 14 root sectors.
    size = min(LIMIT, used + 5 * CLUSTER)
    image = ctypes.create_string_buffer(size)
    with tempfile.TemporaryDirectory() as tmp:
        host = Path(tmp)
        (host / "sdkconfig.h").write_text(CONFIG)
        (host / "freertos").mkdir()
        for header in ("FreeRTOS.h", "semphr.h"):
            (host / "freertos" / header).touch()
        lib = host / "fat.so"
        subprocess.run(
            [
                "cc",
                "-shared",
                "-fPIC",
                "-I",
                str(host),
                "-I",
                str(src),
                str(src / "ff.c"),
                str(src / "ffunicode.c"),
                "-x",
                "c",
                "-",
                "-o",
                str(lib),
            ],
            input=DRIVER,
            text=True,
            check=True,
        )
        fat = ctypes.CDLL(str(lib))
        if error := fat.format_disk(image, size, ROOT_ENTRIES, CLUSTER):
            raise ValueError(f"FatFs format failed ({error})")
        for name in sorted(files):
            data = files[name]
            if error := fat.put(name.encode("ascii"), data, len(data)):
                raise ValueError(
                    f"cannot pack {name} (FatFs {error}, check root and disk capacity)"
                )
        if fat.reopen():
            raise ValueError("cannot remount FAT image")
        for name in sorted(files):
            data = files[name]
            if not fat.verify_next(name.encode("ascii"), data, len(data)):
                raise ValueError(f"FAT readback failed: {name}")
    return image.raw


def pack(directory, output):
    files, used = read_apps(directory)
    check_directory(output.parent)
    if output.parent.samefile(directory):
        raise ValueError("output must be outside the library")
    if output.is_symlink() or (
        output.exists() and (not output.is_file() or output.stat().st_nlink != 1)
    ):
        raise ValueError("expected regular output without links")
    image = build(files, used)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        target = Path(tmp) / "image"
        target.write_bytes(image)
        target.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", metavar="DIR", type=Path)
    parser.add_argument("output", metavar="OUTPUT", type=Path)
    args = parser.parse_args()
    try:
        pack(args.directory, args.output)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
