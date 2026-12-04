# Native Windows decoder memory reporting

The GramPy candidate based on `a148c5f` (v0.2.3) fixes a Windows import failure that occurred before the decoder opened its IQ input. On Windows the package reads the process peak working set in bytes using psutil. On macOS and Linux it reads and normalizes the operating system's existing `getrusage` counter. The change leaves the decoder, IQ readers and raster conversion intact. Three checkout tests gained Windows-compatible CLI invocations.

## Qualification

- **Mac.** All 273 regular tests passed, including the controlled and received tiers, with zero skips. The source distribution and universal wheel built successfully. The wheel installed into an empty virtualenv, passed `pip check`, and all four console entry points ran. Its Windows dependency marker and a positive native peak observation were verified.
- **Windows.** All 273 regular tests passed with zero skips. The tiers ran separately with 257 checkout-only, seven controlled and nine received tests. The sidecar tests used their real external tools. The installed wheel ran the decoder CLI. A Radiogram scheduled replay appeared in Received and its text and 220×147 picture rendered in Edge.
- **Raspberry Pi.** All 17 selected tests passed, including comparison with the native peak-memory counter and a generated text/picture round trip.

The July 8 WRMI full aircheck produced 27 text items and eight pictures on both platforms. Every text byte and all picture dimensions matched. Four pictures were byte-for-byte equal as RGB8. The other four differed in six of the 834,408 RGB channel values across the complete set. Every differing channel was one level apart. The Mac candidate reproduced every prior Mac text and RGB digest. The reference is the accepted Mac decoder output.

On a 365-second scheduled excerpt, all six text items matched. One of 97,020 RGB channel values was one level apart. Windows reproduced its own exact output with both the Mac-matched NumPy 2.5.1/SciPy 1.18.0 combination and NumPy 2.5.5/SciPy 1.18.1. Input IQ bytes and parsed metadata matched. The cause of the platform difference remains unconfirmed. These results qualify native decode and memory reporting, with exact cross-platform raster equality still open.

The package version remains 0.2.3 for the maintainer's release decision. The separate four-broadcast scoring gate covers decoder-quality changes. This telemetry change was checked against exact text and image data on the full aircheck and scheduled excerpt.

The owned Mac build environments, generated distributions and four completed managed-run directories were removed after verification. Maintained tests use repository fixtures and the existing sidecar. Windows and Pi runs used separate Radiogram-managed qualification scratch.
