import time
import spidev
import RPi.GPIO as GPIO

# Pinout (BCM numbering)
DC_PIN = 25
RST_PIN = 24

WIDTH = 240
HEIGHT = 320

# Setup GPIO
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)
GPIO.setup(DC_PIN, GPIO.OUT)
GPIO.setup(RST_PIN, GPIO.OUT)

# Setup SPI0 CE0 (GPIO 8)
spi = spidev.SpiDev()
spi.open(0, 0)
spi.max_speed_hz = 2_000_000  # 2 MHz for clean breadboard/jumper edges (step up later)
spi.mode = 3                  # If blank, try 3

def cmd(c):
    GPIO.output(DC_PIN, GPIO.LOW)
    spi.writebytes([c])

def data(d):
    GPIO.output(DC_PIN, GPIO.HIGH)
    if isinstance(d, int):
        spi.writebytes([d])
    else:
        # Chunk writes to stay under Linux spidev's 4096-byte buffer limit
        for i in range(0, len(d), 4096):
            spi.writebytes2(d[i:i+4096])

def reset():
    GPIO.output(RST_PIN, GPIO.HIGH)
    time.sleep(0.05)
    GPIO.output(RST_PIN, GPIO.LOW)
    time.sleep(0.05)
    GPIO.output(RST_PIN, GPIO.HIGH)
    time.sleep(0.12)

def init_gc9307():
    reset()
    cmd(0xFE)
    cmd(0xEF)

    cmd(0x36); data(0x48)        # MADCTL: MX + BGR order (change 0x48 <-> 0x40 if R/B swapped)
    cmd(0x55); data(0x05)        # 16-bit RGB565 (some GC9307 variants accept 0x05 or 0x55)

    cmd(0x86); data(0x98)
    cmd(0x89); data(0x03)
    cmd(0x8B); data(0x80)
    cmd(0x8D); data(0x33)
    cmd(0x8E); data(0x0F)

    cmd(0xE8); data([0x12, 0x00])
    cmd(0xC3); data(0x1D)
    cmd(0xC4); data(0x1D)
    cmd(0xC9); data(0x0F)

    cmd(0xFF); data(0x62)
    cmd(0x99); data(0x3E)
    cmd(0x9D); data(0x4B)
    cmd(0x98); data(0x3E)
    cmd(0x9C); data(0x4B)

    cmd(0xF0); data([0x49, 0x0B, 0x09, 0x08, 0x06, 0x2E])
    cmd(0xF2); data([0x49, 0x0B, 0x09, 0x08, 0x06, 0x2E])
    cmd(0xF1); data([0x45, 0x92, 0x93, 0x2B, 0x31, 0x6F])
    cmd(0xF3); data([0x45, 0x92, 0x93, 0x2B, 0x31, 0x6F])

    cmd(0x35); data(0x00)        # TE on
    cmd(0x21)                    # Display Inversion ON (standard for IPS; try 0x20 if inverted)
    cmd(0x11)                    # Sleep Out
    time.sleep(0.12)
    cmd(0x29)                    # Display ON
    time.sleep(0.05)

def set_window(x0, y0, x1, y1):
    cmd(0x2A)          # Column Address Set
    data([x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF])
    cmd(0x2B)          # Row Address Set
    data([y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF])
    cmd(0x2C)          # Memory Write

def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)

def fill_screen(color):
    hi, lo = (color >> 8) & 0xFF, color & 0xFF
    buf = bytes([hi, lo]) * (WIDTH * HEIGHT)
    set_window(0, 0, WIDTH - 1, HEIGHT - 1)
    data(buf)

def draw_pipboy_grid():
    buf = bytearray(WIDTH * HEIGHT * 2)
    bg_hi, bg_lo = 0x00, 0x00
    fg = rgb565(0x18, 0xFF, 0x62)
    fg_hi, fg_lo = (fg >> 8) & 0xFF, fg & 0xFF

    for y in range(HEIGHT):
        for x in range(WIDTH):
            idx = (y * WIDTH + x) * 2
            # 40px grid + border + center crosshair
            if (x % 40 == 0 or y % 40 == 0 or
                x == WIDTH - 1 or y == HEIGHT - 1 or
                x == WIDTH // 2 or y == HEIGHT // 2):
                buf[idx], buf[idx + 1] = fg_hi, fg_lo
            else:
                buf[idx], buf[idx + 1] = bg_hi, bg_lo

    set_window(0, 0, WIDTH - 1, HEIGHT - 1)
    data(buf)

try:
    print("Initializing GC9307 (full vendor init)...")
    init_gc9307()

    colors = [
        ("RED",   rgb565(255, 0, 0)),
        ("GREEN", rgb565(0, 255, 0)),
        ("BLUE",  rgb565(0, 0, 255)),
        ("WHITE", rgb565(255, 255, 255)),
        ("BLACK", rgb565(0, 0, 0)),
    ]
    for name, c in colors:
        t0 = time.perf_counter()
        fill_screen(c)
        dt = (time.perf_counter() - t0) * 1000
        print(f"Filled {name:<5} in {dt:.1f} ms (~{1000/dt:.1f} FPS)")
        time.sleep(0.5)

    print("Drawing Pip-Boy green test grid...")
    draw_pipboy_grid()
    print("Done! Press Ctrl+C to exit.")
    while True:
        time.sleep(1)

except KeyboardInterrupt:
    pass
finally:
    spi.close()
    GPIO.cleanup()