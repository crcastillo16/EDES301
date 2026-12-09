#!/usr/bin/env python3
"""
---------------------------------------------------------------------------------------------
Non-Racist Pulse Oximeter
---------------------------------------------------------------------------------------------
License:
Copyright 2026 Cristian Castillo

Redistribution and use in source and binary forms, with or without modification, are permitted
provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions 
and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions
and the following disclaimer in the documentation and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or
promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED
WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A 
PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT,
INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF 
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY
OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT 
OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

Please note that this is not a medical device, and is only used as an at-home project. Please do not use this device
or any component of this system for medical practice and decision making. 
------------------------------------------------------------------------------------------------

Use the following hardware components to make a skin-tone-aware pulse oximeter:
    - PocketBeagle
    - TCS34725
    - MAX30102
    - SSD1306 OLED

Requirements:
    - Hardware
        - When not in use: RGB LED on TCS34725 is off and Red LED on MAX301002 is off; screen displays "Ready"
        message
        - When in use: RGB LED on TCS34725 is on in accordance to the countdown displayed on the screen (5 seconds), reading
        the finger of the user to get a scale for their skintone. After the five seconds, the OLED displays a countdown with 
        how long until the finger scans for oxygen values. The Red LED then turns on and scans the oxygen level of the patient,
        displaying their pulse rate and values on the OLED.

Uses:
    - Sense the blood oxygen saturation and pulse rate of a subject. 

"""

import argparse
import json
import math
import os
import subprocess
import sys
import time
from collections import deque

try:
    from smbus2 import SMBus
except ImportError:
    sys.exit("smbus2 is missing. Install it with: pip3 install smbus2")

#-------------------------------------------------------------------------------
# To users who downloaded off Hackster.io: adjust these as needed per your bus
#-------------------------------------------------------------------------------

I2C_BUS = 2                 # I2C2 on the PocketBeagle 
OLED_ADDR = 0x3C            # SSD1306 128x64 OLED I2C address
SAMPLE_RATE_HZ = 100        # MAX30102 sample rate (must match SPO2_CONFIG below)
WINDOW_SECONDS = 4          # how much recent signal each SpO2 estimate uses
LED_CURRENT_REG = 0x24      # MAX30102 LED current, 0.2 mA per step (0x24 ~ 7.2 mA).
FINGER_MIN_IR = 20000       # IR DC level below this means "no finger present"
IR_FULL_SCALE = 262143      # the MAX30102 ADC is 18 bits: 2^18 - 1
REFRESH_SECONDS = 0.5       # how often the live dashboard redraws
WAVE_SECONDS = 3            # how many seconds of pulse waveform the dashboard shows
WAVE_WIDTH = 60             # width of the terminal waveform in characters
WHITE_REF_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "white_reference.json")

ITA_GAIN = 1.0
ITA_OFFSET = 0.0

LED_PIN_NAME = "P2_08"      # header pin the LED pin is wired to
LED_GPIO = 60               # Linux GPIO number of P2_08 (gpio1_28 = 1*32 + 28)
LED_ACTIVE_HIGH = True      # True: HIGH turns the LED on

# ----------------------------------------------------------------------------
# LITERATURE-BASED SKIN-TONE CORRECTION
# ----------------------------------------------------------------------------
BIAS_TABLE = [
    (-45.0, 1.63),
    (-10.0, 0.99),
    ( 19.0, 0.43),
    ( 41.0, 0.00),
]
LOW_SAT_FACTOR = 3.6
LOW_SAT_END = 77.5
HIGH_SAT_START = 92.5

RAW_CURVE = [(0.4, 100.0), (1.0, 85.0), (1.3, 75.0), (1.4, 70.0)]


