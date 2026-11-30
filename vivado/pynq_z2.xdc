# PYNQ-Z2 pin assignment for the chess board I/O.
# Pin names are from the PYNQ-Z2 master XDC; compare with the silkscreen before wiring.

# Red column wires on PMOD A, blue row wires on PMOD B, signal 0..3 on pins 1..4 and 4..7 on
# pins 7..10 (pins 5/6/11/12 are GND/3.3 V: nothing there). PMOD pin -> package pin:
#   A: 1 Y18  2 Y19  3 Y16  4 Y17  7 U18  8 U19  9 W18  10 W19
#   B: 1 W14  2 Y14  3 T11  4 T10  7 V16  8 W16  9 V12  10 W13

# PMOD B -> reed matrix rows (outputs, one low at a time). Row 0 = rank 1.
set_property -dict {PACKAGE_PIN W14 IOSTANDARD LVCMOS33} [get_ports {row_n[0]}]
set_property -dict {PACKAGE_PIN Y14 IOSTANDARD LVCMOS33} [get_ports {row_n[1]}]
set_property -dict {PACKAGE_PIN T11 IOSTANDARD LVCMOS33} [get_ports {row_n[2]}]
set_property -dict {PACKAGE_PIN T10 IOSTANDARD LVCMOS33} [get_ports {row_n[3]}]
set_property -dict {PACKAGE_PIN V16 IOSTANDARD LVCMOS33} [get_ports {row_n[4]}]
set_property -dict {PACKAGE_PIN W16 IOSTANDARD LVCMOS33} [get_ports {row_n[5]}]
set_property -dict {PACKAGE_PIN V12 IOSTANDARD LVCMOS33} [get_ports {row_n[6]}]
set_property -dict {PACKAGE_PIN W13 IOSTANDARD LVCMOS33} [get_ports {row_n[7]}]

# Reed matrix columns (inputs, internal pull-up). Column 0 = file a.
# If readings are noisy with long wires, add external 10 k pull-ups to 3.3 V.
# 2026-11-29: PMOD A pins 3/4/9/10 (Y16 Y17 W18 W19) read high once 3+ columns on them are low
# in the same rank (fault follows the pins, not the board). Files a..d moved to Arduino AR1..AR4,
# e/f/g/h on PMOD A pins 1/2/7/8.
set_property -dict {PACKAGE_PIN U12 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[0]}]
set_property -dict {PACKAGE_PIN U13 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[1]}]
set_property -dict {PACKAGE_PIN V13 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[2]}]
set_property -dict {PACKAGE_PIN V15 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[3]}]
set_property -dict {PACKAGE_PIN Y18 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[4]}]
set_property -dict {PACKAGE_PIN Y19 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[5]}]
set_property -dict {PACKAGE_PIN U18 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[6]}]
set_property -dict {PACKAGE_PIN U19 IOSTANDARD LVCMOS33 PULLUP true} [get_ports {col_n[7]}]

# Arduino header AR0 -> WS2812B data in (3.3 V logic; see the manual about level shifting).
set_property -dict {PACKAGE_PIN T14 IOSTANDARD LVCMOS33} [get_ports led_din]

# HDMI out (TMDS pairs as in the PYNQ-Z2 base overlay constraints).
set_property -dict {PACKAGE_PIN L16 IOSTANDARD TMDS_33} [get_ports hdmi_tx_clk_p]
set_property -dict {PACKAGE_PIN L17 IOSTANDARD TMDS_33} [get_ports hdmi_tx_clk_n]
set_property -dict {PACKAGE_PIN K17 IOSTANDARD TMDS_33} [get_ports {hdmi_tx_data_p[0]}]
set_property -dict {PACKAGE_PIN K18 IOSTANDARD TMDS_33} [get_ports {hdmi_tx_data_n[0]}]
set_property -dict {PACKAGE_PIN K19 IOSTANDARD TMDS_33} [get_ports {hdmi_tx_data_p[1]}]
set_property -dict {PACKAGE_PIN J19 IOSTANDARD TMDS_33} [get_ports {hdmi_tx_data_n[1]}]
set_property -dict {PACKAGE_PIN J18 IOSTANDARD TMDS_33} [get_ports {hdmi_tx_data_p[2]}]
set_property -dict {PACKAGE_PIN H18 IOSTANDARD TMDS_33} [get_ports {hdmi_tx_data_n[2]}]
set_property -dict {PACKAGE_PIN R19 IOSTANDARD LVCMOS33} [get_ports {hdmi_tx_hpd[0]}]

# The PS clock, the pixel clock (with rgb2dvi's serial clocks) and the video stream clock only meet
# in asynchronous FIFOs and synchronisers. (Synthesis reports "no valid object" for this line because
# the IP clocks do not exist yet at that stage; implementation applies it.)
set_clock_groups -asynchronous -group [get_clocks clk_fpga_0] \
    -group [get_clocks -include_generated_clocks clk_out1_system_pixclk_0] \
    -group [get_clocks clk_out2_system_pixclk_0]

# Slow asynchronous board I/O: no timing relationship to the clock.
set_false_path -to   [get_ports {row_n[*] led_din hdmi_tx_hpd[*]}]
set_false_path -from [get_ports {col_n[*]}]
