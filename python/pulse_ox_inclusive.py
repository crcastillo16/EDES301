"""
--------------------------------------------------------------------------
Pulse Oximeter (SpO2 / BPM) with Skin-Tone Compensation  -  WORK IN PROGRESS
--------------------------------------------------------------------------
License:   
Copyright 2026 Cristian Castillo

Redistribution and use in source and binary forms, with or without 
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this 
list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, 
this list of conditions and the following disclaimer in the documentation 
and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors 
may be used to endorse or promote products derived from this software without 
specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" 
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE 
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE 
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE 
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL 
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR 
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER 
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, 
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE 
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

Status:  WORK IN PROGRESS.  Items marked  !!! FIX !!!  are open.
         NOT a medical device.  Do not use for medical decisions.
--------------------------------------------------------------------------
"""
import os
import csv
import time

import Adafruit_BBIO.GPIO as GPIO

try:
    from smbus2 import SMBus
except ImportError:
    from smbus import SMBus

try:
    import Adafruit_SSD1306
    from PIL import Image, ImageDraw, ImageFont
    HAVE_OLED = True
except ImportError:
    HAVE_OLED = False

# ------------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------------

HIGH               = GPIO.HIGH
LOW                = GPIO.LOW

# App states
STATE_IDLE         = "IDLE"
STATE_MEASURING    = "MEASURING"
STATE_COMPUTE      = "COMPUTE"
STATE_OUTPUT       = "OUTPUT"

# ------------------------------------------------------------------------
# Global variables
# ------------------------------------------------------------------------

# None

# ------------------------------------------------------------------------
# Functions / Classes
# ------------------------------------------------------------------------

def _moving_average(x, window):
    """ Centered moving average (window shrinks at the edges). """
    n = len(x)
    if window < 2 or n == 0:
        return list(x)

    # Cumulative sum so the cost is O(n)
    cumsum = [0.0]
    for v in x:
        cumsum.append(cumsum[-1] + v)

    half = window // 2
    out  = []
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        out.append((cumsum[hi] - cumsum[lo]) / (hi - lo))
    return out

# End def


# ========================================================================
# DRIVER CLASSES
# ========================================================================

