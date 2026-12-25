import time, spidev, RPi.GPIO as GPIO

DC, RST = 25, 24
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)
GPIO.setup([DC, RST], GPIO.OUT)

# Hardware reset (>10 us low per datasheet)
GPIO.output(RST, GPIO.LOW)
time.sleep(0.05)
GPIO.output(RST, GPIO.HIGH)
time.sleep(0.12)

spi = spidev.SpiDev()
spi.open(0, 0)
spi.max_speed_hz = 1_000_000
spi.mode = 0

def read_reg(reg, count=4):
    GPIO.output(DC, GPIO.LOW)
    spi.xfer2([reg])
    GPIO.output(DC, GPIO.HIGH)
    return spi.readbytes(count)

print("RDID (0x04):", [hex(b) for b in read_reg(0x04, 4)])
print("RDDST (0x09):", [hex(b) for b in read_reg(0x09, 5)])
GPIO.cleanup()