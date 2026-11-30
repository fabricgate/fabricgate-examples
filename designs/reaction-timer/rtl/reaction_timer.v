// Reaction timer: after a pseudo-random wait, top.v lights the LEDs and the timer counts clocks until the button is
// pressed. Byte addresses from BASE:
//   +0x0 CTRL   (wo): [0] starts a round (from any state, a round in progress included), [1] clears BEST. Reads 0
//   +0x4 STATUS (ro): 0 idle, 1 waiting, 2 go (counting), 3 done, 4 foul (pressed while waiting)
//   +0x8 CYCLES (ro): clocks from go to the press, of the last done round (a foul leaves it); stops at 2^32 - 1
//   +0xC BEST   (ro): the smallest CYCLES since power-on or the last clear, 0 for none
// The wait is MIN_WAIT plus a number below 2^RAND_BITS clocks: the free-running LFSR's low bits when the round starts,
// so it depends on when the host writes CTRL. The button is not debounced on purpose: the round ends at the first
// sampled press, so the contact bounce after it cannot count, while a debounce would add its window to every time.
module reaction_timer #(
    parameter BASE      = 32'h0000_7000,
    parameter MIN_WAIT  = 27_000_000,  // 1 s at 27 MHz
    parameter RAND_BITS = 26           // plus up to 2.49 s at 27 MHz (MIN_WAIT + 2^RAND_BITS must fit 32 bits)
) (
    input             clk,
    input             rst,
    input      [29:0] bus_adr,
    input      [31:0] bus_dat_w,
    input             bus_we,
    input             bus_stb,
    output reg [31:0] bus_dat_r = 32'd0,
    output reg        bus_ack = 1'b0,
    output            hit,
    input             pressed,  // 1 = pressed (top.v inverts an active-low pin)
    output            armed,    // waiting or go: top.v hands the LEDs to the timer
    output            go        // go: the LEDs light
);
    localparam IDLE = 3'd0, WAITING = 3'd1, GO = 3'd2, DONE = 3'd3, FOUL = 3'd4;

    wire [29:0] rel = bus_adr - BASE[31:2];
    assign hit = (bus_adr >= BASE[31:2]) && (rel < 4);
    wire ctrl_wr = bus_stb && bus_we && hit && !bus_ack && rel[1:0] == 2'd0;

    reg [1:0]  sync = 2'b00;  // the pin is asynchronous: two flip-flops before it is used
    reg [31:0] lfsr = 32'd1;  // x^32 + x^22 + x^2 + x + 1, maximal length; never 0
    reg [2:0]  state = IDLE;
    reg [31:0] count = 32'd0;  // waiting: clocks left; go: clocks since go
    reg [31:0] cycles = 32'd0, best = 32'd0;
    assign armed = state == WAITING || state == GO;
    assign go = state == GO;

    always @(posedge clk) begin
        bus_ack <= !rst && bus_stb && !bus_ack;
        if (!hit) bus_dat_r <= 32'd0;
        else case (rel[1:0])
            2'd0:    bus_dat_r <= 32'd0;  // CTRL is write-only
            2'd1:    bus_dat_r <= {29'd0, state};
            2'd2:    bus_dat_r <= cycles;
            default: bus_dat_r <= best;
        endcase

        sync <= {sync[0], pressed};
        lfsr <= {1'b0, lfsr[31:1]} ^ (lfsr[0] ? 32'h8020_0003 : 32'd0);
        if (rst) begin
            state <= IDLE; count <= 32'd0; cycles <= 32'd0; best <= 32'd0;
        end else begin
            if (ctrl_wr && bus_dat_w[0]) begin
                state <= WAITING; count <= MIN_WAIT + lfsr[RAND_BITS-1:0];
            end else case (state)
                WAITING:
                    if (sync[1]) state <= FOUL;
                    else if (count == 32'd0) state <= GO;
                    else count <= count - 1'b1;
                GO:
                    if (sync[1]) begin
                        state <= DONE; cycles <= count;
                        if (best == 32'd0 || count < best) best <= count;
                    end else if (~&count)
                        count <= count + 1'b1;
                default: ;
            endcase
            if (ctrl_wr && bus_dat_w[1]) best <= 32'd0;
        end
    end
endmodule
