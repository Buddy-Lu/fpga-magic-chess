# build.tcl - PYNQ-Z2 overlay: Zynq PS + magic_chess on AXI GP0.
#   vivado -mode batch -source vivado/build.tcl                 full build -> vivado/out/magic_chess.{bit,hwh}
#   vivado -mode batch -source vivado/build.tcl -tclargs synth  stop after synthesis (quick check)
#   vivado -mode batch -source vivado/build.tcl -tclargs bit 50    PL clock in MHz (default below)
#   vivado -mode batch -source vivado/build.tcl -tclargs bit 50 2  two LEDs per square (60 LED/m strip)
#
# FCLK_MHZ is the calibration knob for timing: if the timing summary shows negative
# slack, lower it. The value is passed to the RTL so reed/LED timing stays correct.
set mode     [expr {[llength $argv] > 0 ? [lindex $argv 0] : "bit"}]
set FCLK_MHZ [expr {[llength $argv] > 1 ? [lindex $argv 1] : 50}]
set LEDS_PER_SQ [expr {[llength $argv] > 2 ? [lindex $argv 2] : 1}]

set here [file dirname [file normalize [info script]]]
set root [file dirname $here]

create_project -force magic_chess $here/build -part xc7z020clg400-1
add_files [concat [glob $root/rtl/*.sv] [glob $root/rtl/*.v]]
add_files -fileset constrs_1 $here/pynq_z2.xdc
update_compile_order -fileset sources_1

create_bd_design system
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7 ps7
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 \
    -config {make_external "FIXED_IO, DDR"} [get_bd_cells ps7]
set_property -dict [list \
    CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ $FCLK_MHZ \
    CONFIG.PCW_USE_M_AXI_GP0 1 \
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
