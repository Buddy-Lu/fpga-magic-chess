# build.tcl - PYNQ-Z2 overlay: Zynq PS + magic_chess on AXI GP0 + 720p HDMI output.
#   vivado -mode batch -source vivado/build.tcl                 full build -> vivado/out/magic_chess.{bit,hwh}
#   vivado -mode batch -source vivado/build.tcl -tclargs synth  stop after synthesis (quick check)
#   vivado -mode batch -source vivado/build.tcl -tclargs bit 50    PL clock in MHz (default below)
#   vivado -mode batch -source vivado/build.tcl -tclargs bit 50 2  two LEDs per square (60 LED/m strip)
#
# FCLK_MHZ is the calibration knob for timing: if the timing summary shows negative
# slack, lower it. The value is passed to the RTL so reed/LED timing stays correct.
set mode     [expr {[llength $argv] > 0 ? [lindex $argv 0] : "bit"}]
# ponytail: 25 MHz because the search's GEN path is ~28 ns (46 levels); pipeline it to get 50 back.
set FCLK_MHZ [expr {[llength $argv] > 1 ? [lindex $argv 1] : 25}]
set LEDS_PER_SQ [expr {[llength $argv] > 2 ? [lindex $argv 2] : 1}]

set here [file dirname [file normalize [info script]]]
set root [file dirname $here]

