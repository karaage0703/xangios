# Arm64 QEMU virt tests

[日本語](README.md) · [Development guide](../README.en.md)

## Direct boot

Run these commands at the repository root with Clang, the GNU AArch64 linker and QEMU. The guest boots the [ELF entry](virt.S) directly, without a disk, OS or network.

```sh
sh tools/build-virt.sh xos.elf
qemu-system-aarch64 -M virt -cpu cortex-a53 -nodefaults -display none \
  -serial stdio -monitor none -nic none -kernel xos.elf
```

The [boot check](virt.c) runs one SUBLEQ program, prints `!` on failure and powers off. Success is silent. The [tests](../../tests/test_virt.py) check both outcomes.

## One operation per boot

The [host](../host/qemu.py) supplies a single 4 KiB slot and 24 cells to [probe.bin](probe.bin). The [portability tests](../../tests/test_portability.py) compare the results with both CPU emulators. Keep these images off physical boards.
