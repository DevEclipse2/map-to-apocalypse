import spidev
spi = spidev.SpiDev()
spi.open(0, 0)
spi.max_speed_hz = 1_000_000
print([hex(b) for b in spi.xfer2([0xAA, 0x55, 0x12, 0x34])])