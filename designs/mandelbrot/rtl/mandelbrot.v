// Mandelbrot escape-time iterator in signed Q4.28 fixed point (value = register / 2^28, range -8 to 8).
// Byte addresses from BASE:
//   +0x0  CX       (rw): real part of c
//   +0x4  CY       (rw): imaginary part of c; a write starts the calculation with this CY and the CX and MAX_ITER
//                        written before it (a write while busy starts over)
//   +0x8  MAX_ITER (rw): iteration limit, 16 bits
//   +0xC  STATUS   (ro): [0] busy
//   +0x10 ITER     (ro): iterations until |z|^2 > 4, or MAX_ITER if it never escapes; final once busy is 0
// From z = 0, each iteration first checks |z|^2 > 4 (exact, on the full products), then z = z^2 + c with each product
// shifted right by 28 (floor). Python's reference: x, y = ((xx - yy) >> 28) + cx, (xy >> 27) + cy. Nothing wraps:
// z1 = c can be any value, but its products fit 64 bits, their sum 65 bits, and if |c| > 2 it escapes at the next
// check; otherwise |c| <= 2 and every z that passes the check has |z| <= 2, so the next one is at most 6 (< 8).
// An iteration takes two clocks: the three products are registered, so a DSP multiplier's delay is a path of its own.
module mandelbrot #(
    parameter BASE = 32'h0000_7000
) (
    input             clk,
    input             rst,
    input      [29:0] bus_adr,
    input      [31:0] bus_dat_w,
    input             bus_we,
    input             bus_stb,
    output reg [31:0] bus_dat_r = 32'd0,
    output reg        bus_ack = 1'b0,
    output            hit
);
    wire [29:0] rel = bus_adr - BASE[31:2];
    assign hit = (bus_adr >= BASE[31:2]) && (rel < 5);
    wire wr = bus_stb && bus_we && hit && !bus_ack;

    reg signed [31:0] cx = 32'sd0, cy = 32'sd0;
    reg        [15:0] max_iter = 16'd0;
    reg signed [31:0] c_re = 32'sd0;  // CX and MAX_ITER as they were at the start
    reg        [15:0] limit = 16'd0;
    reg               busy = 1'b0, mul_done = 1'b0;
    reg        [15:0] n = 16'd0;
    reg signed [31:0] x = 32'sd0, y = 32'sd0;
    reg signed [63:0] xx = 64'sd0, yy = 64'sd0, xy = 64'sd0;
    wire signed [64:0] mag = xx + yy;  // |z|^2 in Q8.56, up to 2 * 64: one bit wider than a product
    wire signed [64:0] re = xx - yy;

    always @(posedge clk) begin
        bus_ack <= !rst && bus_stb && !bus_ack;
        if (!hit) bus_dat_r <= 32'd0;
        else case (rel[2:0])
            3'd0:    bus_dat_r <= cx;
            3'd1:    bus_dat_r <= cy;
            3'd2:    bus_dat_r <= {16'd0, max_iter};
            3'd3:    bus_dat_r <= {31'd0, busy};
            default: bus_dat_r <= {16'd0, n};
        endcase

        if (rst) begin
            cx <= 32'sd0; cy <= 32'sd0; max_iter <= 16'd0; busy <= 1'b0; n <= 16'd0;
        end else begin
            if (wr && rel[2:0] == 3'd0) cx <= bus_dat_w;
            if (wr && rel[2:0] == 3'd2) max_iter <= bus_dat_w[15:0];
            if (wr && rel[2:0] == 3'd1) begin
                cy <= bus_dat_w; c_re <= cx; limit <= max_iter;
                busy <= 1'b1; mul_done <= 1'b0; n <= 16'd0; x <= 32'sd0; y <= 32'sd0;
            end else if (busy && !mul_done) begin  // clock 1: the products of z
                xx <= x * x; yy <= y * y; xy <= x * y; mul_done <= 1'b1;
            end else if (busy) begin  // clock 2: stop, or the next z
                mul_done <= 1'b0;
                if (n == limit || mag > (65'sd4 <<< 56)) busy <= 1'b0;
                else begin
                    x <= re[59:28] + c_re; y <= xy[58:27] + cy; n <= n + 1'b1;
                end
            end
        end
    end
endmodule