# ============================================================================
# SSD1306 128x64 I2C OLED DISPLAY (pure smbus2, no external libraries)
# ============================================================================
OLED_FONT = {
    " ": [0x00, 0x00, 0x00, 0x00, 0x00],
    "-": [0x08, 0x08, 0x08, 0x08, 0x08],
    ".": [0x00, 0x60, 0x60, 0x00, 0x00],
    ":": [0x00, 0x36, 0x36, 0x00, 0x00],
    "/": [0x20, 0x10, 0x08, 0x04, 0x02],
    "%": [0x23, 0x13, 0x08, 0x64, 0x62],
    "(": [0x00, 0x1C, 0x22, 0x41, 0x00],
    ")": [0x00, 0x41, 0x22, 0x1C, 0x00],
    "0": [0x3E, 0x51, 0x49, 0x45, 0x3E],
    "1": [0x00, 0x42, 0x7F, 0x40, 0x00],
    "2": [0x42, 0x61, 0x51, 0x49, 0x46],
    "3": [0x21, 0x41, 0x45, 0x4B, 0x31],
    "4": [0x18, 0x14, 0x12, 0x7F, 0x10],
    "5": [0x27, 0x45, 0x45, 0x45, 0x39],
    "6": [0x3C, 0x4A, 0x49, 0x49, 0x30],
    "7": [0x01, 0x71, 0x09, 0x05, 0x03],
    "8": [0x36, 0x49, 0x49, 0x49, 0x36],
    "9": [0x06, 0x49, 0x49, 0x29, 0x1E],
    "A": [0x7E, 0x11, 0x11, 0x11, 0x7E],
    "B": [0x7F, 0x49, 0x49, 0x49, 0x36],
    "C": [0x3E, 0x41, 0x41, 0x41, 0x22],
    "D": [0x7F, 0x41, 0x41, 0x22, 0x1C],
    "E": [0x7F, 0x49, 0x49, 0x49, 0x41],
    "F": [0x7F, 0x09, 0x09, 0x09, 0x01],
    "G": [0x3E, 0x41, 0x49, 0x49, 0x7A],
    "H": [0x7F, 0x08, 0x08, 0x08, 0x7F],
    "I": [0x00, 0x41, 0x7F, 0x41, 0x00],
    "J": [0x20, 0x40, 0x41, 0x3F, 0x01],
    "K": [0x7F, 0x08, 0x14, 0x22, 0x41],
    "L": [0x7F, 0x40, 0x40, 0x40, 0x40],
    "M": [0x7F, 0x02, 0x0C, 0x02, 0x7F],
    "N": [0x7F, 0x04, 0x08, 0x10, 0x7F],
    "O": [0x3E, 0x41, 0x41, 0x41, 0x3E],
    "P": [0x7F, 0x09, 0x09, 0x09, 0x06],
    "R": [0x7F, 0x09, 0x19, 0x29, 0x46],
    "S": [0x46, 0x49, 0x49, 0x49, 0x31],
    "T": [0x01, 0x01, 0x7F, 0x01, 0x01],
    "U": [0x3F, 0x40, 0x40, 0x40, 0x3F],
    "V": [0x1F, 0x20, 0x40, 0x20, 0x1F],
    "W": [0x3F, 0x40, 0x38, 0x40, 0x3F],
    "X": [0x63, 0x14, 0x08, 0x14, 0x63],
    "Y": [0x07, 0x08, 0x70, 0x08, 0x07],
}


