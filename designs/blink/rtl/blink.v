// SPDX-License-Identifier: MIT
// LED blink: toggles led every HALF_PERIOD clocks, so one on/off cycle takes 2 * HALF_PERIOD clocks.
// The defaults give 1 Hz from a 50 MHz clock. COUNTER_WIDTH must be wide enough to hold HALF_PERIOD - 1.
// rst_n is a synchronous, active-low reset: it turns the LED off and restarts the period.
module blink #(
    parameter integer HALF_PERIOD   = 25000000,
    parameter integer COUNTER_WIDTH = 25
) (
    input  wire clk,
    input  wire rst_n,
    output reg  led
);
    reg [COUNTER_WIDTH-1:0] counter;

    always @(posedge clk) begin
        if (!rst_n) begin
            counter <= {COUNTER_WIDTH{1'b0}};
            led     <= 1'b0;
        end else if (counter == HALF_PERIOD - 1) begin
            counter <= {COUNTER_WIDTH{1'b0}};
            led     <= ~led;
        end else begin
            counter <= counter + 1'b1;
        end
    end
endmodule
