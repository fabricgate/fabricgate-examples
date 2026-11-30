// WS2812 RGB LED controller for one LED: sends the colour over and over (about 3,000 frames a second at 27 MHz).
// Byte addresses from BASE:
//   +0x0 COLOR      (rw): 0xRRGGBB for mode 0 (and the colour that breathes in mode 2)
//   +0x4 MODE       (rw): 0 solid, 1 rainbow (cycles through the hues), 2 breathing (COLOR fades in and out); 3 = 0
//   +0x8 SPEED      (rw): the animation phase (16 bits) moves on by SPEED every TICK clocks (1 ms):
//                         one cycle takes 65.536 s / SPEED, and 0 holds it (above 32768 it aliases)
//   +0xC BRIGHTNESS (rw): global scale, each channel becomes channel * (BRIGHTNESS + 1) >> 8 (255: as is, 0: off)
// Frames: 24 bits, green, red, blue, each MSB first; a 0 is high for T0H clocks and a 1 for T1H, of TBIT. Between frames
// the line stays low for TRESET clocks (300 us: more than the 280 us the newer WS2812 parts need). The colour is
// worked out in that gap, in registered steps, so a frame never mixes old and new settings, and each DSP multiply is a
// timing path of its own. Rainbow: hue = phase * 3 >> 8 (0..767) on a red -> green -> blue -> red wheel. Breathing: the
// level rises over the first half of the phase and falls over the second, and scales the brightness:
// scale = (BRIGHTNESS + 1) * (level + 1) >> 8.
module ws2812 #(
    parameter BASE   = 32'h0000_7000,
    // At 27 MHz: T0H 333 ns, T1H 815 ns, T0L 889 ns, T1L 407 ns. Inside the original WS2812B's +-150 ns windows and
    // the WS2812(B)-2020's T0H 220-380 / T1L 220-420 ns (the 20K carries a WS2812B-2020); Sipeed's own 20K example
    // drives it with about 400 / 850 / 850 / 400 ns.
    parameter T0H    = 9,
    parameter T1H    = 22,
    parameter TBIT   = 33,
    parameter TRESET = 8100,   // 300 us; at least 4 (the colour takes three clocks, then it is loaded)
    parameter TICK   = 27_000  // 1 ms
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
    output reg        dout = 1'b0  // to the LED's DIN
);
    wire [29:0] rel = bus_adr - BASE[31:2];
    assign hit = (bus_adr >= BASE[31:2]) && (rel < 4);
    wire wr = bus_stb && bus_we && hit && !bus_ack;

    reg [23:0] color = 24'd0;
    reg [1:0]  mode = 2'd0;
    reg [15:0] speed = 16'd0;
    reg [7:0]  brightness = 8'd255;

    // the animation phase
    reg [$clog2(TICK)-1:0] tick = 0;
    reg [15:0]             phase = 16'd0;

    // the colour of the next frame: rainbow wheel and breathing level from the phase
    wire [17:0] ph3 = {phase, 1'b0} + phase;
    wire [9:0]  hue = ph3[17:8];
    wire [7:0]  pos = hue[7:0];
    wire [23:0] wheel = hue[9:8] == 2'd0 ? {~pos, pos, 8'd0}
                      : hue[9:8] == 2'd1 ? {8'd0, ~pos, pos}
                      :                    {pos, 8'd0, ~pos};
    wire [7:0]  level = phase[15] ? ~phase[14:7] : phase[14:7];

    reg [23:0] rgb = 24'd0;      // step 1: the colour before scaling
    reg [8:0]  lvl1 = 9'd0;      // step 1: level + 1 (breathing) or 256
    reg [8:0]  br1 = 9'd0;       // step 1: brightness + 1
    reg [8:0]  scale = 9'd0;     // step 2: 0..256
    reg [23:0] frame = 24'd0;    // step 3: green, red, blue
    wire [17:0] sl = br1 * lvl1;
    wire [16:0] pr = rgb[23:16] * scale, pg = rgb[15:8] * scale, pb = rgb[7:0] * scale;

    // the line
    localparam TW = $clog2(TRESET > TBIT ? TRESET : TBIT);
    reg          sending = 1'b0;
    reg [TW-1:0] t = 0;  // clocks into the gap or the bit
    reg [4:0]                nbit = 5'd0;
    reg [23:0]               sh = 24'd0;

    always @(posedge clk) begin
        bus_ack <= !rst && bus_stb && !bus_ack;
        if (!hit) bus_dat_r <= 32'd0;
        else case (rel[1:0])
            2'd0:    bus_dat_r <= {8'd0, color};
            2'd1:    bus_dat_r <= {30'd0, mode};
            2'd2:    bus_dat_r <= {16'd0, speed};
            default: bus_dat_r <= {24'd0, brightness};
        endcase

        if (rst) begin
            color <= 24'd0; mode <= 2'd0; speed <= 16'd0; brightness <= 8'd255;
            tick <= 0; phase <= 16'd0; sending <= 1'b0; t <= 0; dout <= 1'b0;
        end else begin
            if (wr && rel[1:0] == 2'd0) color <= bus_dat_w[23:0];
            if (wr && rel[1:0] == 2'd1) mode <= bus_dat_w[1:0];
            if (wr && rel[1:0] == 2'd2) speed <= bus_dat_w[15:0];
            if (wr && rel[1:0] == 2'd3) brightness <= bus_dat_w[7:0];

            if (tick == TICK - 1) begin tick <= 0; phase <= phase + speed; end
            else tick <= tick + 1'b1;

            if (!sending) begin  // the gap: dout low, the next frame's colour in three steps
                dout <= 1'b0;
                if (t == 0) begin
                    rgb <= mode == 2'd1 ? wheel : color;
                    lvl1 <= mode == 2'd2 ? {1'b0, level} + 9'd1 : 9'd256;
                    br1 <= {1'b0, brightness} + 9'd1;
                end
                if (t == 1) scale <= sl[16:8];  // (b + 1) * 256 >> 8 = b + 1 outside breathing
                if (t == 2) frame <= {pg[15:8], pr[15:8], pb[15:8]};
                if (t == TRESET - 1) begin sending <= 1'b1; t <= 0; nbit <= 5'd0; sh <= frame; end
                else t <= t + 1'b1;
            end else begin  // a bit: high for T0H or T1H of TBIT clocks
                dout <= t < (sh[23] ? T1H : T0H);
                if (t == TBIT - 1) begin
                    t <= 0; sh <= {sh[22:0], 1'b0};
                    if (nbit == 5'd23) sending <= 1'b0;
                    else nbit <= nbit + 1'b1;
                end else t <= t + 1'b1;
            end
        end
    end
endmodule