class SSD1306:
    def __init__(self, bus, addr=OLED_ADDR):
        self.bus = bus
        self.addr = addr
        self.buffer = [0] * (128 * 8)
        init_cmds = [
            0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40,
            0x8D, 0x14, 0x20, 0x00, 0xA1, 0xC8, 0xDA, 0x12,
            0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0xAF
        ]
        for c in init_cmds:
            self.bus.write_byte_data(self.addr, 0x00, c)

    def clear(self):
        self.buffer = [0] * (128 * 8)

    def text(self, string, x, page):
        """Draw text at horizontal pixel x (0..127) and row page (0..7)."""
        if not (0 <= page < 8):
            return
        cursor = x
        for ch in string.upper():
            glyph = OLED_FONT.get(ch, OLED_FONT[" "])
            for col in glyph:
                if cursor < 128:
                    self.buffer[page * 128 + cursor] = col
                cursor += 1
            if cursor < 128:
                self.buffer[page * 128 + cursor] = 0x00
                cursor += 1

    def draw_wave(self, ir_samples, seconds=WAVE_SECONDS):
        """Draw a 16-pixel-tall pulse waveform across pages 6 and 7 (y=48..63)."""
        n = int(SAMPLE_RATE_HZ * seconds)
        seg = list(ir_samples)[-n:]
        if len(seg) < n // 2:
            return
        seg = [-v for v in detrend(moving_average(seg, 5))]
        cols = []
        step = len(seg) / 128.0
        for c in range(128):
            a = int(c * step)
            b = max(a + 1, int((c + 1) * step))
            chunk = seg[a:b]
            cols.append(sum(chunk) / len(chunk))
        lo, hi = min(cols), max(cols)
        if hi - lo < 1e-9:
            return
        prev_y = None
        for x, v in enumerate(cols):
            # Map to y = 63 (bottom) .. 48 (top of 2-page wave band)
            y = 63 - int(round((v - lo) / (hi - lo) * 15))
            y0, y1 = (y, y) if prev_y is None else (min(y, prev_y), max(y, prev_y))
            for py in range(y0, y1 + 1):
                page = py // 8
                bit = 1 << (py % 8)
                self.buffer[page * 128 + x] |= bit
            prev_y = y

    def show(self):
        for page in range(8):
            self.bus.write_byte_data(self.addr, 0x00, 0xB0 + page)
            self.bus.write_byte_data(self.addr, 0x00, 0x00)
            self.bus.write_byte_data(self.addr, 0x00, 0x10)
            start = page * 128
            for offset in range(0, 128, 32):
                chunk = self.buffer[start + offset : start + offset + 32]
                self.bus.write_i2c_block_data(self.addr, 0x40, chunk)


class DummyOled:
    """Fallback if OLED is disconnected so the script still runs normally."""
    def clear(self): pass
    def text(self, string, x, page): pass
    def draw_wave(self, ir_samples, seconds=WAVE_SECONDS): pass
    def show(self): pass


def make_oled(bus):
    try:
        oled = SSD1306(bus, OLED_ADDR)
        oled.clear()
        oled.show()
        return oled
    except OSError:
        return DummyOled()


def show_oled_message(oled, line1, line2="", line3=""):
    oled.clear()
    oled.text(line1, 0, 1)
    if line2:
        oled.text(line2, 0, 3)
    if line3:
        oled.text(line3, 0, 5)
    oled.show()


def update_oled_live(oled, skin, vals, ir_buf):
    ita = skin[0]
    oled.clear()
    oled.text(f"ITA:{ita:5.1f} {ita_label(ita)[:6]}", 0, 0)
    if vals["raw"] is None:
        oled.text("SPO2: --.-%", 0, 2)
        oled.text(vals["status"][:21], 0, 4)
    else:
        oled.text(f"RAW: {vals['raw']:5.1f}%", 0, 2)
        oled.text(f"ADJ: {vals['adj']:5.1f}% (-{vals['offset']:.1f})", 0, 3)
        oled.text(f"R:{vals['r']:.2f} PI:{vals['pi']:.1f}%", 0, 4)
        oled.draw_wave(ir_buf)
    oled.show()