class MAX30102Driver():
    """ MAX30102 Driver (red + IR photodiode data over I2C) """
    
    # Register map
    REG_INT_STATUS_1  = 0x00
    REG_INT_ENABLE_1  = 0x02
    REG_INT_ENABLE_2  = 0x03
    REG_FIFO_WR_PTR   = 0x04
    REG_FIFO_OVF      = 0x05
    REG_FIFO_RD_PTR   = 0x06
    REG_FIFO_DATA     = 0x07
    REG_FIFO_CONFIG   = 0x08
    REG_MODE_CONFIG   = 0x09
    REG_SPO2_CONFIG   = 0x0A
    REG_LED1_PA       = 0x0C         # Red
    REG_LED2_PA       = 0x0D         # IR
    REG_PART_ID       = 0xFF

    PART_ID           = 0x15
    MODE_SPO2         = 0x03         # Red + IR
    MODE_RESET        = 0x40
    MODE_SHUTDOWN     = 0x80
    
    SAMPLE_RATE_BITS  = {50: 0b000, 100: 0b001, 200: 0b010, 400: 0b011}

    bus               = None
    address           = None
    sample_rate       = None
    led_current       = None
    debug             = None

    def __init__(self, i2c_bus=1, i2c_address=0x57, sample_rate=100, 
                       led_current=0x24, debug=False):
        """ Initialize variables and set up the sensor 
        
        led_current:  0x00 - 0xFF  (~0.2 mA per step;  0x24 ~ 7.2 mA)
        """
        if sample_rate not in self.SAMPLE_RATE_BITS:
            raise ValueError("Unsupported sample rate: {0}".format(sample_rate))

        self.bus          = SMBus(i2c_bus)
        self.address      = i2c_address
        self.sample_rate  = sample_rate
        self.led_current  = led_current
        self.debug        = debug
        
        self._setup()
    
    # End def


    def _setup(self):
        """ Setup the hardware components. """
        # Check part ID
        part_id = self.bus.read_byte_data(self.address, self.REG_PART_ID)
        if part_id != self.PART_ID:
            print("WARNING: MAX30102 part ID 0x{0:02X} (expected 0x{1:02X})".format(
                  part_id, self.PART_ID))

        # Reset the part
        self.bus.write_byte_data(self.address, self.REG_MODE_CONFIG, self.MODE_RESET)
        time.sleep(0.1)

        # No interrupts used (FIFO is polled)
        self.bus.write_byte_data(self.address, self.REG_INT_ENABLE_1, 0x00)
        self.bus.write_byte_data(self.address, self.REG_INT_ENABLE_2, 0x00)

        # FIFO: no averaging, rollover enabled, almost-full = 15
        self.bus.write_byte_data(self.address, self.REG_FIFO_CONFIG, 0x1F)

        # SpO2 config:  ADC range 4096 nA | sample rate | pulse width 411 us (18-bit)
        spo2_config = (0b01 << 5) | (self.SAMPLE_RATE_BITS[self.sample_rate] << 2) | 0b11
        self.bus.write_byte_data(self.address, self.REG_SPO2_CONFIG, spo2_config)

        # LED pulse amplitude
        self.bus.write_byte_data(self.address, self.REG_LED1_PA, self.led_current)
        self.bus.write_byte_data(self.address, self.REG_LED2_PA, self.led_current)

        # Clear FIFO and start Red + IR mode
        self.flush_fifo()
        self.bus.write_byte_data(self.address, self.REG_MODE_CONFIG, self.MODE_SPO2)

    # End def


    def flush_fifo(self):
        """ Clear the FIFO pointers (discard old samples). """
        self.bus.write_byte_data(self.address, self.REG_FIFO_WR_PTR, 0x00)
        self.bus.write_byte_data(self.address, self.REG_FIFO_OVF,    0x00)
        self.bus.write_byte_data(self.address, self.REG_FIFO_RD_PTR, 0x00)

    # End def


    def read_fifo(self):
        """ Read all available samples from the FIFO.
        
           Returns:  (red[], ir[])  - lists of 18-bit integers (may be empty)
        """
        red = []
        ir  = []

        wr_ptr = self.bus.read_byte_data(self.address, self.REG_FIFO_WR_PTR)
        rd_ptr = self.bus.read_byte_data(self.address, self.REG_FIFO_RD_PTR)
        ovf    = self.bus.read_byte_data(self.address, self.REG_FIFO_OVF)

        # FIFO is 32 samples deep.  An overflow means the FIFO is completely full.
        num_samples = 32 if ovf > 0 else (wr_ptr - rd_ptr) & 0x1F

        for _ in range(num_samples):
            # 6 bytes per sample:  3 bytes red, 3 bytes IR (MSB first, 18-bit)
            d = self.bus.read_i2c_block_data(self.address, self.REG_FIFO_DATA, 6)
            red.append(((d[0] << 16) | (d[1] << 8) | d[2]) & 0x3FFFF)
            ir.append( ((d[3] << 16) | (d[4] << 8) | d[5]) & 0x3FFFF)

        if self.debug and ovf > 0:
            print("MAX30102Driver: FIFO overflow (poll faster)")

        return red, ir

    # End def


    def cleanup(self):
        """ Put the sensor in shutdown and close the bus. """
        try:
            self.bus.write_byte_data(self.address, self.REG_MODE_CONFIG, self.MODE_SHUTDOWN)
        finally:
            self.bus.close()

    # End def

# End class


