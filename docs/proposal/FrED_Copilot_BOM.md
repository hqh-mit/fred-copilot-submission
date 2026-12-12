<!-- Extracted from FrED_Copilot_BOM.xlsx; the .xlsx is the source of truth. -->

## BOM

| FrED Copilot - Purchasing BOM (Amazon / Digi-Key / McMaster-Carr only) |  |  |  |  |  |  |  |  |  |  |  |  |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Prices before shipping and tax. Blue = hardcoded price; yellow rows = Amazon estimates to confirm before ordering. |  |  |  |  |  |  |  |  |  |  |  |  |
| # | Item | Vendor | Vendor P/N | Manufacturer / MPN | Qty | Unit price | Line total | Price status | Stock (11/18) | Link | Notes | Purpose |
| 1.0 | TP-Link TL-SG105 5-port gigabit switch | Amazon | ASIN B00A128S24 | TP-Link TL-SG105 | 1.0 | 17.99 | 17.99 | ESTIMATE - Amazon blocks automated lookups; confirm at checkout |  | Open listing | Shared. Price swings $12-20 with sales. |  |
| 2.0 | Cat6 Ethernet patch cable, 1 ft, snagless | Digi-Key | TL908-ND | Eaton Tripp Lite N201-001-BL | 4.0 | 4.1 | 16.4 | Verified on vendor page 11/18/2026 | 4,219 | Open listing | Pick length after laying out machines; 10+ drops to $3.48 ea. |  |
| 3.0 | SanDisk Ultra 32 GB microSDHC, 2-pack (OPTIONAL) | Amazon | ASIN B08J4HJ98L | SanDisk SDSQUA4-032G-GN6MT | 2.0 | 12.99 | 25.98 | ESTIMATE - Amazon blocks automated lookups; confirm at checkout |  | Open listing | Optional - keeps stock FrED image untouched. | optional |
| 4.0 | Gorilla mini hot glue sticks, 30 ct (0.27 in) | Amazon | Search: Gorilla 3023003 | Gorilla 3023003 | 1.0 | 5.99 | 5.99 | ESTIMATE - Amazon blocks automated lookups; confirm at checkout |  | Open listing | Feedstock A. Confirm FrED preform diameter first. |  |
| 5.0 | Surebonder mini glitter glue sticks, 12-pack variety | Amazon | Search: Surebonder GL-12V | Surebonder GL-12V | 1.0 | 4.99 | 4.99 | ESTIMATE - Amazon blocks automated lookups; confirm at checkout |  | Open listing | Feedstock B for splice-jig feedstock switch. |  |
| 6.0 | NeoPixel Stick, 8x 5050 RGB LED | Digi-Key | 1528-1354-ND | Adafruit 1426 | 4.0 | 5.95 | 23.8 | Verified on vendor page 11/18/2026 | 2,228 | Open listing | 1 per FrED (status light). |  |
| 7.0 | Tactile switch buttons, 12 mm, 10-pack | Digi-Key | 1528-1119-ND | Adafruit 1119 | 1.0 | 2.5 | 2.5 | Verified on vendor page 11/18/2026 | 159 | Open listing | Push-to-talk + stop buttons. |  |
| 8.0 | Mini External USB Stereo Speaker | Digi-Key | 1528-1899-ND | Adafruit 3369 | 1.0 | 12.5 | 12.5 | Verified on vendor page 11/18/2026 | 1,519 | Open listing | Voice interface (optional tier). |  |
| 9.0 | LIS3DH triple-axis accelerometer breakout | Digi-Key | 1528-1516-ND | Adafruit 2809 | 4.0 | 4.95 | 19.8 | Verified on vendor page 11/18/2026 | 884 | Open listing | 1 per FrED. |  |
| 10.0 | INA219 current sensor breakout | Digi-Key | 1528-904-ND | Adafruit 904 | 4.0 | 9.95 | 39.8 | Verified on vendor page 11/18/2026 | 1,111 | Open listing | 1 per FrED (fan + spool motor). |  |
| 11.0 | EVAL-CN0552-PMDZ capacitance board (AD7746) | Digi-Key | 505-EVAL-CN0552-PMDZ-ND | Analog Devices EVAL-CN0552-PMDZ | 1.0 | 43.75 | 43.75 | Verified on vendor page 11/18/2026 | 86 | Open listing | Experimental gauge, one machine. Was $36.01 at Mouser. | another way to measure fiber diameter (puts fiber between two boards and more material generates higher capacitance) |
| 12.0 | 4 Rasberry Pi |  |  |  | 4.0 | 0.0 | 0.0 |  |  |  |  |  |
| 13.0 | Rasberry Pi Touchscreen |  |  |  |  |  | 42.95 |  |  | https://www.amazon.com/dp/B0B44VZTRG?plpRedirect=mhFallback&ref=clp_hp_h_pc&th=1 |  |  |
|  |  |  |  |  |  | Amazon subtotal | 54.95 |  |  |  |  |  |
|  |  |  |  |  |  | Digi-Key subtotal | 158.55 |  |  |  |  |  |
|  |  |  |  |  |  | McMaster-Carr subtotal | 0 |  |  |  |  |  |
|  |  |  |  |  |  | TOTAL | 213.5 |  |  |  |  |  |
|  |  |  |  |  |  | - SD | 187.52 |  |  |  |  |  |
|  |  |  |  |  |  | - Capacitance Board | 143.77 |  |  |  |  |  |
|  |  |  |  |  |  | - Speaker | 131.27 |  |  |  |  |  |
|  |  |  |  |  |  | Accelerometer and Current Sensor on 1 FrED Only | 86.57 |  |  |  |  |  |
| Notes |  |  |  |  |  |  |  |  |  |  |  |  |
| McMaster-Carr: nothing on the list needed it; Digi-Key covers all electronics and the Ethernet cables, Amazon covers the switch, SD cards and glue sticks. |  |  |  |  |  |  |  |  |  |  |  |  |
| Cables moved from Monoprice to Digi-Key (Tripp Lite TL908-ND) so that price is verified rather than estimated. |  |  |  |  |  |  |  |  |  |  |  |  |
| Capacitance board costs $7.74 more at Digi-Key ($43.75) than the Mouser price in the proposal. |  |  |  |  |  |  |  |  |  |  |  |  |
| Amazon prices are estimates: Amazon blocks automated price lookups. Confirm the 4 yellow rows on Amazon and overwrite the blue unit price; totals update. |  |  |  |  |  |  |  |  |  |  |  |  |
| Digi-Key orders under $50 add a shipping charge; the Digi-Key order here is over $100. |  |  |  |  |  |  |  |  |  |  |  |  |
| Already on hand (not purchased): thermistors, resistors, microphones, 4 Raspberry Pis. |  |  |  |  |  |  |  |  |  |  |  |  |
