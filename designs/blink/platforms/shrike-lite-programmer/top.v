// SPDX-License-Identifier: MIT
// blink on the Vicharak Shrike-Lite (Renesas ForgeFPGA SLG47910V): the user LED on GPIO16 blinks at 1 Hz.
// The clock is the FPGA's internal 50 MHz oscillator. Pins are assigned in the I/O Planner (see BUILD.md);
// iopad_external_pin marks the ports that it connects to the device's pads and hard blocks.
(* top *)
module top (
    (* iopad_external_pin, clkbuf_inhibit *) input  wire clk,     // internal 50 MHz oscillator output
    (* iopad_external_pin *)                 output wire osc_en,  // oscillator enable: always on
    (* iopad_external_pin *)                 output wire led,     // GPIO16 output, active-high
    (* iopad_external_pin *)                 output wire led_oe   // GPIO16 output enable: always driven
);
    assign osc_en = 1'b1;
    assign led_oe = 1'b1;

    // Power-on reset: no reset pin is used. The register is 0 after configuration and fills with ones,
    // which holds rst_n low for the first four clocks.
    reg [3:0] por = 4'b0000;
    always @(posedge clk) por <= {por[2:0], 1'b1};

    blink #(
        .HALF_PERIOD  (25000000),
        .COUNTER_WIDTH(25)
    ) u_blink (
        .clk  (clk),
        .rst_n(por[3]),
        .led  (led)
    );
endmodule