class TCS34725Driver():
    """ TCS34725 Driver (RGB + clear light sensor over I2C) """

    CMD               = 0x80         # Command bit
    CMD_AUTO_INC      = 0x20         # Auto-increment
    
    REG_ENABLE        = 0x00
    REG_ATIME         = 0x01
    REG_CONTROL       = 0x0F
    REG_ID            = 0x12
    REG_CDATAL        = 0x14         # Clear, Red, Green, Blue (little endian)
    
    ENABLE_PON        = 0x01
    ENABLE_AEN        = 0x02

    bus               = None
    address           = None
    atime             = None
    gain              = None
    max_count         = None
    debug             = None

    def __init__(self, i2c_bus=1, i2c_address=0x29, atime=0xEB, gain=0x01, debug=False):
        """ Initialize variables and set up the sensor 
        
        atime:  0xEB -> 21 cycles -> ~50 ms integration
        gain:   0x00 = 1x, 0x01 = 4x, 0x02 = 16x, 0x03 = 60x
        """
        self.bus        = SMBus(i2c_bus)
        self.address    = i2c_address
        self.atime      = atime
        self.gain       = gain
        self.max_count  = min(65535, (256 - atime) * 1024)
        self.debug      = debug
        
        self._setup()
    
    # End def


    def _write(self, reg, value):
        self.bus.write_byte_data(self.address, self.CMD | reg, value)

    # End def


    def _setup(self):
        """ Setup the hardware components. """
        sensor_id = self.bus.read_byte_data(self.address, self.CMD | self.REG_ID)
        if sensor_id not in (0x44, 0x4D):
            print("WARNING: TCS34725 ID 0x{0:02X} unexpected".format(sensor_id))

        self._write(self.REG_ATIME,   self.atime)
        self._write(self.REG_CONTROL, self.gain)
        
        # Power on, wait, then enable the RGBC ADC
        self._write(self.REG_ENABLE, self.ENABLE_PON)
        time.sleep(0.003)
        self._write(self.REG_ENABLE, self.ENABLE_PON | self.ENABLE_AEN)

    # End def


    def read_rgb(self):
        """ Read the color channels.
        
           Returns:  (R, G, B, clear)  - 16-bit integers
        """
        d = self.bus.read_i2c_block_data(self.address, 
                                         self.CMD | self.CMD_AUTO_INC | self.REG_CDATAL, 8)
        clear = d[0] | (d[1] << 8)
        red   = d[2] | (d[3] << 8)
        green = d[4] | (d[5] << 8)
        blue  = d[6] | (d[7] << 8)
        return (red, green, blue, clear)

    # End def


    def cleanup(self):
        """ Power down the sensor and close the bus. """
        try:
            self._write(self.REG_ENABLE, 0x00)
        finally:
            self.bus.close()

    # End def

# End class


class ButtonInput():
    """ Polled push button (start / stop).  Same polarity convention as
        ThreadedButton:  active_low=True -> pull up resistor, pressed = 0 """
    
    pin               = None
    pressed_value     = None
    debounce          = None
    last_state        = None

    def __init__(self, pin="P2_2", active_low=True, debounce=0.05):
        """ Initialize variables and set up the button """
        if pin is None:
            raise ValueError("Pin not provided for ButtonInput()")

        self.pin            = pin
        self.pressed_value  = LOW if active_low else HIGH
        self.debounce       = debounce
        self.last_state     = False

        GPIO.setup(self.pin, GPIO.IN)

    # End def


    def is_pressed(self):
        """ Return True while the button is held down. """
        return GPIO.input(self.pin) == self.pressed_value

    # End def


    def pol(self):
        """ Poll the button.  Returns True ONCE for each new press (edge). """
        now = self.is_pressed()
        
        if now and not self.last_state:
            time.sleep(self.debounce)
            now = self.is_pressed()                # Confirm after debounce
            self.last_state = now
            return now

        self.last_state = now
        return False

    # End def


    def wait_for_press(self, poll_time=0.02):
        """ Block until the button is pressed. """
        while not self.pol():
            time.sleep(poll_time)

    # End def


    def cleanup(self):
        """ Nothing to do for GPIO. """
        pass

    # End def

# End class


# ========================================================================
# PROCESSING CLASSES
# ========================================================================

