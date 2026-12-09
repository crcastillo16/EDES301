# EDES301
Repository for EDES301 Work

This file provides instructions for using the software as for the pulse oximeter. Below is the insturctions for operating and building the software. At the end of of the file will include a link for the Hackster.io 

# ------------------------------------------------
Digital Code Instructions
# ------------------------------------------------

To build the software, begin by importing all of the necessary modules / packages. The include the following:

argparse
json
math
os
subprocess
sys
time
deque from collections
smbus2 (must be installed with pip3 install smbus2)

All of these will be used in the code moving forwards. Begin by ensuring that your I2C Bus is correctly connected on the PocketBeagle (1) or (2) based on I2C1 or I2C2. The rest of the settigns should be based on the part being used, so if any replacements occur (such as a different OLED screen) you may want to adjust these settings under "To users who downloaded off hackster.io" to fit your configuration. Other important adjustable options include:

SAMPLE_RATE_HZ -> match with the SpO2 configuration
WINDOW_SECONDS -> must address based on your requested time
LED_CURRENT_REG -> Adjust on the intensity of the LED
FINGER_MIN_IR -> signal that will trigger "no finger present" warning. Adjust sensitivity
REFRESH_SECONDS -> How often the live dashboard for pulse changes
WAVE_SECONDS -> Scale of waveform.
WAVE_WIDTH -> Width of the terminal waveform.

LED_PIN_NMAE -> alter based off the LED pin that is wired.

For the section that is under "Literature-Based Skin-Tone Correction" do not change anything. This is the correction for skin tone and pulse oximetry that makes the program non racist. 

For the section that is under "SSD1306 128x64" do not edit any of this. it designates values to each letter and character that will be important.

For the section that is under "MAX30102 Pulse Oximeter Sensor" do not change anything

For the section that is under "TCS34725 White LED Control" do not change anything.

# --------------------------------------------------
CONTROLS
# --------------------------------------------------

The system requires no internet connection, and can be controlled with simple bash controls. Typing

sudo python3 pulse_ox.py white will require you to hold up a piece of white paper to the sensor in order to get a reference and save it as white_reference.json. The C valye should be below 60000 in the response to ensure that a good reference point was developed. 

sudo python3 pulse_ox.py run will actually run the code, and lead to the following instructions displayed on screen:

finger over white LED (4 second) -> move finger -> finger over Pulse_Ox (stay for however long you need).

It can be stopped by pressting ctrl + C. Re run as necessary.

*NOTE*: calibration needs to only occur once. After the inital calibration value is stored, you can do what you need to. 

# --------------------------------------------------
HACKSTER.IO PAGE
# --------------------------------------------------

The physical build (parts list, schematic, build instructions, and project video) is documented on Hackster.io:

https://www.hackster.io/cristian-castillo2/inclusive-pulse-oximeter-with-a-pocketbeagle-f884aa

Thank you for downloading this! If you have any questions, please email crc16@gmail.com :D