set_param general.maxThreads 8  ;# Windows default is 2
# PYNQ-Z2 board files from Xilinx/XilinxBoardStore (boards/TUL/pynq-z2), if not installed in Vivado.
if {[file isdirectory $here/boards]} { set_param board.repoPaths [list $here/boards] }
create_project -force magic_chess $here/build -part xc7z020clg400-1
# Keep the synthesized block-design IPs (PS, VDMA, SmartConnect, ...) outside build/, which
# create_project -force wipes, so later builds reuse them unless their configuration changes.
config_ip_cache -use_cache_location $here/ipcache
# The PS must be configured like the board (50 MHz crystal, 1000 MHz I/O PLL): pynq programs only
# the FCLK dividers from the .hwh, so with Vivado's generic PS the 50 MHz clock comes out as 31.25 MHz.
# Board files: https://github.com/Xilinx/XilinxBoardStore or TUL's pynq-z2.zip, in <Vivado>/data/boards/board_files.
set board [get_board_parts -quiet tul.com.tw:pynq-z2:part0:*]
if {$board eq ""} { error "PYNQ-Z2 board files are not installed in Vivado" }
set_property board_part [lindex $board end] [current_project]
set_property ip_repo_paths $here/ip/digilent [current_project]  ;# rgb2dvi (MIT, from Digilent/vivado-library)
update_ip_catalog
add_files [concat [glob $root/rtl/*.sv] [glob $root/rtl/*.v]]
add_files -fileset constrs_1 $here/pynq_z2.xdc
update_compile_order -fileset sources_1

create_bd_design system
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7 ps7
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 \
    -config {make_external "FIXED_IO, DDR" apply_board_preset "1"} [get_bd_cells ps7]
set_property -dict [list \
    CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ $FCLK_MHZ \
    CONFIG.PCW_EN_CLK1_PORT 1 \
    CONFIG.PCW_FPGA1_PERIPHERAL_FREQMHZ 50 \
    CONFIG.PCW_USE_M_AXI_GP0 1 \
    CONFIG.PCW_USE_S_AXI_HP0 1 \
    CONFIG.PCW_USE_FABRIC_INTERRUPT 1 \
    CONFIG.PCW_IRQ_F2P_INTR 1 \
] [get_bd_cells ps7]

create_bd_cell -type module -reference magic_chess chess
set_property -dict [list CONFIG.CLK_HZ [expr {$FCLK_MHZ * 1000000}] CONFIG.LEDS_PER_SQ $LEDS_PER_SQ] [get_bd_cells chess]
apply_bd_automation -rule xilinx.com:bd_rule:axi4 \
    -config {Master /ps7/M_AXI_GP0 Clk_master Auto Clk_slave Auto Clk_xbar Auto} \
    [get_bd_intf_pins chess/s_axi]

create_bd_port -dir O -from 7 -to 0 row_n
create_bd_port -dir I -from 7 -to 0 col_n
create_bd_port -dir O led_din
connect_bd_net [get_bd_ports row_n]   [get_bd_pins chess/row_n]
connect_bd_net [get_bd_ports col_n]   [get_bd_pins chess/col_n]
connect_bd_net [get_bd_ports led_din] [get_bd_pins chess/led_din]

# ---- HDMI output: frame buffer in PS memory -> AXI VDMA -> AXI4-Stream to video -> rgb2dvi ----
# Fixed 1280x720 @ 60 Hz, so software only has to hand frames to the VDMA (see sw/pynq/hdmi.py).
# Two video clocks, as in the PYNQ base overlay: pixels leave on 74.25 MHz, but the VDMA and its
# memory port run faster (about 100 MHz) and feed the output through an asynchronous FIFO, so the
# stream can catch up after a stalled memory read.
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz pixclk
set_property -dict [list CONFIG.PRIM_SOURCE Global_buffer CONFIG.CLKOUT1_REQUESTED_OUT_FREQ 74.25 \
    CONFIG.CLKOUT2_USED true CONFIG.CLKOUT2_REQUESTED_OUT_FREQ 100 CONFIG.USE_RESET false] [get_bd_cells pixclk]
# Fixed 50 MHz from FCLK1, so the video clocks do not depend on the PL clock chosen above.
connect_bd_net [get_bd_pins ps7/FCLK_CLK1] [get_bd_pins pixclk/clk_in1]
foreach r {rst_pix rst_vid} {
    create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset $r
    connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins $r/ext_reset_in]
    connect_bd_net [get_bd_pins pixclk/locked]     [get_bd_pins $r/dcm_locked]
}

create_bd_cell -type ip -vlnv xilinx.com:ip:axi_vdma axi_vdma_0
set_property -dict [list CONFIG.c_include_s2mm 0 CONFIG.c_num_fstores 4 CONFIG.c_mm2s_genlock_mode 0 \
    CONFIG.c_m_axis_mm2s_tdata_width 24 CONFIG.c_mm2s_linebuffer_depth 4096 \
    CONFIG.c_mm2s_max_burst_length 32] [get_bd_cells axi_vdma_0]
apply_bd_automation -rule xilinx.com:bd_rule:axi4 \
    -config {Master /ps7/M_AXI_GP0 Clk_master Auto Clk_slave Auto Clk_xbar Auto} \
    [get_bd_intf_pins axi_vdma_0/S_AXI_LITE]
# Frame data goes to the PS through HP0 (AXI3), so a SmartConnect converts from the VDMA's AXI4.
create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect video_mem
set_property CONFIG.NUM_SI 1 [get_bd_cells video_mem]
connect_bd_intf_net [get_bd_intf_pins axi_vdma_0/M_AXI_MM2S] [get_bd_intf_pins video_mem/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins video_mem/M00_AXI]     [get_bd_intf_pins ps7/S_AXI_HP0]

# Timing generator free-runs (the monitor gets a valid signal before any frame is written);
# the stream-to-video bridge locks the VDMA's frames onto it.
create_bd_cell -type ip -vlnv xilinx.com:ip:v_tc vtc
set_property -dict [list CONFIG.HAS_AXI4_LITE false CONFIG.enable_detection false \
    CONFIG.VIDEO_MODE 720p] [get_bd_cells vtc]
create_bd_cell -type ip -vlnv xilinx.com:ip:v_axi4s_vid_out vid_out
set_property -dict [list CONFIG.C_HAS_ASYNC_CLK 1 CONFIG.C_VTG_MASTER_SLAVE 1 \
    CONFIG.C_ADDR_WIDTH 12] [get_bd_cells vid_out]
connect_bd_intf_net [get_bd_intf_pins axi_vdma_0/M_AXIS_MM2S] [get_bd_intf_pins vid_out/video_in]
connect_bd_intf_net [get_bd_intf_pins vtc/vtiming_out]        [get_bd_intf_pins vid_out/vtiming_in]

# rgb2dvi makes its own 5x serial clock; 74.25 MHz needs the MMCM (x10 = 742.5 MHz is below a PLL's range).
create_bd_cell -type ip -vlnv digilentinc.com:ip:rgb2dvi rgb2dvi
set_property -dict [list CONFIG.kClkRange 2 CONFIG.kClkPrimitive MMCM CONFIG.kRstActiveHigh true] [get_bd_cells rgb2dvi]
connect_bd_intf_net [get_bd_intf_pins vid_out/vid_io_out] [get_bd_intf_pins rgb2dvi/RGB]
create_bd_intf_port -mode Master -vlnv digilentinc.com:interface:tmds_rtl:1.0 hdmi_tx
connect_bd_intf_net [get_bd_intf_pins rgb2dvi/TMDS] [get_bd_intf_ports hdmi_tx]
# Held high, as in the PYNQ base overlay.
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant one
create_bd_port -dir O -from 0 -to 0 hdmi_tx_hpd
connect_bd_net [get_bd_pins one/dout] [get_bd_ports hdmi_tx_hpd]

# Pixel side.
connect_bd_net [get_bd_pins pixclk/clk_out1] [get_bd_pins rst_pix/slowest_sync_clk] \
    [get_bd_pins vtc/clk] [get_bd_pins vid_out/vid_io_out_clk] [get_bd_pins rgb2dvi/PixelClk]
connect_bd_net [get_bd_pins rst_pix/peripheral_aresetn] [get_bd_pins vtc/resetn]
connect_bd_net [get_bd_pins rst_pix/peripheral_reset]   [get_bd_pins vid_out/vid_io_out_reset] [get_bd_pins rgb2dvi/aRst]
# Stream and memory side.
connect_bd_net [get_bd_pins pixclk/clk_out2] [get_bd_pins rst_vid/slowest_sync_clk] \
    [get_bd_pins axi_vdma_0/m_axi_mm2s_aclk] [get_bd_pins axi_vdma_0/m_axis_mm2s_aclk] \
    [get_bd_pins video_mem/aclk] [get_bd_pins ps7/S_AXI_HP0_ACLK] [get_bd_pins vid_out/aclk]
connect_bd_net [get_bd_pins rst_vid/interconnect_aresetn] [get_bd_pins video_mem/aresetn]
connect_bd_net [get_bd_pins rst_vid/peripheral_aresetn]   [get_bd_pins vid_out/aresetn]

# Bridge status for software: bit 0 locked, bit 1 FIFO underflow, bit 2 FIFO overflow. The GPIO's
# interrupt status register latches any change, so a lost lock is seen even when polled later.
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_gpio video_status
set_property -dict [list CONFIG.C_GPIO_WIDTH 3 CONFIG.C_ALL_INPUTS 1 CONFIG.C_INTERRUPT_PRESENT 1] [get_bd_cells video_status]
apply_bd_automation -rule xilinx.com:bd_rule:axi4 \
    -config {Master /ps7/M_AXI_GP0 Clk_master Auto Clk_slave Auto Clk_xbar Auto} \
    [get_bd_intf_pins video_status/S_AXI]
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat status_bits
set_property CONFIG.NUM_PORTS 3 [get_bd_cells status_bits]
connect_bd_net [get_bd_pins vid_out/locked]    [get_bd_pins status_bits/In0]
connect_bd_net [get_bd_pins vid_out/underflow] [get_bd_pins status_bits/In1]
connect_bd_net [get_bd_pins vid_out/overflow]  [get_bd_pins status_bits/In2]
connect_bd_net [get_bd_pins status_bits/dout]  [get_bd_pins video_status/gpio_io_i]

# pynq's VDMA driver wants the frame interrupt reachable from the PS, through an AXI interrupt controller.
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_intc intc
apply_bd_automation -rule xilinx.com:bd_rule:axi4 \
    -config {Master /ps7/M_AXI_GP0 Clk_master Auto Clk_slave Auto Clk_xbar Auto} \
    [get_bd_intf_pins intc/s_axi]
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat irqs
set_property CONFIG.NUM_PORTS 1 [get_bd_cells irqs]
connect_bd_net [get_bd_pins axi_vdma_0/mm2s_introut] [get_bd_pins irqs/In0]
connect_bd_net [get_bd_pins irqs/dout] [get_bd_pins intc/intr]
connect_bd_net [get_bd_pins intc/irq]  [get_bd_pins ps7/IRQ_F2P]

assign_bd_address
validate_bd_design
save_bd_design

set bd [get_files system.bd]
make_wrapper -files $bd -top
add_files -norecurse $here/build/magic_chess.gen/sources_1/bd/system/hdl/system_wrapper.v
set_property top system_wrapper [current_fileset]
update_compile_order -fileset sources_1

launch_runs synth_1 -jobs 8
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} { error "synthesis failed" }
file mkdir $here/out
open_run synth_1
report_utilization -file $here/out/utilization_synth.rpt
if {$mode eq "synth"} {
    report_timing_summary -file $here/out/timing_synth.rpt
    puts "synth done: see vivado/out/"
    exit
}
close_design

launch_runs impl_1 -to_step write_bitstream -jobs 8
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} { error "implementation failed" }
open_run impl_1
report_utilization    -file $here/out/utilization.rpt
report_timing_summary -file $here/out/timing.rpt
puts "WNS [get_property SLACK [get_timing_paths -max_paths 1 -setup]] ns at $FCLK_MHZ MHz"

# PYNQ needs the .bit and the .hwh side by side with the same base name.
file copy -force $here/build/magic_chess.runs/impl_1/system_wrapper.bit $here/out/magic_chess.bit
file copy -force [lindex [glob $here/build/magic_chess.gen/sources_1/bd/system/hw_handoff/system.hwh] 0] \
    $here/out/magic_chess.hwh
puts "bitstream done: vivado/out/magic_chess.bit + .hwh"
