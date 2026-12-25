import spidev
spi = spidev.SpiDev()
spi.open(0, 0)
spi.max_speed_hz = 1_000_000
# Read Display ID (0x04) - should return non-zero/non-0xFF bytes if wired properly
print([hex(b) for b in spi.xfer2([0x04, 0x00, 0x00, 0x00])])