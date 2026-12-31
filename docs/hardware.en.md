# Running the same binary on different devices

[日本語](hardware.md)

A port is compatible if the same instruction sequence and input produce the same response and state. Each CPU architecture needs a [SUBLEQ executor](../adapters/arch/), and each board needs its own boot and I/O routines. All ports share the same rules for [cell width, byte order, branching, and error handling](subleq-os.en.md#binary-format).

## Tab5 LCD build

On the M5Stack Tab5’s ESP32-P4, the standard ESP-IDF build runs the SUBLEQ startup check. In the separately built [LCD sample](../samples/README.en.md), the RV32I executor calls components for touch input, application logic, and rendering. Machine code handles device registers. SUBLEQ interprets coordinates and decides what to display.

In the [USB chat terminal (Japanese)](../adapters/boards/tab5/README.md#usb-チャット端末) used for development, SUBLEQ on the Tab5 controls how the terminal sends questions and accepts responses. The model runs in llama.cpp on a PC connected over USB.

[Build and flash the image (Japanese)](../adapters/boards/tab5/README.md#液晶とタッチのバイナリ版) · [Automated input tests on an earlier LCD build (Japanese)](../samples/tests/fixtures/tab5/README.md)

## Arduino UNO Q boot path

U-Boot’s UEFI implementation launches the [standard `xos.efi` build (Japanese)](../adapters/boards/uno-q/README.md). It checks SUBLEQ arithmetic and branching, then returns the result to UEFI. Boot Services remain active. We document tests of direct GPIO connections and custom drivers separately.

### Using a development UNO Q

Keep Debian as the default boot option on the development board so you can repeatedly install updates and retrieve logs over USB-C. Linux does not boot while xangiOS is running. The design for the finished product excludes Debian.

1. While Debian is running, transfer the test EFI application and input over USB. Keep the Debian boot entry and verify that the test entry is selected for the next boot only.
2. Reboot to run xangiOS directly from UEFI. The automated test EFI application writes the responses to the boot partition and reboots the board. Debian’s ADB is unavailable during the test. Make sure you can power-cycle the board to return to Debian if it stops responding.
3. Verify that Debian has booted and the USB connection is back. Match the responses against the inputs for this test run, then remove only the files and boot entries added for the test.

The test requires a boot manager that can limit the number of boots and an EFI application for automated testing. The standard build neither records responses nor reboots the board.

[Board-specific instructions (Japanese)](../adapters/boards/uno-q/README.md)

## DGX Spark development guest

The [boot procedure (Japanese)](../adapters/boards/spark/README.md) uses KVM on Linux. An Arm64 guest completes the standard startup check and then runs SUBLEQ inference. In the GPU configuration, the guest requests parallel execution, and the host’s CUDA executor processes the parallel sections of the same SUBLEQ instruction table. The guest has read-only access to the weights and the instruction table. We have yet to verify whether the system can boot directly from firmware without a host.

## Running the same binary on a custom CPU

A port to another Arm board can reuse the executor. To run SUBLEQ directly on an FPGA, implement subtraction, conditional branching, normal termination, and error termination in hardware. In both cases, compare the reason for termination and all 24 cells with the software implementation.

When considering a specialized instruction, compare it with an equivalent sequence of existing instructions. Weigh speed, power consumption, circuit size, and the effort required to verify that both versions produce the same result.