# ============================================================================
# TCS34725 COLOR SENSOR
# ============================================================================
class TCS34725:
    ADDR = 0x29
    CMD = 0x80
    AUTO_INC = 0x20
    REG_ENABLE = 0x00
    REG_ATIME = 0x01
    REG_CONTROL = 0x0F
    REG_ID = 0x12
    REG_STATUS = 0x13
    REG_CDATA = 0x14
    ENABLE_PON = 0x01
    ENABLE_AEN = 0x02
    STATUS_AVALID = 0x01
    GAINS = {1: 0x00, 4: 0x01, 16: 0x02, 60: 0x03}

    def __init__(self, bus, integration_cycles=64, gain=16):
        self.bus = bus
        chip_id = self._read8(self.REG_ID)
        if chip_id not in (0x44, 0x4D):
            raise RuntimeError(f"TCS34725 ID mismatch: got {chip_id:#04x}")
        self.integration_ms = 2.4 * integration_cycles
        self._write8(self.REG_ATIME, 256 - integration_cycles)
        self._write8(self.REG_CONTROL, self.GAINS[gain])
        self._write8(self.REG_ENABLE, self.ENABLE_PON)
        time.sleep(0.003)
        self._write8(self.REG_ENABLE, self.ENABLE_PON | self.ENABLE_AEN)

    def _read8(self, reg):
        return self.bus.read_byte_data(self.ADDR, self.CMD | reg)

    def _write8(self, reg, value):
        self.bus.write_byte_data(self.ADDR, self.CMD | reg, value)

    def read_raw(self):
        deadline = time.time() + 1.0
        while not (self._read8(self.REG_STATUS) & self.STATUS_AVALID):
            if time.time() > deadline:
                raise RuntimeError("TCS34725 timed out waiting for data")
            time.sleep(0.01)
        d = self.bus.read_i2c_block_data(
            self.ADDR, self.CMD | self.AUTO_INC | self.REG_CDATA, 8)
        c = d[0] | (d[1] << 8)
        r = d[2] | (d[3] << 8)
        g = d[4] | (d[5] << 8)
        b = d[6] | (d[7] << 8)
        return c, r, g, b

    def read_average(self, n=5):
        total = [0, 0, 0, 0]
        for _ in range(n):
            vals = self.read_raw()
            total = [t + v for t, v in zip(total, vals)]
            time.sleep(self.integration_ms / 1000.0)
        avg = [t / n for t in total]
        if avg[0] > 60000:
            print("  WARNING: color sensor is nearly saturated. Lower the gain "
                  "in TCS34725(...) or move the sensor farther from the skin.")
        return tuple(avg)


# ============================================================================
# MAX30102 PULSE OXIMETER SENSOR
# ============================================================================
class MAX30102:
    ADDR = 0x57
    REG_FIFO_WR_PTR = 0x04
    REG_OVF_COUNTER = 0x05
    REG_FIFO_RD_PTR = 0x06
    REG_FIFO_DATA = 0x07
    REG_FIFO_CONFIG = 0x08
    REG_MODE_CONFIG = 0x09
    REG_SPO2_CONFIG = 0x0A
    REG_LED1_PA = 0x0C
    REG_LED2_PA = 0x0D
    REG_PART_ID = 0xFF

    def __init__(self, bus, led_current=LED_CURRENT_REG):
        self.bus = bus
        if self._read8(self.REG_PART_ID) != 0x15:
            raise RuntimeError("MAX30102 part ID mismatch (expected 0x15)")
        self._write8(self.REG_MODE_CONFIG, 0x40)
        time.sleep(0.1)
        self._write8(self.REG_FIFO_CONFIG, 0x1F)
        self._write8(self.REG_SPO2_CONFIG, 0x27)
        self._write8(self.REG_LED1_PA, led_current)
        self._write8(self.REG_LED2_PA, led_current)
        self._write8(self.REG_FIFO_WR_PTR, 0)
        self._write8(self.REG_OVF_COUNTER, 0)
        self._write8(self.REG_FIFO_RD_PTR, 0)
        self._write8(self.REG_MODE_CONFIG, 0x03)

    def _read8(self, reg):
        return self.bus.read_byte_data(self.ADDR, reg)

    def _write8(self, reg, value):
        self.bus.write_byte_data(self.ADDR, reg, value)

    def shutdown(self):
        self._write8(self.REG_MODE_CONFIG, 0x80)

    def read_samples(self):
        wr = self._read8(self.REG_FIFO_WR_PTR)
        rd = self._read8(self.REG_FIFO_RD_PTR)
        overflowed = self._read8(self.REG_OVF_COUNTER)
        if overflowed:
            n = 32
            self._write8(self.REG_OVF_COUNTER, 0)
        else:
            n = (wr - rd) & 0x1F
        samples = []
        for _ in range(n):
            d = self.bus.read_i2c_block_data(self.ADDR, self.REG_FIFO_DATA, 6)
            red = ((d[0] << 16) | (d[1] << 8) | d[2]) & 0x3FFFF
            ir = ((d[3] << 16) | (d[4] << 8) | d[5]) & 0x3FFFF
            samples.append((red, ir))
        return samples