class SignalProcessor():
    """ Band-pass filter, AC/DC extraction, peak detection -> pulse rate """

    sample_rate       = None
    min_bpm           = None
    max_bpm           = None
    finger_threshold  = None

    def __init__(self, sample_rate=100, min_bpm=40, max_bpm=200, finger_threshold=50000):
        """ Initialize variables 
        
        finger_threshold:  mean raw IR value below which "no finger" is assumed
                           !!! FIX !!! tune with real hardware
        """
        self.sample_rate       = sample_rate
        self.min_bpm           = min_bpm
        self.max_bpm           = max_bpm
        self.finger_threshold  = finger_threshold
    
    # End def


    def bandpass(self, x):
        """ Simple band-pass:  remove baseline (high-pass) then smooth (low-pass).
        
        !!! FIX !!! Moving-average filters are a first pass; Butterworth band=pass may be needed????
        """
        baseline = _moving_average(x, int(1.5 * self.sample_rate))
        detrend  = [a - b for a, b in zip(x, baseline)]
        return _moving_average(detrend, max(2, self.sample_rate // 20))

    # End def


    def get_dc(self, x):
        """ DC component = mean of the raw signal. """
        return sum(x) / len(x) if x else 0.0

    # End def


    def get_ac(self, x_filtered):
        """ AC component = RMS of the filtered signal. """
        if not x_filtered:
            return 0.0
        return (sum(v * v for v in x_filtered) / len(x_filtered)) ** 0.5

    # End def


    def find_peaks(self, x):
        """ Return indices of pulse peaks in the filtered signal. """
        if len(x) < 3:
            return []

        threshold    = 0.3 * max(x)
        min_distance = int(self.sample_rate * 60.0 / self.max_bpm)
        peaks        = []

        for i in range(1, len(x) - 1):
            if x[i] > threshold and x[i - 1] < x[i] >= x[i + 1]:
                if peaks and (i - peaks[-1]) < min_distance:
                    # Too close to previous peak:  keep the taller one
                    if x[i] > x[peaks[-1]]:
                        peaks[-1] = i
                else:
                    peaks.append(i)
        return peaks

    # End def


    def calc_bpm(self, peaks):
        """ Pulse rate from the median peak-to-peak interval (None if invalid). """
        if len(peaks) < 3:
            return None

        intervals = sorted([(b - a) / float(self.sample_rate) 
                            for a, b in zip(peaks[:-1], peaks[1:])])
        median    = intervals[len(intervals) // 2]
        bpm       = 60.0 / median

        if bpm < self.min_bpm or bpm > self.max_bpm:
            return None
        return bpm

    # End def


    def process(self, red, ir):
        """ Process one measurement window.
        
           Returns:  dict with keys
                     finger, dc_red, dc_ir, ac_red, ac_ir, bpm
        """
        result = {"finger": False, "dc_red": 0.0, "dc_ir": 0.0, 
                  "ac_red": 0.0, "ac_ir": 0.0, "bpm": None}

        if len(red) < self.sample_rate * 2 or len(red) != len(ir):
            return result                                  # Not enough data
        
        result["dc_red"] = self.get_dc(red)
        result["dc_ir"]  = self.get_dc(ir)

        if result["dc_ir"] < self.finger_threshold:
            return result                                  # No finger present
        result["finger"] = True

        red_f = self.bandpass(red)
        ir_f  = self.bandpass(ir)

        result["ac_red"] = self.get_ac(red_f)
        result["ac_ir"]  = self.get_ac(ir_f)
        result["bpm"]    = self.calc_bpm(self.find_peaks(ir_f))

        return result

    # End def

# End class


class SpO2Calculator():
    """ Ratio-of-ratios:  R = (ACr/DCr) / (ACir/DCir) """

    def calc_ratio(self, ac_red, dc_red, ac_ir, dc_ir):
        """ Return R (None if inputs are unusable). """
        if dc_red <= 0 or dc_ir <= 0 or ac_ir <= 0:
            return None
        return (ac_red / dc_red) / (ac_ir / dc_ir)

    # End def


    def estimate_spo2(self, R):
        """ Uncalibrated textbook estimate:  SpO2 ~ 104 - 17*R  (percent).
        
        !!! FIX !!! 
        
        """
        if R is None:
            return None
        return max(0.0, min(100.0, 104.0 - 17.0 * R))

    # End def

# End class


class ToneClassifier():
    """ RGB -> skin-tone score  (0.0 = dark ... 1.0 = light) """

    def __init__(self, max_count=21504):
        """ max_count:  full-scale count of the TCS34725 at the chosen ATIME """
        self.max_count = float(max_count)

    # End def


    def classify(self, rgbc):
        """ Luminance of the skin reading, normalized to sensor full scale.
        
        !!! FIX !!! 
        
        """
        r, g, b, clear = rgbc
        if clear <= 0:
            return None
        
        luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / self.max_count
        return max(0.0, min(1.0, luminance))

    # End def

# End class


class CalibrationModel():
    """ Fits  spo2 = a + b*R + c*tone  from reference_data.csv  (least squares) """

    csv_path          = None
    coeffs            = None         # [a, b, c] once fitted
    debug             = None

    def __init__(self, csv_path="reference_data.csv", debug=False):
        """ Initialize variables, load reference data and fit. """
        self.csv_path = csv_path
        self.coeffs   = None
        self.debug    = debug

        self.load_and_fit()

    # End def


    @staticmethod
    def _solve(A, b):
        """ Solve A x = b by Gaussian elimination (partial pivoting). 
            Returns None if singular. """
        n = len(b)
        M = [row[:] + [b[i]] for i, row in enumerate(A)]

        for col in range(n):
            pivot = max(range(col, n), key=lambda r: abs(M[r][col]))
            if abs(M[pivot][col]) < 1e-12:
                return None
            M[col], M[pivot] = M[pivot], M[col]
            
            for r in range(col + 1, n):
                f = M[r][col] / M[col][col]
                for c in range(col, n + 1):
                    M[r][c] -= f * M[col][c]

        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / M[i][i]
        return x

    # End def


    def load_and_fit(self):
        """ Load reference_data.csv and fit the model (needs >= 3 rows). """
        if not os.path.isfile(self.csv_path):
            print("CalibrationModel: {0} not found; using uncorrected SpO2".format(self.csv_path))
            return

        rows = []
        with open(self.csv_path, newline="") as f:
            for row in csv.DictReader(f):
                try:
                    rows.append((float(row["R"]), float(row["tone"]), float(row["spo2"])))
                except (KeyError, ValueError):
                    continue                                # Skip bad rows

        if len(rows) < 3:
            print("CalibrationModel: need at least 3 reference rows")
            return

        # Normal equations:  (X^T X) coeffs = X^T y   with features [1, R, tone]
        A = [[0.0] * 3 for _ in range(3)]
        b = [0.0] * 3
        for R, tone, y in rows:
            x = [1.0, R, tone]
            for i in range(3):
                b[i] += x[i] * y
                for j in range(3):
                    A[i][j] += x[i] * x[j]

        self.coeffs = self._solve(A, b)

        if self.debug:
            print("CalibrationModel: {0} rows, coeffs = {1}".format(len(rows), self.coeffs))

    # End def


    def correct(self, R, tone, raw_spo2):
        """ Return the corrected SpO2 (falls back to raw_spo2 if not fitted). """
        if self.coeffs is None or R is None or tone is None:
            return raw_spo2
        
        a, b, c = self.coeffs
        return max(0.0, min(100.0, a + b * R + c * tone))

    # End def

# End class


# ========================================================================
# USER OUTPUT CLASSES
# ========================================================================

class Display():
    """ SSD1306 OLED (falls back to print() if the OLED is unavailable) """

    width             = 128
    height            = 64
    disp              = None
    font              = None

    def __init__(self, i2c_bus=1, i2c_address=0x3C):
        """ Initialize variables and set up the display """
        if HAVE_OLED:
            try:
                # !!! FIX !!! Verify these arguments against the OLED library
                #             installed on the PocketBeagle.
                self.disp = Adafruit_SSD1306.SSD1306_128_64(rst=None, 
                                                            i2c_bus=i2c_bus, 
                                                            i2c_address=i2c_address)
                self.disp.begin()
                self.disp.clear()
                self.disp.display()
                self.font = ImageFont.load_default()
            except Exception as e:
                print("Display: OLED init failed ({0}); using print()".format(e))
                self.disp = None

    # End def


    def show(self, lines):
        """ Show up to 5 lines of text. """
        if self.disp is None:
            print("[OLED] " + " | ".join(lines))
            return

        image = Image.new("1", (self.width, self.height))
        draw  = ImageDraw.Draw(image)
        for i, line in enumerate(lines[:5]):
            draw.text((0, i * 12), line, font=self.font, fill=255)
        
        self.disp.image(image)
        self.disp.display()

    # End def


    def show_prompt(self, msg1, msg2="", msg3=""):
        """ Show a short prompt / status message. """
        self.show([msg1, msg2, msg3])

    # End def


    def show_result(self, spo2, bpm):
        """ Show the SpO2 / BPM result. """
        spo2_text = "SpO2: {0:.0f} %".format(spo2) if spo2 is not None else "SpO2: --"
        bpm_text  = "BPM:  {0:.0f}".format(bpm)    if bpm  is not None else "BPM:  --"
        self.show([spo2_text, bpm_text, "", "Press to redo"])

    # End def


    def cleanup(self):
        """ Clear the display. """
        if self.disp is not None:
            self.disp.clear()
            self.disp.display()

    # End def

# End class


class DataLogger():
    """ Writes one CSV row per measurement:  time, R, tone, SpO2, BPM """

    path              = None
    file              = None
    writer            = None

    HEADER            = ["time", "R", "tone", "spo2", "bpm"]

    def __init__(self, path="/media/sdcard/oximeter_log.csv"):
        """ Initialize variables and open the log file.
        
        !!! FIX !!!
        """
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            print("DataLogger: {0} missing; logging to current directory".format(directory))
            path = os.path.basename(path)

        self.path   = path
        new_file    = not os.path.isfile(path)
        self.file   = open(path, "a", newline="")
        self.writer = csv.writer(self.file)

        if new_file:
            self.writer.writerow(self.HEADER)
            self.file.flush()

    # End def


    def log(self, R, tone, spo2, bpm):
        """ Append one row (None values are written as blanks). """
        def fmt(v, digits):
            return "" if v is None else round(v, digits)
        
        self.writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S"),
                              fmt(R, 4), fmt(tone, 4), fmt(spo2, 1), fmt(bpm, 1)])
        self.file.flush()

    # End def


    def cleanup(self):
        """ Close the log file. """
        if self.file is not None:
            self.file.close()

    # End def

# End class


# ========================================================================
# APPLICATION
# ========================================================================

class OximeterApp():
    """ Owns all objects and runs the main loop / state machine.

        IDLE -> (button) -> MEASURING -> COMPUTE -> OUTPUT -> IDLE
    """
    measure_time      = None
    sample_rate       = None
    state             = None
    debug             = None

    # Objects
    oximeter          = None
    color_sensor      = None
    button            = None
    processor         = None
    spo2_calc         = None
    tone_classifier   = None
    calibration       = None
    display           = None
    logger            = None

    # Measurement data
    red               = None
    ir                = None
    tone              = None

    def __init__(self, button="P2_2", i2c_bus=1, sample_rate=100, measure_time=10.0,
                       reference_csv="reference_data.csv",
                       log_path="/media/sdcard/oximeter_log.csv", debug=False):
        """ Initialize variables and create all objects """
        self.measure_time  = measure_time
        self.sample_rate   = sample_rate
        self.state         = STATE_IDLE
        self.debug         = debug

        self.red           = []
        self.ir            = []
        self.tone          = None

        # Drivers
        self.oximeter         = MAX30102Driver(i2c_bus=i2c_bus, sample_rate=sample_rate, debug=debug)
        self.color_sensor     = TCS34725Driver(i2c_bus=i2c_bus, debug=debug)
        self.button           = ButtonInput(button)

        # Processing
        self.processor        = SignalProcessor(sample_rate=sample_rate)
        self.spo2_calc        = SpO2Calculator()
        self.tone_classifier  = ToneClassifier(max_count=self.color_sensor.max_count)
        self.calibration      = CalibrationModel(reference_csv, debug=debug)

        # Outputs
        self.display          = Display(i2c_bus=i2c_bus)
        self.logger           = DataLogger(log_path)

    # End def


    def _read_tone(self, num_reads=5):
        """ Average a few color readings and return the tone score. """
        scores = []
        for _ in range(num_reads):
            score = self.tone_classifier.classify(self.color_sensor.read_rgb())
            if score is not None:
                scores.append(score)
            time.sleep(0.06)                               # > integration time
        return sum(scores) / len(scores) if scores else None

    # End def


    def _measure(self):
        """ Collect ~measure_time seconds of red / IR data.
        
           Returns:  True if complete, False if aborted by the button
        """
        target     = int(self.measure_time * self.sample_rate)
        self.red   = []
        self.ir    = []

        self.display.show_prompt("Measuring...", "Hold still", "Button = abort")
        
        self.tone = self._read_tone()
        self.oximeter.flush_fifo()
        
        while len(self.ir) < target:
            red, ir = self.oximeter.read_fifo()
            self.red.extend(red)
            self.ir.extend(ir)

            if self.button.pol():
                return False                               # Aborted

            time.sleep(0.05)       # FIFO holds 32 samples = 320 ms at 100 Hz

        return True

    # End def


    def run(self):
        """ Execute the main program. """
        result = None

        while True:

            # ---- IDLE: wait for the user ------------------------------
            if self.state == STATE_IDLE:
                if self.debug:
                    print("State: IDLE")
                self.display.show_prompt("Pulse Oximeter", "Place finger,", "press button")
                self.button.wait_for_press()
                self.state = STATE_MEASURING

            # ---- MEASURING: read sensors ------------------------------
            elif self.state == STATE_MEASURING:
                if self.debug:
                    print("State: MEASURING")
                self.state = STATE_COMPUTE if self._measure() else STATE_IDLE

            # ---- COMPUTE: filter -> R -> tone -> calibrate ------------
            elif self.state == STATE_COMPUTE:
                if self.debug:
                    print("State: COMPUTE")
                
                sig = self.processor.process(self.red, self.ir)
                
                if not sig["finger"]:
                    self.display.show_prompt("No finger found", "Try again")
                    time.sleep(2)
                    self.state = STATE_IDLE
                    continue

                R        = self.spo2_calc.calc_ratio(sig["ac_red"], sig["dc_red"],
                                                     sig["ac_ir"],  sig["dc_ir"])
                raw_spo2 = self.spo2_calc.estimate_spo2(R)
                spo2     = self.calibration.correct(R, self.tone, raw_spo2)
                
                result   = (R, self.tone, spo2, sig["bpm"])
                self.state = STATE_OUTPUT

            # ---- OUTPUT: display + log --------------------------------
            elif self.state == STATE_OUTPUT:
                if self.debug:
                    print("State: OUTPUT  R={0} tone={1} spo2={2} bpm={3}".format(*result))
                
                self.display.show_result(result[2], result[3])
                self.logger.log(*result)
                
                self.button.wait_for_press()
                self.state = STATE_IDLE

    # End def


    def cleanup(self):
        """ Cleanup the hardware components. """
        self.display.show_prompt("Done")
        
        self.oximeter.cleanup()
        self.color_sensor.cleanup()
        self.button.cleanup()
        self.logger.cleanup()
        self.display.cleanup()

    # End def

# End class



# ------------------------------------------------------------------------
# Main script
# ------------------------------------------------------------------------

if __name__ == '__main__':

    print("Program Start")

    # Create instantiation of the oximeter
    app = OximeterApp(debug=True)

    try:
        # Run the oximeter
        app.run()

    except KeyboardInterrupt:
        # Clean up hardware when exiting
        app.cleanup()

    print("Program Complete")
