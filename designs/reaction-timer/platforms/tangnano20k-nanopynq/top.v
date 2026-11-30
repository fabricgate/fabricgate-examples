// Tang Nano 20K example for `nanopynq build`, the 9K one on the 20K's pins: the base design (UART link through
// the BL616, sysinfo, LEDs, buttons) plus timer @0x7000 (the design's own reaction_timer.v), which times button S1.
// The 6 LEDs are dark while a round waits and all lit on go; otherwise they are the leds GPIO. LEDs are active-low,
// buttons active-high.
module top #(
    parameter [31:0] DESIGN_ID = 32'd0  // sysinfo design_id, set by nanopynq build
) (
    input        clk,       // 27 MHz
    input        uart_rx,
    output       uart_tx,
    output [5:0] led,
    input  [1:0] btn
);
    // Power-on reset: no reset pin, hold rst for 16 clocks after configuration.
    reg [4:0] por = 5'd0;
    wire      rst = !por[4];
    always @(posedge clk) if (rst) por <= por + 1'b1;

    wire [29:0] adr;
    wire [31:0] dat_w, dat_r;
    wire        we, stb, ack;
    uartbone_bridge #(.CLK_HZ(27_000_000), .BAUD(115200)) bridge (
        .clk(clk), .rst(rst), .uart_rx(uart_rx), .uart_tx(uart_tx),
        .bus_adr(adr), .bus_dat_w(dat_w), .bus_dat_r(dat_r), .bus_we(we), .bus_stb(stb), .bus_ack(ack));

    // timer sits on base_regs' external port: it reads 0 outside its window and acks every strobe.
    wire [31:0] tm_dat;
    wire        tm_ack, tm_hit, tm_armed, tm_go;
    wire [5:0]  leds;
    base_regs #(.LED_WIDTH(6), .BTN_WIDTH(2), .DESIGN_ID(DESIGN_ID)) regs (
        .clk(clk), .rst(rst), .bus_adr(adr), .bus_dat_w(dat_w), .bus_we(we), .bus_stb(stb),
        .bus_dat_r(dat_r), .bus_ack(ack), .leds(leds), .buttons(btn),
        .ext_hit(tm_hit), .ext_dat_r(tm_dat), .ext_ack(tm_ack));

    reaction_timer #(.BASE(32'h0000_7000), .MIN_WAIT(27_000_000), .RAND_BITS(26)) timer (  // waits 1.0 to 3.5 s
        .clk(clk), .rst(rst), .bus_adr(adr), .bus_dat_w(dat_w), .bus_we(we), .bus_stb(stb),
        .bus_dat_r(tm_dat), .bus_ack(tm_ack), .hit(tm_hit), .pressed(btn[0]), .armed(tm_armed), .go(tm_go));

    assign led = ~(tm_armed ? {6{tm_go}} : leds);
endmodule