# ============================================================================
# TCS34725 WHITE LED CONTROL
# ============================================================================
SYSFS_GPIO = "/sys/class/gpio"


def try_config_pin(pin_name, mode="gpio"):
    try:
        subprocess.run(["config-pin", pin_name, mode], check=False, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass


class LedGpio:
    def __init__(self, gpio=LED_GPIO, active_high=LED_ACTIVE_HIGH, root=SYSFS_GPIO):
        self.gpio = gpio
        self.active_high = active_high
        self.dir = os.path.join(root, f"gpio{gpio}")
        if not os.path.isdir(self.dir):
            self._write(os.path.join(root, "export"), str(gpio))
            for _ in range(40):
                if os.path.isdir(self.dir):
                    break
                time.sleep(0.05)
        if not os.path.isdir(self.dir):
            raise RuntimeError(
                f"GPIO {gpio} did not appear in {root}. Run 'ls {root}' to check, or use --no-led.")
        self._write(os.path.join(self.dir, "direction"), "out")

    def _write(self, path, text):
        try:
            with open(path, "w") as f:
                f.write(text)
        except OSError as e:
            raise RuntimeError(
                f"GPIO {self.gpio}: could not write '{text}' to {path} ({e}). Run "
                "with sudo, or use --no-led.") from e

    def set(self, on):
        level = on if self.active_high else not on
        self._write(os.path.join(self.dir, "value"), "1" if level else "0")

    def on(self):
        self.set(True)

    def off(self):
        self.set(False)


class NoLed:
    def on(self): pass
    def off(self): pass


def make_led(args):
    if args.no_led:
        return NoLed()
    if args.led_gpio == LED_GPIO:
        try_config_pin(LED_PIN_NAME)
    return LedGpio(args.led_gpio)


# ============================================================================
# SKIN PIGMENT MEASUREMENT (TCS34725 -> ITA)
# ============================================================================
def countdown(message, seconds, oled=None, oled_title=""):
    for s in range(seconds, 0, -1):
        print(f"\r{message} {s}s ", end="", flush=True)
        if oled is not None:
            show_oled_message(oled, oled_title, f"MEASURING IN {s}S")
        time.sleep(1)
    print("\r" + " " * (len(message) + 8) + "\r", end="", flush=True)


def calibrate_white(tcs, wait, oled):
    countdown("Hold a plain white card (white paper works) at the SAME distance "
              "and lighting you'll use on skin. Measuring in", wait,
              oled=oled, oled_title="WHITE CAL")
    show_oled_message(oled, "WHITE CAL", "READING...")
    c, r, g, b = tcs.read_average(10)
    if min(r, g, b) <= 0:
        show_oled_message(oled, "CAL FAILED", "0 READING")
        sys.exit("Calibration failed: one or more color channels read 0.")
    with open(WHITE_REF_FILE, "w") as f:
        json.dump({"c": c, "r": r, "g": g, "b": b}, f)
    print(f"Saved white reference to {WHITE_REF_FILE}: C={c:.0f} R={r:.0f} "
          f"G={g:.0f} B={b:.0f}")
    show_oled_message(oled, "WHITE SAVED", f"C:{c:.0f} R:{r:.0f}", f"G:{g:.0f} B:{b:.0f}")


def load_white():
    try:
        with open(WHITE_REF_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        sys.exit("No white reference yet. Run:  sudo python3 pulse_ox.py white")


def _lab_f(t):
    return t ** (1 / 3) if t > (6 / 29) ** 3 else t / (3 * (6 / 29) ** 2) + 4 / 29


def measure_pigment(tcs, white):
    _, r, g, b = tcs.read_average(8)
    rr = min(max(r / white["r"], 0.0), 1.0)
    gg = min(max(g / white["g"], 0.0), 1.0)
    bb = min(max(b / white["b"], 0.0), 1.0)

    x = 0.4124 * rr + 0.3576 * gg + 0.1805 * bb
    y = 0.2126 * rr + 0.7152 * gg + 0.0722 * bb
    z = 0.0193 * rr + 0.1192 * gg + 0.9505 * bb

    fx, fy, fz = _lab_f(x / 0.95047), _lab_f(y), _lab_f(z / 1.08883)
    L = 116 * fy - 16
    b_star = 200 * (fy - fz)
    ita = math.degrees(math.atan2(L - 50, b_star))
    ita = ITA_GAIN * ita + ITA_OFFSET
    return ita, L, b_star


def ita_label(ita):
    if ita > 55: return "very light"
    if ita > 41: return "light"
    if ita > 28: return "intermediate"
    if ita > 10: return "tan"
    if ita > -30: return "brown"
    return "dark"


# ============================================================================
# SKIN-TONE CORRECTION
# ============================================================================
def _interp(x, table):
    if x <= table[0][0]:
        return table[0][1]
    if x >= table[-1][0]:
        return table[-1][1]
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if x0 <= x <= x1:
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)


def sat_factor(spo2):
    if spo2 >= HIGH_SAT_START:
        return 1.0
    if spo2 <= LOW_SAT_END:
        return LOW_SAT_FACTOR
    frac = (HIGH_SAT_START - spo2) / (HIGH_SAT_START - LOW_SAT_END)
    return 1.0 + frac * (LOW_SAT_FACTOR - 1.0)


def spo2_raw(r_ratio):
    pts = RAW_CURVE
    if r_ratio <= pts[0][0]:
        return pts[0][1]
    if r_ratio >= pts[-1][0]:
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        return max(0.0, y1 + (r_ratio - x1) * (y1 - y0) / (x1 - x0))
    return _interp(r_ratio, pts)


def adjust_spo2(raw, ita):
    offset = _interp(ita, BIAS_TABLE) * sat_factor(raw)
    return max(0.0, min(100.0, raw - offset)), offset


# ============================================================================
# SpO2 MATH
# ============================================================================
def moving_average(x, n):
    out, s = [], 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        out.append(s / min(i + 1, n))
    return out


def detrend(x):
    n = len(x)
    if n < 2:
        return list(x)
    t_mean = (n - 1) / 2
    x_mean = sum(x) / n
    num = sum((i - t_mean) * (v - x_mean) for i, v in enumerate(x))
    den = sum((i - t_mean) ** 2 for i in range(n))
    slope = num / den
    return [v - (x_mean + slope * (i - t_mean)) for i, v in enumerate(x)]


def ac_dc(signal):
    dc = sum(signal) / len(signal)
    ac_part = detrend(moving_average(signal, 5))
    ac = math.sqrt(sum(v * v for v in ac_part) / len(ac_part))
    return ac, dc


def compute_r(red, ir):
    ac_r, dc_r = ac_dc(red)
    ac_i, dc_i = ac_dc(ir)
    if dc_i < FINGER_MIN_IR or ac_i <= 0 or dc_r <= 0:
        return None
    r_ratio = (ac_r / dc_r) / (ac_i / dc_i)
    perfusion_index = 100.0 * ac_i / dc_i
    return r_ratio, perfusion_index


# ============================================================================
# LIVE DISPLAY (Terminal + OLED)
# ============================================================================
SPARK = "▁▂▃▄▅▆▇█"


def bar(frac, width=20):
    frac = max(0.0, min(1.0, frac))
    filled = int(round(frac * width))
    return "█" * filled + "░" * (width - filled)


def pulse_waveform(ir_samples, width=WAVE_WIDTH, seconds=WAVE_SECONDS):
    n = int(SAMPLE_RATE_HZ * seconds)
    seg = list(ir_samples)[-n:]
    if len(seg) < n // 2:
        return "(waiting for data)"
    seg = [-v for v in detrend(moving_average(seg, 5))]
    cols = []
    step = len(seg) / width
    for c in range(width):
        a = int(c * step)
        b = max(a + 1, int((c + 1) * step))
        chunk = seg[a:b]
        cols.append(sum(chunk) / len(chunk))
    lo, hi = min(cols), max(cols)
    if hi - lo < 1e-9:
        return SPARK[0] * width
    return "".join(SPARK[min(7, int((v - lo) / (hi - lo) * 8))] for v in cols)


def _fmt(value, spec, unit=""):
    return "--" if value is None else format(value, spec) + unit


def build_frame(skin, vals, ir_buf):
    ita, L, b_star = skin
    return [
        "  PULSE OXIMETER   (MAX30102 + TCS34725)",
        "  " + "-" * 62,
        f"  Skin tone       ITA {ita:6.1f} deg  ({ita_label(ita)})   "
        f"L*={L:.1f}  b*={b_star:.1f}",
        "",
        f"  SpO2 raw        {_fmt(vals['raw'], '5.1f', ' %')}",
        f"  SpO2 adjusted   {_fmt(vals['adj'], '5.1f', ' %')}"
        f"   (skin-tone offset {_fmt(vals['offset'], '.2f')} pts)",
        f"  Ratio R         {_fmt(vals['r'], '.3f')}",
        f"  Perfusion idx   {_fmt(vals['pi'], '.2f', ' %')}",
        f"  IR signal       {bar(vals['ir_dc'] / IR_FULL_SCALE)}  {vals['ir_dc']:,.0f}",
        f"  Pulse           {pulse_waveform(ir_buf)}",
        f"  Status          {vals['status']}",
        "",
        "  Ctrl+C to stop",
    ]


def draw(lines, first):
    out = []
    if first:
        out.append("\033[2J\033[?25l")
    out.append("\033[H")
    out.extend(line + "\033[K\n" for line in lines)
    out.append("\033[J")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def run_live(ox, skin, oled, plain=False, max_seconds=None):
    ita = skin[0]
    window = SAMPLE_RATE_HZ * WINDOW_SECONDS
    red_buf = deque(maxlen=window)
    ir_buf = deque(maxlen=window)
    interval = 1.0 if plain else REFRESH_SECONDS
    first, last_draw, t0 = True, 0.0, time.time()
    try:
        while True:
            for red, ir in ox.read_samples():
                red_buf.append(red)
                ir_buf.append(ir)

            now = time.time()
            if now - last_draw >= interval:
                last_draw = now
                ir_dc = sum(ir_buf) / len(ir_buf) if ir_buf else 0.0
                vals = {"raw": None, "adj": None, "offset": None, "r": None,
                        "pi": None, "ir_dc": ir_dc, "status": ""}

                if len(red_buf) < window:
                    pct = 100 * len(red_buf) / window
                    vals["status"] = f"COLLECTING... {pct:.0f}%"
                else:
                    result = compute_r(list(red_buf), list(ir_buf))
                    if result is None:
                        vals["status"] = "NO FINGER DETECTED"
                    else:
                        r_ratio, pi = result
                        raw = spo2_raw(r_ratio)
                        adj, offset = adjust_spo2(raw, ita)
                        vals.update(raw=raw, adj=adj, offset=offset, r=r_ratio, pi=pi,
                                    status="OK")
                        if ir_dc > 0.95 * IR_FULL_SCALE:
                            vals["status"] = "IR SATURATED"

                update_oled_live(oled, skin, vals, ir_buf)

                if plain:
                    if vals["raw"] is None:
                        print(vals["status"], flush=True)
                    else:
                        print(f"R={vals['r']:.3f}  raw SpO2={vals['raw']:5.1f}%  "
                              f"adjusted={vals['adj']:5.1f}% "
                              f"(offset {vals['offset']:.2f})  PI={vals['pi']:.2f}%  "
                              f"IR={vals['ir_dc']:,.0f}", flush=True)
                else:
                    draw(build_frame(skin, vals, ir_buf), first)
                    first = False

            if max_seconds is not None and now - t0 >= max_seconds:
                break
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            ox.shutdown()
            show_oled_message(oled, "STOPPED")
        except OSError:
            pass
        if not plain:
            sys.stdout.write("\033[?25h\n")
            sys.stdout.flush()
        print("Stopped.")


# ============================================================================
# COMMANDS
# ============================================================================
def cmd_scan(bus, args):
    TCS34725(bus)
    print(f"TCS34725 OK at {TCS34725.ADDR:#04x}")
    ox = MAX30102(bus)
    ox.shutdown()
    print(f"MAX30102 OK at {MAX30102.ADDR:#04x}")
    oled = make_oled(bus)
    if isinstance(oled, SSD1306):
        print(f"SSD1306 OLED OK at {OLED_ADDR:#04x}")
        show_oled_message(oled, "SCAN OK", "TCS34725 + MAX30102")
    else:
        print(f"SSD1306 OLED not found at {OLED_ADDR:#04x} (optional)")
    print("Scan complete.")


def cmd_ledtest(args):
    led = make_led(args)
    print("Watch the white LED on the color sensor.")
    for _ in range(3):
        print("  LED should be ON ...")
        led.on()
        time.sleep(2)
        print("  LED should be OFF ...")
        led.off()
        time.sleep(2)
    led.on()
    print("Done (LED left on). If it was backwards, set LED_ACTIVE_HIGH = False "
          "near the top of the file.")


def cmd_white(bus, args):
    oled = make_oled(bus)
    led = make_led(args)
    led.on()
    time.sleep(0.2)
    calibrate_white(TCS34725(bus), args.wait, oled)


def cmd_run(bus, args):
    tcs = TCS34725(bus)
    white = load_white()
    led = make_led(args)
    oled = make_oled(bus)

    led.on()
    time.sleep(0.2)
    countdown("Place your finger on the sensors. Measuring skin tone in", args.wait,
              oled=oled, oled_title="PLACE FINGER")
    show_oled_message(oled, "SKIN TONE", "READING...")
    skin = measure_pigment(tcs, white)

    led.off()
    time.sleep(0.2)
    ox = MAX30102(bus)
    run_live(ox, skin, oled, plain=args.plain or not sys.stdout.isatty())


def main():
    parser = argparse.ArgumentParser(description="Pigment-aware pulse oximeter")
    parser.add_argument("command", choices=["scan", "ledtest", "white", "run"])
    parser.add_argument("--bus", type=int, default=I2C_BUS,
                        help="I2C bus number (default 2)")
    parser.add_argument("--wait", type=int, default=5,
                        help="countdown seconds before each measurement (default 5)")
    parser.add_argument("--plain", action="store_true",
                        help="print one line per second instead of the live dashboard")
    parser.add_argument("--led-gpio", type=int, default=LED_GPIO,
                        help="Linux GPIO number wired to the breakout's LED pin "
                             "(default 60 = P2_08)")
    parser.add_argument("--no-led", action="store_true",
                        help="don't control the white LED from code")
    args = parser.parse_args()

    try:
        if args.command == "ledtest":
            cmd_ledtest(args)
        else:
            with SMBus(args.bus) as bus:
                {"scan": cmd_scan, "white": cmd_white, "run": cmd_run}[args.command](bus, args)
    except PermissionError:
        sys.exit("Permission denied on the I2C device. Run with sudo.")
    except OSError as e:
        sys.exit(f"I2C error: {e}. Check wiring, power and the bus number.")
    except RuntimeError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()