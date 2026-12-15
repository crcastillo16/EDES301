# Inclusive Pulse Oximeter (EDES301 Project 2)

A custom PCB that carries a PocketBeagle and three I2C modules to make a pulse oximeter that accounts for skin pigmentation.

- **TCS34725** RGB color sensor reads the patient's fingertip color to estimate skin pigmentation.
- **MAX30102** pulse oximeter and heart-rate module measures blood oxygen (SpO2) and pulse.
- **SSD1306** 128x64 I2C OLED shows the readings.
- **PocketBeagle** reads both sensors, applies the pigmentation information to the oximetry reading, and drives the display.

Cristian Castillo, EDES301, Rice University

## Board summary

Board size is 4.0" x 2.0"
2 Layers, front and back
Front (F.Cu) contains the SSD1306 OLED, MAX30102, TCS34725 (finger rest area)
Back (B.Cu) contains the PocketBeagle, R1, R2 (I2C pull-ups)

The three modules sit on the front so a fingertip can rest on both sensors. The PocketBeagle and the pull-up resistors are on the back. The mechanical drawing is in `docs/`.

## System connections

All three modules share one I2C bus, so no multiplexer is needed.

SSD1306 OLED is the display with address 0x3C
MAX30102 measures oxygen levels and pulse with address 0x57
TCS34725 measures the skin pigmentation of the patient with address 0x29

- Power: 3.3 V from the PocketBeagle to all modules.
- SDA and SCL: shared by all three modules, from the PocketBeagle I2C1 pins (as labeled in the schematic).
- R1 and R2: 4.7 kOhm pull-ups on SDA and SCL to 3.3 V.
- Optional interrupt lines (INT) are broken out to PocketBeagle GPIOs.

## Library components created

These are in `hardware/` (symbols in the `.kicad_sym` file, footprints in the `.pretty` folder):

1. `SSD1306_OLED`: symbol and footprint (4-pin I2C OLED module)
2. `MAX30102`: symbol and footprint (pulse oximeter module)
3. `TCS34725_Module`: symbol and footprint (Adafruit product 1334, 7-pin header)
4. PocketBeagle: symbol and footprint (copied into the project library)
5. Resistor: symbol and footprint (copied into the project library)

Note that all design rules were followed in accordance with the assignment description.

Ground is a copper pour on the back layer.

## Notes

- The OLED's 4-pin header sits in the open area between the PocketBeagle's two rows of pads, because there is no other room for it on a 4" x 2" board. This triggers four "PTH inside courtyard" DRC errors, which are intentional and have been excluded.
- The module footprints were drawn from the physical breakout boards. Check dimensions again before ordering a different brand of module.

## Repository layout

project_02/
  README.md
  schematic.pdf        schematic export
  bom.csv              bill of materials
  docs/                mechanical block diagram (PPTX), top and bottom board screenshots
  hardware/            .kicad_pro, .kicad_sch, .kicad_pcb, .kicad_sym, .pretty
  MFG/                 gerbers and drill files

## Bill of materials

See `bom.csv` for the full list (designator, manufacturer / MPN, quantity, description).

| Designator | Part Name | Manufacturer | Description | Qty |
|---|---|---|---|---|
| U1 | PocketBeagle (102110780) | BeagleBoard.org | Main single computer for module | 1 |
| U2 | MAX30102 pulse oximeter module | Analog Devices | responsible for biometrics | 1 |
| U3 | SSD1306 128x64 I2C OLED module (B011) | Hosyond | Displays pulse, oxygen value raw, and corrected oxygen value | 1 |
| U4 | TCS34725 RGB color sensor module | Adafruit | Reads skin pigment of subject | 1 |
| R1, R2 | 4.7 kOhm 1% resistor, 0603 (RMCF0603FT4K70) | Stackpole Electronics | Used in the case of parts requiring a pull-up resistor | 2 |

## How to open

1. Clone the repository.
2. Open `project_02/hardware/inclusive_pulse_ox.kicad_pro` in KiCad 10.
3. The project libraries load automatically from the project folder.

## Manufacturing

Gerbers and drill files are in `MFG/`. The board was uploaded to MacroFab for quotes (through-hole parts marked DNP where allowed).

## Acknowledgements and AI assistance

This project was designed by Cristian Castillo for EDES301. The KiCad design files (symbols, footprints, schematic, PCB layout, routing, logo and gerbers) were created by Cristian in KiCad.

Claude (Anthropic, model Claude Sonnet 5.5) assisted as a co-author throughout the project:
- Explained the KiCad workflow and answered questions as the design was built.
- Created the mechanical block diagram draft and the board placement diagram.
- Helped draft the README and bill of materials.
- Pushed the files Cristian provided to this GitHub repository (organizing them into `docs`, `hardware` and `MFG`) and made the commits. Those commits carry a `Co-Authored-By: Claude` trailer. One change was made to the project files: the symbol library path in `hardware/sym-lib-table` was changed from an absolute Windows path to `${KIPRJMOD}` so the project opens on any computer.

All design decisions and the final files were reviewed and provided by Cristian.
